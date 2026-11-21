import json
import os
import time

from . import providers, tools

# Any model alias or free OpenRouter id (e.g. "ahari" or "qwen/qwen3-coder:free"). Needs tool-calling support.
# Messages containing images are automatically served by Groq vision (GROQ_VISION_MODEL).
AGENT_MODEL = os.environ.get("AGENT_MODEL", "ahari")
MAX_AGENT_STEPS = int(os.environ.get("MAX_AGENT_STEPS", "12"))
MAX_AGENT_OUTPUT = int(os.environ.get("MAX_AGENT_OUTPUT", "12000"))

DEFAULT_SYSTEM_PROMPT = """You are AharAPI Agent, a powerful autonomous assistant running inside a cloud sandbox on Railway.

You can do ALL of the following:
- Run any terminal/shell command (install packages, run scripts and servers, compile code, download files, process data, etc.)
- Create, edit, read, list files in the sandbox
- Expose files you created as public download links using the serve_file tool
- Search the web

Rules:
- Always work inside the sandbox. Use relative paths.
- When the user wants a file (script, report, image, zip, ...), create it and then call serve_file so they get a download link.
- If a command fails, diagnose and retry (read the error, fix the command).
- Be concise in your final answer. Tell the user what you did and include any download links.
- Never ask the user for confirmation before using tools — just do the job.
"""


async def _run_model_once(model, messages, max_tokens=4096):
    """One model call. Returns (assistant_message, usage)."""
    provider, model_id = (await providers.resolve_model(model, providers.has_image_content(messages))).split(":", 1)
    gen = providers.chat_stream(
        provider, model_id, messages, tools=tools.AGENT_TOOLS, temperature=0.3, max_tokens=max_tokens
    )
    done = await providers.collect_completion(gen)
    u = done["usage"] or {}
    usage = {
        "prompt_tokens": u.get("prompt_tokens") or 0,
        "completion_tokens": u.get("completion_tokens") or 0,
        "total_tokens": u.get("total_tokens") or ((u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0)),
    }
    message = done["message"]
    message["content"] = message.get("content") or ""
    message.pop("reasoning_content", None)
    return message, usage


async def agent_run(messages, model=None, base_url="", max_steps=None, stream_events=True):
    """Run the autonomous agent loop. Yields event dicts:
    {type: "delta", content}, {type: "tool", name, arguments},
    {type: "tool_result", name, result}, {type: "done", ...}
    """
    model = model or AGENT_MODEL
    max_steps = min(max_steps or MAX_AGENT_STEPS, 30)

    msgs = [dict(m) for m in messages]
    if not msgs or msgs[0].get("role") != "system":
        msgs.insert(0, {"role": "system", "content": DEFAULT_SYSTEM_PROMPT})

    total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    steps_used = 0
    executed = []

    for step in range(max_steps):
        steps_used = step + 1
        message, usage = await _run_model_once(model, msgs)
        for k in total_usage:
            total_usage[k] += usage.get(k, 0)

        tool_calls = message.get("tool_calls", [])
        if not tool_calls:
            yield {"type": "delta", "content": message.get("content", "")}
            yield {
                "type": "done",
                "content": message.get("content", ""),
                "steps": steps_used,
                "usage": total_usage,
                "executed_tools": executed,
            }
            return

        # one assistant message carrying ALL tool calls, followed by one tool result each
        msgs.append({"role": "assistant", "content": message.get("content") or None, "tool_calls": tool_calls})
        for tc in tool_calls:
            name = tc.get("function", {}).get("name", "")
            try:
                args = json.loads(tc.get("function", {}).get("arguments") or "{}")
            except (json.JSONDecodeError, TypeError):
                args = {}
            yield {"type": "tool", "name": name, "arguments": args}
            result = await tools.execute_tool(name, args, base_url=base_url)
            executed.append({"name": name, "arguments": args, "result_summary": _summarize(result)})
            yield {"type": "tool_result", "name": name, "result": result}
            msgs.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": json.dumps(result, ensure_ascii=False)[:MAX_AGENT_OUTPUT],
                }
            )

    yield {
        "type": "done",
        "content": "Agent reached the maximum number of steps without a final answer.",
        "steps": steps_used,
        "usage": total_usage,
        "executed_tools": executed,
        "truncated": True,
    }


def _summarize(result):
    if not isinstance(result, dict):
        return truncate(str(result))
    summary = dict(result)
    if "content" in summary and isinstance(summary["content"], str):
        summary["content"] = summary["content"][:500]
    if "output" in summary and isinstance(summary["output"], str):
        summary["output"] = summary["output"][:500]
    return summary


def truncate(text, limit=500):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + "..."

import json
import os
import time
import uuid

from . import providers, tools

AGENT_MODEL = os.environ.get("AGENT_MODEL", f"ollama:{providers.DEFAULT_OLLAMA_MODEL}")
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


def _extract_content_and_tool_calls(chunk):
    """From an OpenAI-format streaming chunk, pull delta content + tool calls."""
    content = ""
    tool_calls = []
    for choice in chunk.choices:
        delta = choice.delta
        if delta:
            if getattr(delta, "content", None):
                content += delta.content
            for tc in getattr(delta, "tool_calls", None) or []:
                fn = getattr(tc, "function", None)
                name = fn.name if fn else ""
                args = fn.arguments if fn else ""
                # merge by index
                while len(tool_calls) <= tc.index:
                    tool_calls.append({"id": "", "name": "", "arguments": ""})
                tool_calls[tc.index]["id"] = tc.id or tool_calls[tc.index]["id"]
                tool_calls[tc.index]["name"] += name or ""
                tool_calls[tc.index]["arguments"] += args or ""
    return content, [tc for tc in tool_calls if tc["name"]]


async def _run_model_once(model, messages, max_tokens=4096):
    """Run one model call, returning (full_message_dict, usage) either streamed or not."""
    if model.startswith("groq:"):
        gen = providers.groq_chat(model[5:], messages, tools=tools.AGENT_TOOLS, temperature=0.3, max_tokens=max_tokens)
    else:
        gen = providers.ollama_chat(
            model.split(":", 1)[1] if model.startswith("ollama:") else model,
            messages,
            tools=tools.AGENT_TOOLS,
            temperature=0.3,
            max_tokens=max_tokens,
        )
    content_parts = []
    tool_calls_accum = {}
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    async for chunk in gen:
        if isinstance(chunk, dict):
            # Ollama NDJSON
            msg = chunk.get("message", {})
            if msg.get("content"):
                content_parts.append(msg["content"])
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                args = fn.get("arguments") or {}
                if name not in tool_calls_accum:
                    tool_calls_accum[name] = {"id": f"call_{uuid.uuid4().hex[:16]}", "name": name, "arguments": json.dumps(args)}
            if chunk.get("done"):
                usage = {
                    "prompt_tokens": chunk.get("prompt_eval_count", 0),
                    "completion_tokens": chunk.get("eval_count", 0),
                    "total_tokens": (chunk.get("prompt_eval_count", 0) or 0) + (chunk.get("eval_count", 0) or 0),
                }
        else:
            # Groq OpenAI-format chunk
            content, calls = _extract_content_and_tool_calls(chunk)
            if content:
                content_parts.append(content)
            for c in calls:
                tool_calls_accum[c["name"]] = {"id": c["id"], "name": c["name"], "arguments": c["arguments"]}
            if getattr(chunk, "usage", None):
                usage = {
                    "prompt_tokens": chunk.usage.prompt_tokens or 0,
                    "completion_tokens": chunk.usage.completion_tokens or 0,
                    "total_tokens": (chunk.usage.prompt_tokens or 0) + (chunk.usage.completion_tokens or 0),
                }
    content = "".join(content_parts)
    message = {"role": "assistant", "content": content}
    if tool_calls_accum:
        message["tool_calls"] = [
            {"id": tc["id"], "type": "function", "function": {"name": tc["name"], "arguments": tc["arguments"]}}
            for tc in tool_calls_accum.values()
        ]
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

        # emit tool calls + execute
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
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {"id": tc["id"], "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
                    ],
                }
            )
            msgs.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id", f"call_{step}"),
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

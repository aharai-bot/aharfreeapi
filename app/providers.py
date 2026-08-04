import json
import os
import time
import uuid

import httpx

from .keys import KeyRing

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "https://ollama.com").rstrip("/")
DEFAULT_OLLAMA_MODEL = os.environ.get("DEFAULT_OLLAMA_MODEL", "minimax-m3:cloud")
GROQ_WHISPER_MODEL = os.environ.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")

keyring = KeyRing()


class ProviderError(Exception):
    pass


class ProviderAuthError(ProviderError):
    pass


# ---------------------------------------------------------------------------
# Model routing
# ---------------------------------------------------------------------------

MODEL_ALIASES = {
    "ahari": f"ollama:{DEFAULT_OLLAMA_MODEL}",
    "ahari-minimax": f"ollama:{DEFAULT_OLLAMA_MODEL}",
    "minimax-m3": f"ollama:{DEFAULT_OLLAMA_MODEL}",
    "ahari-fast": f"ollama:{DEFAULT_OLLAMA_MODEL}",
    "fast": f"ollama:{DEFAULT_OLLAMA_MODEL}",
    "ahari-vision": f"ollama:{DEFAULT_OLLAMA_MODEL}",
    "vision": f"ollama:{DEFAULT_OLLAMA_MODEL}",
    "gpt-3.5-turbo": f"ollama:{DEFAULT_OLLAMA_MODEL}",
    "gpt-4o": f"ollama:{DEFAULT_OLLAMA_MODEL}",
}


def resolve_model(model: str, has_image: bool = False):
    model = (model or "ahari").strip()
    resolved = MODEL_ALIASES.get(model.lower())
    if resolved:
        return resolved
    if model.startswith("ollama/") or model.startswith("ollama:"):
        return "ollama:" + model.split(":", 1)[1]
    if model.startswith("groq/") or model.startswith("groq:"):
        return "groq:" + model.split(":", 1)[1]
    # unknown model name -> Minimax via Ollama (handles both chat and vision)
    return f"ollama:{DEFAULT_OLLAMA_MODEL}"


def has_image_content(messages):
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    return True
    return False


def available_models():
    return {
        "object": "list",
        "data": [
            {
                "id": "ahari",
                "object": "model",
                "owned_by": "ahari",
                "description": f"Minimax {DEFAULT_OLLAMA_MODEL} via Ollama cloud (rotated keys) — chat + vision",
            },
            {
                "id": "ahari-vision",
                "object": "model",
                "owned_by": "ahari",
                "description": f"Minimax {DEFAULT_OLLAMA_MODEL} vision (same model, images auto-routed)",
            },
            {
                "id": f"ollama/{DEFAULT_OLLAMA_MODEL}",
                "object": "model",
                "owned_by": "ollama",
                "description": f"Direct Minimax model ({DEFAULT_OLLAMA_MODEL})",
            },
            {
                "id": f"groq/{GROQ_WHISPER_MODEL}",
                "object": "model",
                "owned_by": "groq",
                "description": "Audio transcription only (Whisper via Groq)",
            },
        ],
    }


# ---------------------------------------------------------------------------
# Message format conversion (OpenAI <-> Ollama)
# ---------------------------------------------------------------------------

def to_ollama_messages(messages):
    out = []
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content")
        images = []
        if isinstance(content, list):
            texts = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text":
                    texts.append(str(part.get("text", "")))
                elif part.get("type") == "image_url":
                    url = part.get("image_url", {}).get("url", "")
                    if url.startswith("data:"):
                        b64 = url.split(",", 1)[1] if "," in url else url
                        images.append(b64)
                    else:
                        images.append(url)
            content = "\n".join(t for t in texts if t) or None
        if role == "assistant" and m.get("tool_calls"):
            tool_calls = []
            for tc in m.get("tool_calls", []):
                fn = tc.get("function", {})
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except (json.JSONDecodeError, TypeError):
                    args = {}
                tool_calls.append({"function": {"name": fn.get("name"), "arguments": args}})
            out.append({"role": "assistant", "content": content, "tool_calls": tool_calls})
            continue
        if role == "tool":
            out.append({"role": "tool", "content": str(content) if content is not None else "ok"})
            continue
        msg = {"role": role, "content": content}
        if images:
            msg["images"] = images
        out.append(msg)
    return out


# ---------------------------------------------------------------------------
# Ollama (rotated keys) - NDJSON streaming over HTTP
# ---------------------------------------------------------------------------

def _ollama_chunk_to_openai(obj, model, msg_id, created, tool_index_ref):
    """Convert one Ollama NDJSON chunk into an OpenAI-style chunk dict."""
    message = obj.get("message", {})
    delta = {"role": "assistant"}
    tool_calls = message.get("tool_calls")
    if message.get("thinking"):
        delta["reasoning_content"] = message["thinking"]
    if message.get("content"):
        delta["content"] = message["content"]
    if tool_calls:
        out_calls = []
        for tc in tool_calls:
            fn = tc.get("function", {})
            idx = tool_index_ref[0]
            tool_index_ref[0] += 1
            out_calls.append(
                {
                    "index": idx,
                    "id": f"call_{uuid.uuid4().hex[:16]}",
                    "type": "function",
                    "function": {
                        "name": fn.get("name"),
                        "arguments": json.dumps(fn.get("arguments") or {}),
                    },
                }
            )
        delta["tool_calls"] = out_calls
    finish = None
    if obj.get("done"):
        finish = "tool_calls" if tool_calls else "stop"
    usage = None
    if obj.get("done") and obj.get("prompt_eval_count") is not None:
        usage = {
            "prompt_tokens": obj.get("prompt_eval_count", 0),
            "completion_tokens": obj.get("eval_count", 0),
            "total_tokens": obj.get("prompt_eval_count", 0) + obj.get("eval_count", 0),
        }
    return {
        "id": msg_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        "usage": usage,
    }


async def _ollama_chat_once(key, model, ollama_messages, tools=None, temperature=None, max_tokens=None):
    payload = {"model": model, "messages": ollama_messages, "stream": True}
    if tools:
        payload["tools"] = tools
    if temperature is not None:
        payload["options"] = {**payload.get("options", {}), "temperature": temperature}
    if max_tokens is not None:
        payload["options"] = {**payload.get("options", {}), "num_predict": max_tokens}
    headers = {"Authorization": f"Bearer {key}"}
    timeout = httpx.Timeout(900.0, connect=30.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", f"{OLLAMA_HOST}/api/chat", json=payload, headers=headers
            ) as resp:
                if resp.status_code in (401, 403, 429):
                    raise ProviderAuthError(f"Ollama auth/rate error: HTTP {resp.status_code}")
                if resp.status_code != 200:
                    body = (await resp.aread())[:500].decode("utf-8", "ignore")
                    raise ProviderError(f"Ollama error HTTP {resp.status_code}: {body}")
                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
    except httpx.HTTPError as exc:
        raise ProviderError(f"Ollama network error: {exc}") from exc


async def ollama_chat(model, messages, tools=None, temperature=None, max_tokens=None):
    """Chat with Ollama using the key ring (rotates + failover)."""
    if keyring.count == 0:
        raise ProviderError(
            "OLLAMA_API_KEYS is not configured on the server. "
            "Add it in Railway: Settings -> Variables -> New Variable -> "
            "OLLAMA_API_KEYS = key1,key2,key3 (keys from ollama.com/settings/keys), then redeploy."
        )
    ollama_messages = to_ollama_messages(messages)
    attempts = max(keyring.count, 1)
    last_err = None
    for _ in range(attempts):
        key = keyring.next()
        if key is None:
            raise ProviderError("No Ollama API keys configured")
        try:
            async for chunk in _ollama_chat_once(key, model, ollama_messages, tools, temperature, max_tokens):
                yield chunk
            keyring.mark_success(key)
            return
        except ProviderAuthError as exc:
            last_err = exc
            keyring.mark_failure(key)
            continue
        except ProviderError as exc:
            # network / server error -> try next key too
            last_err = exc
            keyring.mark_failure(key)
            continue
    raise ProviderError(f"All Ollama keys failed: {last_err}")


# ---------------------------------------------------------------------------
# Groq (fast, OpenAI-compatible)
# ---------------------------------------------------------------------------

_groq_client = None


def get_groq_client():
    global _groq_client
    if _groq_client is None:
        from groq import AsyncGroq

        api_key = os.environ.get("GROQ_API_KEY", "")
        if not api_key:
            raise ProviderError("GROQ_API_KEY is not configured on the server")
        _groq_client = AsyncGroq(api_key=api_key)
    return _groq_client


async def groq_chat(model, messages, tools=None, temperature=None, max_tokens=None):
    """Chat with Groq (already OpenAI-compatible, streams OpenAI-format chunks)."""
    client = get_groq_client()
    kwargs = dict(model=model, messages=messages, stream=True)
    if tools:
        kwargs["tools"] = tools
    if temperature is not None:
        kwargs["temperature"] = temperature
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    try:
        stream = await client.chat.completions.create(**kwargs)
        async for chunk in stream:
            yield chunk
    except Exception as exc:
        raise ProviderError(f"Groq error: {exc}") from exc


async def groq_transcribe(file_bytes, filename, model=None, response_format="json", language=None, temperature=0.0):
    client = get_groq_client()
    kwargs = dict(
        file=(filename or "audio.m4a", file_bytes),
        model=model or GROQ_WHISPER_MODEL,
        response_format=response_format,
        temperature=temperature,
    )
    if language:
        kwargs["language"] = language
    result = await client.audio.transcriptions.create(**kwargs)
    return result


def _now():
    return int(time.time())

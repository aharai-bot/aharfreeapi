"""Providers: OpenRouter (rotated keys, free text models) + Groq (image understanding, Whisper audio).

All image/vision requests are served by Groq. OpenRouter is used for text-only chat.

OpenRouter speaks the OpenAI protocol natively, so requests and streamed chunks
are passed through with almost no conversion. Every provider yields plain
OpenAI-style ``chat.completion.chunk`` dicts, which keeps main.py and agent.py
provider-agnostic.
"""
import json
import os
import time
import uuid

import httpx

from .keys import KeyRing

OPENROUTER_BASE_URL = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
# "openrouter/free" is OpenRouter's free-models router: it picks an available free model per request.
# Set DEFAULT_MODEL to any specific free id (e.g. "meta-llama/llama-3.3-70b-instruct:free") to pin one.
DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "openrouter/free")
# Image understanding runs ONLY on Groq. Model used for every request that contains an image.
GROQ_VISION_MODEL = os.environ.get("GROQ_VISION_MODEL") or "qwen/qwen3.8-27b"
# Comma-separated backup Groq vision models, tried in order if the main one is unavailable / rate limited.
GROQ_VISION_FALLBACKS = [
    m.strip()
    for m in os.environ.get("GROQ_VISION_FALLBACKS", "qwen/qwen3.6-27b,meta-llama/llama-4-scout-17b-16e-instruct").split(",")
    if m.strip() and m.strip() != GROQ_VISION_MODEL
]
# Optional: Qwen reasoning models on Groq accept reasoning_format ("hidden" | "parsed" | "raw").
GROQ_REASONING_FORMAT = os.environ.get("GROQ_REASONING_FORMAT", "")
# Optional comma-separated backups tried by OpenRouter if the main model errors.
FALLBACK_MODELS = [m.strip() for m in os.environ.get("FALLBACK_MODELS", "").split(",") if m.strip()]
# Safety: this API is public + keyless, so only FREE models are allowed unless you opt in.
ALLOW_PAID_MODELS = os.environ.get("ALLOW_PAID_MODELS", "").lower() in ("1", "true", "yes")
GROQ_WHISPER_MODEL = os.environ.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
MODELS_CACHE_TTL = int(os.environ.get("MODELS_CACHE_TTL", "600"))

keyring = KeyRing()

# ---- Gonka (OpenAI-compatible proxy, rotated keys) -------------------------
GONKA_BASE_URL = os.environ.get("GONKA_BASE_URL", "https://proxy.gonkabroker.com/v1").rstrip("/")
GONKA_MODELS = [
    m.strip()
    for m in os.environ.get(
        "GONKA_MODELS",
        "MiniMaxAI/MiniMax-M2.7,deepseek-ai/DeepSeek-V4-Flash-0731,zai-org/GLM-5.3-Flash",
    ).split(",")
    if m.strip()
]
# GONKA_API_KEYS=key1,key2,key3 (or GONKA_API_KEY, or GONKA_API_KEY_1, GONKA_API_KEY_2, ...)
gonka_keyring = KeyRing(("GONKA_API_KEYS", "GONKA_API_KEY"), numbered_prefix="GONKA_API_KEY")


class ProviderError(Exception):
    """Non-retryable provider error (bad request, unknown model...)."""


class ProviderRetryable(ProviderError):
    """Temporary error (network, 5xx, bad first chunk): try the next key."""


class ProviderAuthError(ProviderRetryable):
    """Key rejected / out of credit / rate limited: try the next key."""

    def __init__(self, msg, hard=False):
        super().__init__(msg)
        self.hard = hard


class ModelNotAllowed(ProviderError):
    pass


# ---------------------------------------------------------------------------
# Free-model catalogue (cached)
# ---------------------------------------------------------------------------

_models_cache = {"ts": 0.0, "data": []}


async def list_free_models(force=False):
    """Return [{"id": str}] of free OpenRouter text models. Cached."""
    now = time.time()
    if not force and _models_cache["data"] and now - _models_cache["ts"] < MODELS_CACHE_TTL:
        return _models_cache["data"]
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.get(f"{OPENROUTER_BASE_URL}/models")
            r.raise_for_status()
            raw = r.json().get("data", [])
    except Exception:
        return _models_cache["data"]  # stale cache (or empty) is better than failing
    free = []
    for m in raw:
        pricing = m.get("pricing") or {}
        try:
            is_free = float(pricing.get("prompt", 1)) == 0 and float(pricing.get("completion", 1)) == 0
        except (TypeError, ValueError):
            is_free = False
        if is_free or str(m.get("id", "")).endswith(":free"):
            free.append({"id": m["id"]})
    free.sort(key=lambda x: x["id"])
    _models_cache.update(ts=now, data=free)
    return free


# ---------------------------------------------------------------------------
# Model routing
# ---------------------------------------------------------------------------

DEFAULT_ALIASES = {
    "ahari", "ahari-fast", "ahari-free", "fast", "free", "default",
    "gpt-3.5-turbo", "gpt-4", "gpt-4o", "gpt-4o-mini",
}
VISION_ALIASES = {"ahari-vision", "vision"}


def _match_gonka(name):
    """Map a requested name to a Gonka model id, or None.

    Accepts the exact id, ``gonka/<id>``, ``gonka:<id>`` or a short alias
    (``minimax``, ``deepseek``, ``glm``) — also with a ``gonka/`` prefix.
    """
    n = (name or "").strip()
    low = n.lower()
    explicit = low.startswith(("gonka/", "gonka:"))
    if explicit:
        n, low = n[6:], low[6:]
    for m in GONKA_MODELS:
        if low == m.lower():
            return m
    for m in GONKA_MODELS:
        # short alias: "minimax", "glm-5.3-flash", "deepseek-v4-flash-0731"...
        tail = m.split("/")[-1].lower()
        if low == tail or low == tail.split("-")[0]:  # "glm-5.3-flash" or just "glm"
            return m
    if explicit:
        hits = [m for m in GONKA_MODELS if low and low in m.lower()]
        if len(hits) == 1:
            return hits[0]
        return n  # let the Gonka proxy decide about unknown ids
    return None


async def resolve_model(model, has_image=False):
    """Return "provider:model_id". Raises ModelNotAllowed for paid models.

    Any request that contains an image is served by Groq (GROQ_VISION_MODEL),
    never by OpenRouter. An explicit ``groq/<model>`` choice is respected.
    """
    model = (model or "ahari").strip()
    low = model.lower()

    if low.startswith(("groq/", "groq:")):
        return "groq:" + model[5:]

    gonka = _match_gonka(model)
    if gonka:
        return f"gonka:{gonka}"

    if low in VISION_ALIASES or has_image:
        return f"groq:{GROQ_VISION_MODEL}"

    if low in DEFAULT_ALIASES:
        return f"openrouter:{DEFAULT_MODEL}"

    if low.startswith("openrouter:"):
        model = model.split(":", 1)[1]
    elif low.startswith(("ollama/", "ollama:")):
        # legacy clients that still ask for Ollama models
        return f"openrouter:{DEFAULT_MODEL}"

    if "/" not in model:
        # unknown bare name -> default free model
        return f"openrouter:{DEFAULT_MODEL}"

    if not ALLOW_PAID_MODELS and model != "openrouter/free" and not model.endswith(":free"):
        free_ids = {m["id"] for m in await list_free_models()}
        if model not in free_ids:
            raise ModelNotAllowed(
                f"Model '{model}' is not a free model. This API only serves free models "
                f"(ids ending in ':free', or 'openrouter/free'). See GET /v1/models."
            )
    return f"openrouter:{model}"


def has_image_content(messages):
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and part.get("type") in ("image_url", "input_image"):
                    return True
    return False


async def available_models():
    data = [
        {"id": "ahari", "object": "model", "owned_by": "ahari",
         "description": f"Default free model ({DEFAULT_MODEL}) — chat, tools; any request with an image is routed to Groq vision ({GROQ_VISION_MODEL})"},
        {"id": "ahari-vision", "object": "model", "owned_by": "ahari",
         "description": f"Image understanding via Groq ({GROQ_VISION_MODEL})"},
        {"id": f"groq/{GROQ_VISION_MODEL}", "object": "model", "owned_by": "groq", "vision": True,
         "description": "Groq vision model (image + text input, tool calling)"},
        {"id": f"groq/{GROQ_WHISPER_MODEL}", "object": "model", "owned_by": "groq",
         "description": "Audio transcription only (Whisper via Groq)"},
    ]
    for m in GONKA_MODELS:
        data.append({"id": m, "object": "model", "owned_by": "gonka",
                     "description": "Gonka model (also usable as gonka/" + m + ")"})
    for m in await list_free_models():
        data.append({"id": m["id"], "object": "model", "owned_by": "openrouter",
                     "description": "Free text model on OpenRouter"})
    return {"object": "list", "data": data}


# ---------------------------------------------------------------------------
# OpenRouter chat (rotated keys, SSE streaming)
# ---------------------------------------------------------------------------

def _clean_messages(messages):
    """Drop non-standard fields (e.g. 'thinking') that strict providers reject."""
    out = []
    for m in messages:
        m = {k: v for k, v in m.items() if k not in ("thinking", "reasoning_content") and v is not None or k == "content"}
        out.append(m)
    return out


def _normalize_chunk(obj):
    """Expose OpenRouter's `reasoning` as `reasoning_content` (what most clients expect)."""
    for choice in obj.get("choices") or []:
        for part in ("delta", "message"):
            d = choice.get(part)
            if isinstance(d, dict) and d.get("reasoning") and not d.get("reasoning_content"):
                d["reasoning_content"] = d["reasoning"]
    return obj


def _headers(key, title=True):
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": "AharAPI"}
    ref = os.environ.get("OPENROUTER_REFERER") or os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    if ref:
        h["HTTP-Referer"] = ref if ref.startswith("http") else f"https://{ref}"
    return h


async def _openai_once(label, base_url, key, payload, headers=None):
    """Stream one OpenAI-compatible request with one key; yields chunk dicts."""
    headers = headers or _headers(key)
    timeout = httpx.Timeout(900.0, connect=30.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", f"{base_url}/chat/completions", json=payload, headers=headers
            ) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread())[:500].decode("utf-8", "ignore")
                    code = resp.status_code
                    if code in (401, 402, 403):
                        raise ProviderAuthError(f"{label} key rejected / no credit: HTTP {code}: {body}", hard=True)
                    if code == 429:
                        raise ProviderAuthError(f"{label} rate limit: HTTP 429: {body}")
                    if code == 408 or code >= 500:
                        raise ProviderRetryable(f"{label} server error HTTP {code}: {body}")
                    raise ProviderError(f"{label} error HTTP {code}: {body}")
                async for line in resp.aiter_lines():
                    line = line.strip()
                    # blank lines + ": OPENROUTER PROCESSING" keep-alive comments
                    if not line or line.startswith(":"):
                        continue
                    if line.startswith("data:"):
                        line = line[5:].strip()
                    if line == "[DONE]":
                        return
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
    except httpx.HTTPError as exc:
        raise ProviderRetryable(f"{label} network error: {exc}") from exc


async def _rotating_chat(label, ring, base_url, model, messages, tools=None, temperature=None,
                         max_tokens=None, extra=None, header_fn=None, fallbacks=None, env_hint=""):
    """Stream a chat completion from an OpenAI-compatible backend, rotating keys.

    Fails over to the next key on 401/402/403/429/5xx/network errors, but only
    while nothing has been streamed yet (so output is never duplicated).
    """
    if ring.count == 0:
        raise ProviderError(
            f"{label} keys are not configured on the server. Add them in Railway: "
            f"Settings -> Variables -> {env_hint} = key1,key2,key3 , then redeploy."
        )
    payload = {"model": model, "messages": _clean_messages(messages), "stream": True}
    if fallbacks:
        payload["models"] = [model] + [m for m in fallbacks if m != model]
    if tools:
        payload["tools"] = tools
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    for k, v in (extra or {}).items():
        if v is not None:
            payload[k] = v

    last_err = None
    for _ in range(ring.count):
        key = ring.next()
        started = False
        try:
            headers = header_fn(key) if header_fn else None
            async for obj in _openai_once(label, base_url, key, payload, headers):
                if obj.get("error"):
                    err = obj["error"]
                    msg = err.get("message", err) if isinstance(err, dict) else err
                    if started:
                        raise ProviderError(f"{label} stream error: {msg}")
                    raise ProviderRetryable(f"{label} error: {msg}")
                started = True
                yield _normalize_chunk(obj)
            ring.mark_success(key)
            return
        except ProviderAuthError as exc:
            ring.mark_failure(key, hard=exc.hard)
            last_err = exc
            if started:
                raise
        except ProviderRetryable as exc:
            ring.mark_failure(key)
            last_err = exc
            if started:
                raise
    raise ProviderError(f"All {label} keys failed: {last_err}")


async def openrouter_chat(model, messages, **kw):
    """OpenRouter free models, rotated keys."""
    async for c in _rotating_chat(
        "OpenRouter", keyring, OPENROUTER_BASE_URL, model, messages,
        fallbacks=FALLBACK_MODELS, env_hint="OPENROUTER_API_KEYS", **kw,
    ):
        yield c


async def gonka_chat(model, messages, **kw):
    """Gonka proxy (MiniMax / DeepSeek / GLM...), rotated keys."""
    async for c in _rotating_chat(
        "Gonka", gonka_keyring, GONKA_BASE_URL, model, messages,
        header_fn=lambda key: {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        env_hint="GONKA_API_KEYS", **kw,
    ):
        yield c


# ---------------------------------------------------------------------------
# Groq (audio transcription + optional chat passthrough)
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


def _prepare_groq_messages(messages):
    """Clean messages and convert Responses-API style image parts to Chat Completions format."""
    out = []
    for m in _clean_messages(messages):
        c = m.get("content")
        if isinstance(c, list):
            parts = []
            for part in c:
                if not isinstance(part, dict):
                    parts.append(part)
                    continue
                t = part.get("type")
                if t == "input_text":
                    parts.append({"type": "text", "text": part.get("text", "")})
                elif t == "input_image":
                    img = part.get("image_url")
                    url = img.get("url") if isinstance(img, dict) else img
                    parts.append({"type": "image_url", "image_url": {"url": url}})
                else:
                    parts.append(part)
            m = {**m, "content": parts}
        out.append(m)
    return out


def _groq_status(exc):
    return getattr(exc, "status_code", None)


def _groq_can_fallback(exc):
    """True if trying another Groq model could help (model missing / rate limited / server error)."""
    code = _groq_status(exc)
    if code in (404, 408, 429) or (isinstance(code, int) and code >= 500):
        return True
    return code in (400, 403) and "model" in str(exc).lower()


async def groq_chat(model, messages, tools=None, temperature=None, max_tokens=None, extra=None):
    """Chat with Groq (also used for ALL image understanding).

    Yields OpenAI-style chunk dicts (same shape as openrouter_chat). For the
    configured vision model, GROQ_VISION_FALLBACKS are tried in order if the
    model is unavailable or rate limited before any output was streamed.
    """
    client = get_groq_client()
    models = [model]
    if model == GROQ_VISION_MODEL:
        models += GROQ_VISION_FALLBACKS

    base = dict(messages=_prepare_groq_messages(messages), stream=True)
    if tools:
        base["tools"] = tools
    if temperature is not None:
        base["temperature"] = temperature
    if max_tokens is not None:
        base["max_tokens"] = max_tokens
    for k, v in (extra or {}).items():
        if v is not None:
            base[k] = v
    if GROQ_REASONING_FORMAT and "reasoning_format" not in base:
        base["reasoning_format"] = GROQ_REASONING_FORMAT

    last_exc = None
    for mid in models:
        started = False
        try:
            stream = await client.chat.completions.create(model=mid, **base)
            async for chunk in stream:
                obj = chunk.model_dump()
                if not obj.get("usage") and getattr(chunk, "x_groq", None) and getattr(chunk.x_groq, "usage", None):
                    obj["usage"] = chunk.x_groq.usage.model_dump()
                started = True
                yield _normalize_chunk(obj)
            return
        except Exception as exc:
            last_exc = exc
            if started or not _groq_can_fallback(exc):
                raise ProviderError(f"Groq error: {exc}") from exc
    raise ProviderError(f"Groq error (all vision models failed): {last_exc}") from last_exc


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
    return await client.audio.transcriptions.create(**kwargs)


# ---------------------------------------------------------------------------
# Helpers shared by /v1/chat/completions and the agent
# ---------------------------------------------------------------------------

def chat_stream(provider, model, messages, **kw):
    if provider == "groq":
        return groq_chat(model, messages, **kw)
    if provider == "gonka":
        return gonka_chat(model, messages, **kw)
    return openrouter_chat(model, messages, **kw)


async def collect_completion(gen):
    """Consume a chunk stream and merge it into one message.

    Returns {"id", "model", "message", "finish_reason", "usage"}; message has
    content / reasoning_content / tool_calls in OpenAI format.
    """
    content, reasoning = [], []
    calls = []  # list of {"id","name","arguments"}
    by_index = {}
    usage, finish, model, cid = None, None, None, None
    async for ch in gen:
        cid = cid or ch.get("id")
        model = ch.get("model") or model
        usage = ch.get("usage") or usage
        for choice in ch.get("choices") or []:
            d = choice.get("delta") or {}
            if d.get("content"):
                content.append(d["content"])
            if d.get("reasoning_content"):
                reasoning.append(d["reasoning_content"])
            for tc in d.get("tool_calls") or []:
                idx = tc.get("index", 0)
                entry = by_index.get(idx)
                # some backends reuse index 0 for every call but give each a new id
                if entry is not None and tc.get("id") and entry["id"] and tc["id"] != entry["id"]:
                    entry = None
                    idx = max(by_index) + 1
                if entry is None:
                    entry = {"id": "", "name": "", "arguments": ""}
                    by_index[idx] = entry
                    calls.append(entry)
                if tc.get("id"):
                    entry["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name") and not entry["name"]:
                    entry["name"] = fn["name"]
                if fn.get("arguments"):
                    a = fn["arguments"]
                    entry["arguments"] += a if isinstance(a, str) else json.dumps(a)
            if choice.get("finish_reason"):
                finish = choice["finish_reason"]
    message = {"role": "assistant", "content": "".join(content) or None}
    if reasoning:
        message["reasoning_content"] = "".join(reasoning)
    tool_calls = [
        {
            "id": c["id"] or f"call_{uuid.uuid4().hex[:16]}",
            "type": "function",
            "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
        }
        for c in calls
        if c["name"]
    ]
    if tool_calls:
        message["tool_calls"] = tool_calls
        finish = "tool_calls"
    return {"id": cid, "model": model, "message": message, "finish_reason": finish or "stop", "usage": usage}

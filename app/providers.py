"""Providers: OpenRouter (rotated keys, free text models) + Groq (image understanding, Whisper audio)
+ Cloudflare Workers AI (many accounts, rotated: chat, image generation, Whisper, embeddings)
+ FreeModel (freemodel.in: Claude / GPT / Gemini / Grok models on one OpenAI-compatible API, rotated keys).

All image/vision requests are served by Groq. OpenRouter is used for text-only chat.

OpenRouter speaks the OpenAI protocol natively, so requests and streamed chunks
are passed through with almost no conversion. Every provider yields plain
OpenAI-style ``chat.completion.chunk`` dicts, which keeps main.py and agent.py
provider-agnostic.
"""
import json
import os
import re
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

# ---- NVIDIA NIM (OpenAI-compatible, rotated keys) ---------------------------
NVIDIA_BASE_URL = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")
NVIDIA_MODELS = [
    m.strip()
    for m in os.environ.get(
        "NVIDIA_MODELS",
        # build.nvidia.com "Free Endpoint" chat models (checked 2026-12-24).
        # General chat / reasoning / agentic
        "nvidia/nemotron-3.5-bolt-e4b,nvidia/nemotron-3.5-lightning-30b-a3b,minimaxai/minimax-m3.1-flash,"
        "nvidia/nemotron-3.5-super-vl-120b-a12b,z-ai/glm-5.3-flash,nvidia/nemotron-3-ultra-550b-a55b,"
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning,moonshotai/kimi-k3.1-pro,stepfun-ai/step-5-preview,"
        "thinkingmachines/inkling-2-small,thinkingmachines/inkling-2-mini,poolside/laguna-xs-2.1,"
        "mistralai/mistral-large-4-1t-a52b,meta/muse-glimmer-30b,"
        # Specialised: quantum-calibration vision, safety classification, translation
        "nvidia/ising-calibration-1.5-31b,nvidia/llama-3.1-nemotron-safety-guard-8b-v3,"
        "nvidia/riva-translate-4b-instruct-v2",
    ).split(",")
    if m.strip()
]
NVIDIA_EMBEDDING_MODELS = ["nvidia/nemotron-3.5-embed-1b", "nvidia/nemotron-3.5-embed-8b"]
# Optional ("low" | "medium" | "high"); retried automatically without it if a model rejects it.
NVIDIA_REASONING_EFFORT = os.environ.get("NVIDIA_REASONING_EFFORT", "")
# NVIDIA_API_KEYS=key1,key2 (or NVIDIA_API_KEY, or NVIDIA_API_KEY_1, NVIDIA_API_KEY_2, ...)
nvidia_keyring = KeyRing(("NVIDIA_API_KEYS", "NVIDIA_API_KEY"), numbered_prefix="NVIDIA_API_KEY")

# ---- FreeModel (freemodel.in, OpenAI-compatible, rotated keys) ---------------
# Only the Claude, GPT, Gemini and Grok families are exposed. Ids are exactly the ones on
# https://freemodel.in/models (note: Haiku is "claude-haiku-5.5", the others use dashes).
# Override the whole list with FREEMODEL_MODELS=id1,id2,... (e.g. to add a new model).
FREEMODEL_BASE_URL = os.environ.get("FREEMODEL_BASE_URL", "https://freemodel.in/v1").rstrip("/")
_FM_DEFAULT_MODELS = (
    # Anthropic
    "claude-opus-5-5,claude-sonnet-5-5,claude-sonnet-5,claude-haiku-5.5,"
    # OpenAI
    "gpt-6.2-astra,gpt-6-luna,gpt-6.2-sol,gpt-6.1-terra,gpt-5.6-terra,"
    # Google
    "gemini-4-argon,gemini-4-hydrogen,gemini-4-carbon,"
    # xAI
    "grok-4.6,grok-4.7,grok-4.5"
)
FREEMODEL_MODELS = [
    m.strip() for m in os.environ.get("FREEMODEL_MODELS", _FM_DEFAULT_MODELS).split(",") if m.strip()
]
# Models included in FreeModel's free plan (1M free tokens); informational, shown in GET /v1/models.
FREEMODEL_FREE_PLAN = {"claude-haiku-5.5", "gpt-6.2-astra", "gpt-6-luna", "grok-4.7"}
# Short aliases, usable only with the "fm/" or "freemodel/" prefix (e.g. fm/claude).
FREEMODEL_ALIASES = {
    "claude": "claude-haiku-5.5", "haiku": "claude-haiku-5.5", "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5", "gpt": "gpt-6-luna", "gemini": "gemini-4-hydrogen", "grok": "grok-4.7",
}
# FREEMODEL_API_KEYS=key1,key2 (or FREEMODEL_API_KEY, or FREEMODEL_API_KEY_1, FREEMODEL_API_KEY_2, ...)
freemodel_keyring = KeyRing(("FREEMODEL_API_KEYS", "FREEMODEL_API_KEY"), numbered_prefix="FREEMODEL_API_KEY")

# ---- Cloudflare Workers AI (MANY accounts, rotated) --------------------------
# Every account is one "ACCOUNT_ID:API_TOKEN" entry in the key ring, so rotation + failover
# work exactly like the other providers: account1, account2, ..., accountN, account1, ...
# Configure with any of (they can be combined):
#   CLOUDFLARE_ACCOUNTS=acct1:token1,acct2:token2
#   CLOUDFLARE_ACCOUNT_1=acct1:token1 , CLOUDFLARE_ACCOUNT_2=acct2:token2 , ...
#   CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN              (single account)
#   CLOUDFLARE_ACCOUNT_ID_1 + CLOUDFLARE_API_TOKEN_1 , ..._2   (numbered pairs)
CF_API_BASE = os.environ.get("CLOUDFLARE_API_BASE", "https://api.cloudflare.com/client/v4").rstrip("/")
# An account that used up its daily free neurons rests this long (quota resets 00:00 UTC).
CF_QUOTA_COOLDOWN = int(os.environ.get("CLOUDFLARE_QUOTA_COOLDOWN", "3600"))

_CF_DEFAULT_CHAT_MODELS = (
    "@cf/openai/gpt-oss-120b,@cf/openai/gpt-oss-20b,@cf/meta/llama-3.3-70b-instruct-fp8-fast,"
    "@cf/meta/llama-4-scout-17b-16e-instruct,@cf/meta/llama-3.2-11b-vision-instruct,@cf/meta/llama-guard-3-8b,"
    "@cf/qwen/qwen3.8-27b,@cf/qwen/qwen2.5-coder-32b-instruct,@cf/deepseek-ai/deepseek-v4.1-flash-1017,"
    "@cf/zai-org/glm-5.3,@cf/zai-org/glm-4.7-flash,@cf/google/gemma-4-26b-a4b-it,"
    "@cf/mistralai/mistral-small-3.1-24b-instruct,@cf/ibm-granite/granite-4.0-h-micro,"
    "@cf/thinkingmachines/inkling-2-small,@cf/swiss-ai/apertus-v1.5-8b,@cf/utter-project/eurollm-9b-it,"
    "@cf/aisingapore/gemma-sea-lion-v4-27b-it,@cf/daily-co/phonellm-mini-alpha-2,"
    "@cf/cloudflare/clairic,@cf/cloudflare/clairic-flash,@cf/cloudflare/clef,@cf/cloudflare/clef-flash,"
    "@cf/cloudflare/clef-omni"
)
CLOUDFLARE_MODELS = [
    m.strip() for m in os.environ.get("CLOUDFLARE_MODELS", _CF_DEFAULT_CHAT_MODELS).split(",") if m.strip()
]
# short name -> full model id
CLOUDFLARE_IMAGE_MODELS = {
    "flux-1-schnell": "@cf/black-forest-labs/flux-1-schnell",
    "flux-2-klein-4b": "@cf/black-forest-labs/flux-2-klein-4b",
    "flux-2-klein-9b": "@cf/black-forest-labs/flux-2-klein-9b",
    "flux-2-dev": "@cf/black-forest-labs/flux-2-dev",
    "phoenix-1.0": "@cf/leonardo/phoenix-1.0",
    "lucid-origin": "@cf/leonardo/lucid-origin",
    "sdxl": "@cf/stabilityai/stable-diffusion-xl-base-1.0",
    "sdxl-lightning": "@cf/bytedance/stable-diffusion-xl-lightning",
    "dreamshaper-8-lcm": "@cf/lykon/dreamshaper-8-lcm",
}
CLOUDFLARE_WHISPER_MODELS = {
    "whisper": "@cf/openai/whisper",
    "whisper-large-v3-turbo": "@cf/openai/whisper-large-v3-turbo",
}
CLOUDFLARE_EMBEDDING_MODELS = [
    "@cf/baai/bge-m3", "@cf/baai/bge-small-en-v1.5", "@cf/baai/bge-base-en-v1.5", "@cf/baai/bge-large-en-v1.5",
]

cf_keyring = KeyRing(("CLOUDFLARE_ACCOUNTS",), numbered_prefix="CLOUDFLARE_ACCOUNT")
for _sfx in [""] + [f"_{i}" for i in range(1, 51)]:
    _a = (os.environ.get(f"CLOUDFLARE_ACCOUNT_ID{_sfx}") or "").strip()
    _t = (os.environ.get(f"CLOUDFLARE_API_TOKEN{_sfx}") or "").strip()
    if _a and _t:
        cf_keyring.add(f"{_a}:{_t}")


def cf_split(entry):
    """"ACCOUNT_ID:API_TOKEN" -> (account_id, token)."""
    acct, sep, token = (entry or "").partition(":")
    acct, token = acct.strip(), token.strip()
    if not sep or not acct or not token:
        raise ProviderError("Cloudflare entries must look like ACCOUNT_ID:API_TOKEN")
    return acct, token


def cf_error_for(status, body, label="Cloudflare"):
    """Map a failed Cloudflare HTTP response to the right exception (rotate account or give up)."""
    low = (body or "").lower()
    # error 4006 = the account's free daily neuron allowance is used up -> long rest, go to next account
    if re.search(r'"code"\s*:\s*4006', body or "") or "daily free allocation" in low:
        return ProviderAuthError(f"{label} account out of free neurons today: HTTP {status}: {body}",
                                 hard=True, cooldown=CF_QUOTA_COOLDOWN)
    if status in (401, 403):
        return ProviderAuthError(f"{label} account/token rejected: HTTP {status}: {body}", hard=True)
    if status == 429:
        return ProviderAuthError(f"{label} rate limit: HTTP 429: {body}")
    if status == 408 or status >= 500:
        return ProviderRetryable(f"{label} server error HTTP {status}: {body}")
    return ProviderError(f"{label} error HTTP {status}: {body}")


# ---- Groq keys (rotated too) ------------------------------------------------
# GROQ_API_KEYS=key1,key2 (or GROQ_API_KEY, or GROQ_API_KEY_1, GROQ_API_KEY_2, ...)
groq_keyring = KeyRing(("GROQ_API_KEYS", "GROQ_API_KEY"), numbered_prefix="GROQ_API_KEY")


class ProviderError(Exception):
    """Non-retryable provider error (bad request, unknown model...)."""


class ProviderRetryable(ProviderError):
    """Temporary error (network, 5xx, bad first chunk): try the next key."""


class ProviderAuthError(ProviderRetryable):
    """Key rejected / out of credit / rate limited: try the next key."""

    def __init__(self, msg, hard=False, cooldown=None):
        super().__init__(msg)
        self.hard = hard
        self.cooldown = cooldown  # optional custom rest time (seconds) for this key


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


def _match_models(name, models, prefixes, aliases=True):
    """Map a requested name to an id from ``models``, or None.

    Accepts the exact id, ``<prefix>/<id>`` / ``<prefix>:<id>`` and (optionally)
    short aliases such as ``minimax`` / ``glm`` / ``glm-5.3-flash``.
    An explicit prefix also lets unknown ids through, so new models work
    without editing the list.
    """
    n = (name or "").strip()
    low = n.lower()
    explicit = False
    for pre in prefixes:
        if low.startswith((pre + "/", pre + ":")):
            n, low, explicit = n[len(pre) + 1:], low[len(pre) + 1:], True
            break
    for m in models:
        if low == m.lower():
            return m
    if aliases or explicit:
        for m in models:
            tail = m.split("/")[-1].lower()
            if low == tail or low == tail.split("-")[0]:  # "glm-5.3-flash" or just "glm"
                return m
    if explicit:
        hits = [m for m in models if low and low in m.lower()]
        return hits[0] if len(hits) == 1 else n
    return None


def _match_gonka(name):
    return _match_models(name, GONKA_MODELS, ("gonka",))


def _match_nvidia(name):
    # exact ids (e.g. "nvidia/nemotron-3-ultra-550b-a55b") work as-is;
    # short aliases need the "nim/" or "nvidia:" prefix so they never clash with Gonka's.
    return _match_models(name, NVIDIA_MODELS, ("nim", "nvidia"), aliases=False)


def _fm_norm(name):
    """'Claude-Haiku-5.5' / 'claude-haiku-5-5' -> 'claude-haiku-5-5' (dots and dashes are interchangeable)."""
    return (name or "").strip().lower().replace(".", "-").replace("_", "-")


def _match_freemodel(name):
    """Map a requested name to a FreeModel model id, or None.

    Bare exact ids (``claude-haiku-5.5``, ``gpt-6-luna``) work as-is, and dots/dashes are
    interchangeable (``claude-haiku-5-5`` -> ``claude-haiku-5.5``). With the ``fm/`` or
    ``freemodel/`` prefix you can also use short aliases (``fm/claude``) and any id not in the
    list is passed straight through, so new FreeModel models work without editing the code.
    """
    n = (name or "").strip()
    low = n.lower()
    explicit = False
    for pre in ("freemodel/", "freemodel:", "fm/", "fm:"):
        if low.startswith(pre):
            n, low, explicit = n[len(pre):], low[len(pre):], True
            break
    norm = _fm_norm(n)
    for m in FREEMODEL_MODELS:
        if norm == _fm_norm(m):
            return m
    if explicit:
        if low in FREEMODEL_ALIASES:
            return FREEMODEL_ALIASES[low]
        hits = [m for m in FREEMODEL_MODELS if norm and norm in _fm_norm(m)]
        return hits[0] if len(hits) == 1 else n
    return None


def _match_cloudflare(name):
    """Map a requested name to a Cloudflare model id.

    Accepts the full id (``@cf/openai/gpt-oss-120b``), ``cf/<id without @cf/>``,
    ``cf/<short name>`` (``cf/gpt-oss-120b``), and passes unknown ids through so
    new Cloudflare models work without editing the list.
    """
    n = (name or "").strip()
    low = n.lower()
    for pre in ("cloudflare/", "cloudflare:", "cf/", "cf:"):
        if low.startswith(pre):
            n, low = n[len(pre):], low[len(pre):]
            break
    if low.startswith("@cf/"):
        return n
    for m in CLOUDFLARE_MODELS:
        ml = m.lower()
        if low in (ml, ml[4:], ml.split("/")[-1]):
            return m
    hits = [m for m in CLOUDFLARE_MODELS if low and low in m.lower()]
    if len(hits) == 1:
        return hits[0]
    return "@cf/" + n if "/" in n else n


async def resolve_model(model, has_image=False):
    """Return "provider:model_id". Raises ModelNotAllowed for paid models.

    Any request that contains an image is served by Groq (GROQ_VISION_MODEL),
    never by OpenRouter. An explicit ``groq/<model>`` choice is respected.
    """
    model = (model or "ahari").strip()
    low = model.lower()

    if low.startswith(("groq/", "groq:")):
        return "groq:" + model[5:]

    # Cloudflare Workers AI: "@cf/<vendor>/<model>", "cf/<model>" or "cloudflare/<model>"
    if low.startswith(("@cf/", "cf/", "cf:", "cloudflare/", "cloudflare:")):
        return f"cloudflare:{_match_cloudflare(model)}"

    # FreeModel (Claude / GPT / Gemini / Grok): exact ids, or the fm/ / freemodel/ prefix.
    # Checked before the vision shortcut so an explicit FreeModel model also receives images.
    fm = _match_freemodel(model)
    if fm:
        return f"freemodel:{fm}"

    # explicit prefixes first, then exact ids, then Gonka short aliases
    if low.startswith(("nim/", "nim:", "nvidia:")):
        return f"nvidia:{_match_nvidia(model)}"
    if low.startswith(("gonka/", "gonka:")):
        return f"gonka:{_match_gonka(model)}"
    for m in NVIDIA_MODELS:
        if low == m.lower() and not any(low == g.lower() for g in GONKA_MODELS):
            return f"nvidia:{m}"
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
    for m in NVIDIA_MODELS:
        data.append({"id": m, "object": "model", "owned_by": "nvidia",
                     "description": "NVIDIA NIM model (also usable as nim/" + m.split("/")[-1] + ")"})
    for m in NVIDIA_EMBEDDING_MODELS:
        data.append({"id": m, "object": "model", "owned_by": "nvidia", "embeddings": True,
                     "description": "Text embeddings via POST /v1/embeddings"})
    for m in CLOUDFLARE_MODELS:
        data.append({"id": m, "object": "model", "owned_by": "cloudflare",
                     "description": "Cloudflare Workers AI chat model (also usable as cf/" + m.split("/")[-1] + ")"})
    for short, full in CLOUDFLARE_IMAGE_MODELS.items():
        data.append({"id": full, "object": "model", "owned_by": "cloudflare", "image_generation": True,
                     "description": f"Image generation via POST /v1/images/generations (model: {short})"})
    for short, full in CLOUDFLARE_WHISPER_MODELS.items():
        data.append({"id": full, "object": "model", "owned_by": "cloudflare", "audio_transcription": True,
                     "description": f"Speech-to-text via POST /v1/audio/transcriptions (model: cf/{short})"})
    for m in CLOUDFLARE_EMBEDDING_MODELS:
        data.append({"id": m, "object": "model", "owned_by": "cloudflare", "embeddings": True,
                     "description": "Text embeddings via POST /v1/embeddings"})
    for m in FREEMODEL_MODELS:
        data.append({"id": m, "object": "model", "owned_by": "freemodel",
                     "free_plan": m in FREEMODEL_FREE_PLAN,
                     "description": "FreeModel model (also usable as fm/" + m + ")"})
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
                    if label == "Cloudflare":
                        raise cf_error_for(code, body)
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
            url = base_url(key) if callable(base_url) else base_url  # per-key URL (Cloudflare accounts)
            async for obj in _openai_once(label, url, key, payload, headers):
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
            ring.mark_failure(key, hard=exc.hard, cooldown=exc.cooldown)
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


async def freemodel_chat(model, messages, **kw):
    """FreeModel (Claude / GPT / Gemini / Grok), rotated keys with failover."""
    async for c in _rotating_chat(
        "FreeModel", freemodel_keyring, FREEMODEL_BASE_URL, model, messages,
        header_fn=lambda key: {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        env_hint="FREEMODEL_API_KEYS", **kw,
    ):
        yield c


async def cloudflare_chat(model, messages, **kw):
    """Cloudflare Workers AI (OpenAI-compatible endpoint), rotating across all configured accounts."""
    async for c in _rotating_chat(
        "Cloudflare", cf_keyring,
        lambda key: f"{CF_API_BASE}/accounts/{cf_split(key)[0]}/ai/v1",
        model, messages,
        header_fn=lambda key: {"Authorization": f"Bearer {cf_split(key)[1]}", "Content-Type": "application/json"},
        env_hint="CLOUDFLARE_ACCOUNTS (account_id:api_token,account_id:api_token,...)", **kw,
    ):
        yield c


async def nvidia_chat(model, messages, **kw):
    """NVIDIA NIM, rotated keys. reasoning_effort is optional and dropped if a model rejects it."""
    extra = dict(kw.pop("extra", None) or {})
    if NVIDIA_REASONING_EFFORT and "reasoning_effort" not in extra:
        extra["reasoning_effort"] = NVIDIA_REASONING_EFFORT
    for attempt in (0, 1):
        started = False
        try:
            async for c in _rotating_chat(
                "NVIDIA", nvidia_keyring, NVIDIA_BASE_URL, model, messages,
                header_fn=lambda key: {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                env_hint="NVIDIA_API_KEYS", extra=extra, **kw,
            ):
                started = True
                yield c
            return
        except ProviderError as exc:
            if attempt == 0 and not started and extra.get("reasoning_effort") and "HTTP 400" in str(exc):
                extra.pop("reasoning_effort", None)  # some models reject it: retry without
                continue
            raise


# ---------------------------------------------------------------------------
# Groq (audio transcription + optional chat passthrough)
# ---------------------------------------------------------------------------

_groq_clients = {}


def get_groq_client(key=None):
    """AsyncGroq client for ``key`` (default: next key in the rotation)."""
    if groq_keyring.count == 0:
        raise ProviderError(
            "Groq keys are not configured on the server. Add GROQ_API_KEYS=key1,key2 in Railway Variables."
        )
    key = key or groq_keyring.next()
    if key not in _groq_clients:
        from groq import AsyncGroq

        _groq_clients[key] = AsyncGroq(api_key=key)
    return _groq_clients[key]


def _groq_key_problem(exc):
    """True if the error is about the key (invalid / rate limited), so another key may work."""
    code = _groq_status(exc)
    return code in (401, 402, 429) or (code == 403 and "model" not in str(exc).lower())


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
        model_failed = False
        for _ in range(max(groq_keyring.count, 1)):
            key = groq_keyring.next() if groq_keyring.count else None
            started = False
            try:
                client = get_groq_client(key)
                stream = await client.chat.completions.create(model=mid, **base)
                async for chunk in stream:
                    obj = chunk.model_dump()
                    if not obj.get("usage") and getattr(chunk, "x_groq", None) and getattr(chunk.x_groq, "usage", None):
                        obj["usage"] = chunk.x_groq.usage.model_dump()
                    started = True
                    yield _normalize_chunk(obj)
                if key:
                    groq_keyring.mark_success(key)
                return
            except ProviderError:
                raise
            except Exception as exc:
                last_exc = exc
                if started:
                    raise ProviderError(f"Groq error: {exc}") from exc
                if key and _groq_key_problem(exc):
                    groq_keyring.mark_failure(key, hard=True)  # try the next key
                    continue
                if _groq_can_fallback(exc):
                    model_failed = True  # try the next model
                    break
                raise ProviderError(f"Groq error: {exc}") from exc
        if not model_failed and last_exc is not None and _groq_key_problem(last_exc):
            raise ProviderError(f"All Groq keys failed: {last_exc}") from last_exc
    raise ProviderError(f"Groq error (all models failed): {last_exc}") from last_exc


async def groq_transcribe(file_bytes, filename, model=None, response_format="json", language=None, temperature=0.0):
    kwargs = dict(
        file=(filename or "audio.m4a", file_bytes),
        model=model or GROQ_WHISPER_MODEL,
        response_format=response_format,
        temperature=temperature,
    )
    if language:
        kwargs["language"] = language
    last_exc = None
    for _ in range(max(groq_keyring.count, 1)):
        key = groq_keyring.next() if groq_keyring.count else None
        try:
            result = await get_groq_client(key).audio.transcriptions.create(**kwargs)
            if key:
                groq_keyring.mark_success(key)
            return result
        except ProviderError:
            raise
        except Exception as exc:
            last_exc = exc
            if key and _groq_key_problem(exc):
                groq_keyring.mark_failure(key, hard=True)
                continue
            raise ProviderError(f"Groq error: {exc}") from exc
    raise ProviderError(f"All Groq keys failed: {last_exc}") from last_exc


# ---------------------------------------------------------------------------
# Helpers shared by /v1/chat/completions and the agent
# ---------------------------------------------------------------------------

def chat_stream(provider, model, messages, **kw):
    if provider == "groq":
        return groq_chat(model, messages, **kw)
    if provider == "gonka":
        return gonka_chat(model, messages, **kw)
    if provider == "nvidia":
        return nvidia_chat(model, messages, **kw)
    if provider == "freemodel":
        return freemodel_chat(model, messages, **kw)
    if provider == "cloudflare":
        return cloudflare_chat(model, messages, **kw)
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


async def nvidia_embed(model, texts):
    """Embeddings from NVIDIA NIM, rotating keys. Returns one vector per text."""
    last = "no NVIDIA keys configured (set NVIDIA_API_KEYS)"
    async with httpx.AsyncClient(timeout=60.0) as client:
        for _ in range(nvidia_keyring.count):
            key = nvidia_keyring.next()
            body = {"model": model, "input": texts, "input_type": "query", "encoding_format": "float"}
            try:
                r = await client.post(f"{NVIDIA_BASE_URL}/embeddings", json=body, headers=_headers(key))
                if r.status_code in (400, 422):  # model may not accept input_type
                    body.pop("input_type")
                    r = await client.post(f"{NVIDIA_BASE_URL}/embeddings", json=body, headers=_headers(key))
            except httpx.HTTPError as exc:
                nvidia_keyring.mark_failure(key)
                last = f"network error: {exc}"
                continue
            if r.status_code == 200:
                nvidia_keyring.mark_success(key)
                return [d["embedding"] for d in r.json()["data"]]
            last = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code not in (401, 402, 403, 408, 429) and r.status_code < 500:
                break
            nvidia_keyring.mark_failure(key, hard=r.status_code in (401, 402, 403))
    raise ProviderError(f"NVIDIA embeddings failed: {last}")

"""Cloudflare Workers AI beyond chat: image generation, Whisper speech-to-text, embeddings.

Every call goes through :func:`cf_post`, which walks the configured Cloudflare accounts
(``CLOUDFLARE_ACCOUNTS=acct1:token1,acct2:token2`` ...) round-robin and fails over to the
next account on a bad token, a rate limit, a server error, or an exhausted daily free
quota (error 4006). Chat completions live in providers.py (``cloudflare_chat``).

REST shape: POST https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}
"""
import base64
import os

import httpx

from . import providers
from .providers import ProviderAuthError, ProviderError, ProviderRetryable, cf_keyring, cf_split

CF_TIMEOUT = float(os.environ.get("CLOUDFLARE_TIMEOUT", "180"))


# ---------------------------------------------------------------------------
# Core: one request, rotating over accounts
# ---------------------------------------------------------------------------

async def cf_post(model_id, *, json_body=None, files=None, content=None, content_type=None, timeout=CF_TIMEOUT):
    """POST to ``/ai/run/<model_id>`` using the next healthy account. Returns the httpx.Response."""
    if cf_keyring.count == 0:
        raise ProviderError(
            "Cloudflare accounts are not configured on the server. Add them in Railway: Settings -> Variables -> "
            "CLOUDFLARE_ACCOUNTS = account_id:api_token,account_id:api_token , then redeploy."
        )
    last = None
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=30.0)) as client:
        for _ in range(cf_keyring.count):
            entry = cf_keyring.next()
            account_id, token = cf_split(entry)
            headers = {"Authorization": f"Bearer {token}"}
            if content_type:
                headers["Content-Type"] = content_type
            url = f"{providers.CF_API_BASE}/accounts/{account_id}/ai/run/{model_id}"
            try:
                resp = await client.post(url, headers=headers, json=json_body, files=files, content=content)
            except httpx.HTTPError as exc:
                cf_keyring.mark_failure(entry)
                last = ProviderRetryable(f"Cloudflare network error: {exc}")
                continue
            if resp.status_code == 200:
                cf_keyring.mark_success(entry)
                return resp
            err = providers.cf_error_for(resp.status_code, resp.text[:500])
            if isinstance(err, ProviderAuthError):
                cf_keyring.mark_failure(entry, hard=err.hard, cooldown=err.cooldown)
            elif isinstance(err, ProviderRetryable):
                cf_keyring.mark_failure(entry)
            else:
                raise err  # bad request / unknown model: another account will not help
            last = err
    raise ProviderError(f"All Cloudflare accounts failed: {last}")


def _unwrap(resp):
    """Cloudflare JSON envelope -> the ``result`` object."""
    data = resp.json()
    if isinstance(data, dict) and data.get("success") is False:
        raise ProviderError(f"Cloudflare error: {data.get('errors')}")
    return data.get("result", data) if isinstance(data, dict) else data


# ---------------------------------------------------------------------------
# Image generation
# ---------------------------------------------------------------------------

def resolve_image_model(name):
    """Short name / full id / alias -> full ``@cf/...`` id, or None if it is not an image model."""
    n = (name or "").strip()
    low = n.lower()
    for pre in ("cloudflare/", "cloudflare:", "cf/", "cf:"):
        if low.startswith(pre):
            n, low = n[len(pre):], low[len(pre):]
            break
    for short, full in providers.CLOUDFLARE_IMAGE_MODELS.items():
        if low in (short, full.lower(), full.lower()[4:], full.lower().split("/")[-1]):
            return full
    if low.startswith("@cf/"):
        return n  # any other Cloudflare text-to-image model id
    return None


async def generate_image_bytes(model_id, prompt, width=1024, height=1024, steps=None,
                               negative_prompt="", seed=None, guidance=None):
    """Generate one image with a Cloudflare text-to-image model. Returns raw image bytes.

    ``steps`` (quality) and ``guidance`` are applied where the model supports them:
    schnell 1-8 steps, Stable Diffusion 1-20 steps / guidance 0-20, phoenix 1-50 steps / guidance 2-10,
    lucid-origin 1-40 steps / guidance 0-10. FLUX.2 has neither.
    """
    if "flux-2" in model_id:
        # FLUX.2 models take multipart/form-data, not JSON
        fields = {
            "prompt": (None, prompt),
            "width": (None, str(width)),
            "height": (None, str(height)),
        }
        if seed is not None:
            fields["seed"] = (None, str(seed))
        resp = await cf_post(model_id, files=fields)
    elif "flux-1-schnell" in model_id:
        # schnell: no width/height, steps max 8
        body = {"prompt": prompt, "steps": max(1, min(int(steps or 4), 8))}
        resp = await cf_post(model_id, json_body=body)
    elif any(k in model_id for k in ("stable-diffusion", "dreamshaper")):
        # Stable Diffusion family: width/height + num_steps, answers with raw PNG bytes
        body = {"prompt": prompt, "width": width, "height": height}
        if steps:
            body["num_steps"] = max(1, min(int(steps), 20))
        if guidance is not None:
            body["guidance"] = max(0.0, min(float(guidance), 20.0))
        if negative_prompt:
            body["negative_prompt"] = negative_prompt
        if seed is not None:
            body["seed"] = seed
        resp = await cf_post(model_id, json_body=body)
    else:
        # Leonardo models (phoenix, lucid-origin)
        phoenix = "phoenix" in model_id
        body = {"prompt": prompt, "width": width, "height": height}
        if steps:
            body["num_steps"] = max(1, min(int(steps), 50 if phoenix else 40))
        if guidance is not None:
            body["guidance"] = max(2.0 if phoenix else 0.0, min(float(guidance), 10.0))
        if negative_prompt:
            body["negative_prompt"] = negative_prompt
        if seed is not None:
            body["seed"] = max(0, seed)
        resp = await cf_post(model_id, json_body=body)

    if "application/json" in resp.headers.get("content-type", ""):
        result = _unwrap(resp)
        b64 = result.get("image") if isinstance(result, dict) else None
        if not b64:
            raise ProviderError("Cloudflare returned no image (the prompt may have been blocked)")
        return base64.b64decode(b64)
    return resp.content  # some models answer with raw image bytes


# ---------------------------------------------------------------------------
# Whisper (speech to text)
# ---------------------------------------------------------------------------

def resolve_whisper(name):
    """``cf/whisper`` / ``@cf/openai/whisper-large-v3-turbo`` ... -> full model id, else None (= use Groq)."""
    n = (name or "").strip()
    low = n.lower()
    if not low.startswith(("@cf/", "cf/", "cf:", "cloudflare/", "cloudflare:")):
        return None
    for pre in ("cloudflare/", "cloudflare:", "cf/", "cf:"):
        if low.startswith(pre):
            low = low[len(pre):]
            break
    for short, full in providers.CLOUDFLARE_WHISPER_MODELS.items():
        if low in (short, full.lower(), full.lower()[4:]):
            return full
    return None


async def transcribe(file_bytes, model_id, language=None):
    """Transcribe audio with a Cloudflare Whisper model.

    Returns {"text", "language", "words", "segments", "vtt"} (missing parts are empty).
    """
    if model_id.endswith("/whisper"):
        # original Whisper: raw audio bytes in the body
        resp = await cf_post(model_id, content=file_bytes, content_type="application/octet-stream")
    else:
        # whisper-large-v3-turbo: JSON with base64 audio
        body = {"audio": base64.b64encode(file_bytes).decode(), "task": "transcribe"}
        if language:
            body["language"] = language
        resp = await cf_post(model_id, json_body=body)
    r = _unwrap(resp) or {}
    info = r.get("transcription_info") or {}
    return {
        "text": (r.get("text") or "").strip(),
        "language": info.get("language") or language,
        "duration": info.get("duration"),
        "words": r.get("words") or [],
        "segments": r.get("segments") or [],
        "vtt": r.get("vtt") or "",
    }


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------

def resolve_embedding_model(name):
    n = (name or "").strip()
    low = n.lower()
    for pre in ("cloudflare/", "cloudflare:", "cf/", "cf:"):
        if low.startswith(pre):
            low = low[len(pre):]
            break
    for m in providers.CLOUDFLARE_EMBEDDING_MODELS:
        ml = m.lower()
        if low in (ml, ml[4:], ml.split("/")[-1]):
            return m
    return None


async def embed(model_id, texts):
    """Return a list of embedding vectors, one per input text."""
    resp = await cf_post(model_id, json_body={"text": texts})
    r = _unwrap(resp) or {}
    vectors = r.get("data") if isinstance(r, dict) else None
    if not vectors:
        raise ProviderError("Cloudflare returned no embeddings")
    return vectors

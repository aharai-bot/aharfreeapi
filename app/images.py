"""Image generation via NVIDIA Cosmos3 Nano (text2image), with rotated NVIDIA keys.

Hosted endpoint: POST https://ai.api.nvidia.com/v1/cosmos/nvidia/cosmos3-nano
Request : {"model_mode": "text2image", "prompt": ..., "negative_prompt": ..., "resolution": "720", "num_frames": 1}
Response: {"b64_image": "<base64 JPEG>"}   (visually SynthID-watermarked by NVIDIA)
"""
import asyncio
import base64
import os
import time
import uuid

import httpx

from . import tools
from .providers import ProviderAuthError, ProviderError, ProviderRetryable, nvidia_keyring

NVIDIA_IMAGE_URL = os.environ.get(
    "NVIDIA_IMAGE_URL", "https://ai.api.nvidia.com/v1/cosmos/nvidia/cosmos3-nano"
)
NVCF_STATUS_URL = os.environ.get("NVCF_STATUS_URL", "https://api.nvcf.nvidia.com/v2/nvcf/pend/status")
IMAGE_RESOLUTION = os.environ.get("IMAGE_RESOLUTION", "720")  # default; "480" is faster
IMAGE_TIMEOUT = float(os.environ.get("IMAGE_TIMEOUT", "300"))
MAX_IMAGES_PER_REQUEST = 4

IMAGE_MODEL_ALIASES = {
    "", "cosmos3-nano", "nvidia/cosmos3-nano", "cosmos", "ahari-image", "image", "dall-e-3", "dall-e-2", "gpt-image-1",
}


def _resolution_from_size(size):
    """OpenAI-style "1024x1024" -> "480" or "720" (Cosmos3 resolution tiers)."""
    try:
        w, h = (int(x) for x in str(size).lower().split("x"))
        return "480" if min(w, h) <= 512 else "720"
    except (ValueError, TypeError):
        return None


def _extract_b64(data):
    if not isinstance(data, dict):
        return None
    for k in ("b64_image", "b64_json", "image"):
        if isinstance(data.get(k), str) and data[k]:
            return data[k]
    for k in ("artifacts", "data", "images"):  # tolerate other response shapes
        items = data.get(k)
        if isinstance(items, list) and items:
            b = _extract_b64(items[0]) or (items[0].get("base64") if isinstance(items[0], dict) else None)
            if b:
                return b
    return None


async def _one_request(client, key, body):
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    try:
        resp = await client.post(NVIDIA_IMAGE_URL, json=body, headers=headers)
        # long-running request: NVCF answers 202 + NVCF-REQID, then we poll until it finishes
        deadline = time.time() + IMAGE_TIMEOUT
        while resp.status_code == 202:
            req_id = resp.headers.get("NVCF-REQID") or resp.headers.get("nvcf-reqid")
            if not req_id or time.time() > deadline:
                raise ProviderRetryable("NVIDIA image request timed out while queued")
            await asyncio.sleep(2)
            resp = await client.get(f"{NVCF_STATUS_URL}/{req_id}", headers=headers)
    except httpx.HTTPError as exc:
        raise ProviderRetryable(f"NVIDIA image network error: {exc}") from exc

    code = resp.status_code
    if code != 200:
        text = resp.text[:500]
        if code in (401, 402, 403):
            raise ProviderAuthError(f"NVIDIA key rejected: HTTP {code}: {text}", hard=True)
        if code == 429:
            raise ProviderAuthError(f"NVIDIA rate limit: HTTP 429: {text}")
        if code == 408 or code >= 500:
            raise ProviderRetryable(f"NVIDIA image server error HTTP {code}: {text}")
        raise ProviderError(f"NVIDIA image error HTTP {code}: {text}")
    b64 = _extract_b64(resp.json())
    if not b64:
        raise ProviderError("NVIDIA returned no image (the prompt may have been blocked by safety filters)")
    return b64


async def generate_image_b64(prompt, negative_prompt="", resolution=None, seed=None, steps=None):
    """Generate one image; rotates NVIDIA keys on auth/rate-limit/server errors. Returns base64 JPEG."""
    if nvidia_keyring.count == 0:
        raise ProviderError(
            "NVIDIA keys are not configured on the server. Add NVIDIA_API_KEYS=key1,key2 in Railway Variables."
        )
    body = {
        "model_mode": "text2image",
        "prompt": prompt,
        "negative_prompt": negative_prompt or "",
        "resolution": str(resolution or IMAGE_RESOLUTION),
        "num_frames": 1,
    }
    if seed is not None:
        body["seed"] = seed
    if steps is not None:
        body["num_inference_steps"] = steps

    last = None
    async with httpx.AsyncClient(timeout=httpx.Timeout(IMAGE_TIMEOUT, connect=30.0)) as client:
        for _ in range(nvidia_keyring.count):
            key = nvidia_keyring.next()
            try:
                b64 = await _one_request(client, key, body)
                nvidia_keyring.mark_success(key)
                return b64
            except ProviderAuthError as exc:
                nvidia_keyring.mark_failure(key, hard=exc.hard)
                last = exc
            except ProviderRetryable as exc:
                nvidia_keyring.mark_failure(key)
                last = exc
    raise ProviderError(f"All NVIDIA keys failed: {last}")


def save_image(b64, base_url=""):
    """Write the JPEG into the sandbox and return (relative_path, public_url)."""
    raw = base64.b64decode(b64, validate=False)
    rel = f"images/{uuid.uuid4().hex}.jpg"
    path = tools.safe_path(rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(raw)
    return rel, tools.make_public_url(base_url, rel)


async def generate_images(prompt, n=1, size=None, resolution=None, negative_prompt="",
                          seed=None, steps=None, response_format="url", base_url=""):
    n = max(1, min(int(n or 1), MAX_IMAGES_PER_REQUEST))
    res = resolution or _resolution_from_size(size)
    results = await asyncio.gather(*[
        generate_image_b64(prompt, negative_prompt, res, None if seed is None else seed + i, steps)
        for i in range(n)
    ])
    data = []
    for b64 in results:
        _rel, url = save_image(b64, base_url)
        item = {"url": url}
        if response_format == "b64_json":
            item = {"b64_json": b64, "url": url}
        data.append(item)
    return {"created": int(time.time()), "model": "nvidia/cosmos3-nano", "data": data}

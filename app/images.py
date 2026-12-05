"""Image generation via Cloudflare Workers AI text-to-image models (replaces NVIDIA Cosmos3 Nano).

Models (pass the short name, ``cf/<short>`` or the full ``@cf/...`` id as ``model``):
    flux-1-schnell (default, fastest) · flux-2-klein-4b · flux-2-klein-9b · flux-2-dev
    phoenix-1.0 · lucid-origin
Requests rotate across all configured Cloudflare accounts (see app/cloudflare.py).
"""
import asyncio
import base64
import os
import time
import uuid

from . import cloudflare, tools
from .providers import CLOUDFLARE_IMAGE_MODELS, ProviderError

MAX_IMAGES_PER_REQUEST = 4
DEFAULT_IMAGE_MODEL = os.environ.get("IMAGE_MODEL", "flux-1-schnell")
DEFAULT_SIZE = os.environ.get("IMAGE_SIZE", "1024x1024")

# OpenAI-style / generic names that just mean "give me your default image model"
IMAGE_MODEL_ALIASES = {"", "ahari-image", "image", "dall-e-3", "dall-e-2", "gpt-image-1"}


def resolve_image_model(name):
    """Return the full Cloudflare model id for ``name`` or None if it is not a known image model."""
    if (name or "").strip().lower() in IMAGE_MODEL_ALIASES:
        name = DEFAULT_IMAGE_MODEL
    return cloudflare.resolve_image_model(name)


def _dims_from_size(size):
    """OpenAI-style "1024x1024" -> (w, h), snapped to multiples of 16 within 256..2048."""
    try:
        w, h = (int(x) for x in str(size or DEFAULT_SIZE).lower().split("x"))
    except (ValueError, TypeError):
        w, h = 1024, 1024
    snap = lambda v: max(256, min(2048, round(v / 16) * 16))
    return snap(w), snap(h)


def _extension(raw):
    if raw[:3] == b"\xff\xd8\xff":
        return "jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return "jpg"


def save_image(raw, base_url=""):
    """Write the image into the sandbox and return (relative_path, public_url)."""
    rel = f"images/{uuid.uuid4().hex}.{_extension(raw)}"
    path = tools.safe_path(rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(raw)
    return rel, tools.make_public_url(base_url, rel)


async def generate_images(prompt, n=1, size=None, model=None, negative_prompt="",
                          seed=None, steps=None, response_format="url", base_url=""):
    model_id = resolve_image_model(model)
    if not model_id:
        raise ProviderError(
            f"Unknown image model '{model}'. Use one of: {', '.join(CLOUDFLARE_IMAGE_MODELS)}"
        )
    n = max(1, min(int(n or 1), MAX_IMAGES_PER_REQUEST))
    width, height = _dims_from_size(size)
    results = await asyncio.gather(*[
        cloudflare.generate_image_bytes(
            model_id, prompt, width=width, height=height, steps=steps,
            negative_prompt=negative_prompt, seed=None if seed is None else seed + i,
        )
        for i in range(n)
    ])
    data = []
    for raw in results:
        _rel, url = save_image(raw, base_url)
        item = {"url": url}
        if response_format == "b64_json":
            item = {"b64_json": base64.b64encode(raw).decode(), "url": url}
        data.append(item)
    return {"created": int(time.time()), "model": model_id, "data": data}

"""Image generation via Cloudflare Workers AI text-to-image models (replaces NVIDIA Cosmos3 Nano).

Models (pass the short name, ``cf/<short>`` or the full ``@cf/...`` id as ``model``):
    flux-1-schnell (default, fastest) · flux-2-klein-4b · flux-2-klein-9b · flux-2-dev
    phoenix-1.0 · lucid-origin · sdxl · sdxl-lightning · dreamshaper-8-lcm

Sizes: ``size`` may be pixels ("1024x1024"), a ratio ("16:9") or a preset ("widescreen"), and
``aspect_ratio`` ("16:9", "9:16", "4:3", "21:9" ...) can be sent on its own. Ratios keep roughly the
same pixel count as 1024x1024 (16:9 -> 1360x768).
Quality: ``quality`` = draft | standard | high | ultra (OpenAI names low / medium / high / hd / auto work too).
It sets the pixel budget (0.5 / 1 / 2 / 4 megapixels, so 16:9 'high' is about 1936x1088) and the diffusion
steps of the model. An explicit pixel ``size`` or ``steps`` always wins.
Requests rotate across all configured Cloudflare accounts (see app/cloudflare.py).
"""
import asyncio
import base64
import math
import os
import re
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


SUPPORTED_ASPECT_RATIOS = ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9", "9:21", "5:4", "4:5"]
ASPECT_PRESETS = {
    "square": "1:1", "landscape": "3:2", "portrait": "2:3",
    "widescreen": "16:9", "wide": "16:9", "youtube": "16:9", "desktop": "16:9",
    "vertical": "9:16", "story": "9:16", "tall": "9:16", "mobile": "9:16", "reel": "9:16", "tiktok": "9:16",
    "ultrawide": "21:9", "cinematic": "21:9", "banner": "21:9",
}
SNAP, MIN_SIDE, MAX_SIDE = 16, 256, 2048
SCHNELL_FALLBACK = "flux-2-klein-4b"   # flux-1-schnell has no width/height, so non-square sizes use this


def _parse_dimension(value):
    """"1024x768" -> ("pixels", (1024, 768)); "16:9" / "widescreen" / "16x9" -> ("ratio", (16, 9)); else None."""
    s = str(value or "").strip().lower().replace(" ", "")
    s = ASPECT_PRESETS.get(s, s)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([:/x\u00d7*])(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    a, sep, b = float(m.group(1)), m.group(2), float(m.group(3))
    if a <= 0 or b <= 0:
        return None
    if sep in ":/" or (a <= 64 and b <= 64):
        return "ratio", (a, b)
    return "pixels", (a, b)


def _snap(v):
    return max(MIN_SIDE, min(MAX_SIDE, round(v / SNAP) * SNAP))


MP = 1024 * 1024
QUALITY_PRESETS = {                     # name -> pixel budget (used when no exact pixel size is given)
    "draft": MP // 2,                   # ~0.5 MP  (16:9 -> 960x544)  fastest
    "standard": MP,                     # ~1 MP    (16:9 -> 1360x768)
    "high": 2 * MP,                     # ~2 MP    (16:9 -> 1936x1088, about Full HD)
    "ultra": 4 * MP,                    # ~4 MP    (16:9 -> 2048x1152, the 2048 px side limit)
}
QUALITY_ALIASES = {
    "low": "draft", "fast": "draft", "quick": "draft",
    "medium": "standard", "auto": "standard", "default": "standard", "normal": "standard",
    "hd": "high", "best": "ultra", "max": "ultra",
}
SUPPORTED_QUALITIES = list(QUALITY_PRESETS)
# diffusion steps per quality (draft, standard, high, ultra); first matching model-id fragment wins.
# FLUX.2 models have no steps setting, so they only use the pixel budget.
QUALITY_STEPS = [
    ("flux-1-schnell", (2, 4, 6, 8)),
    ("stable-diffusion-xl-lightning", (2, 4, 6, 8)),
    ("stable-diffusion-xl-base", (10, 20, 20, 20)),
    ("dreamshaper", (2, 4, 8, 12)),
    ("phoenix", (15, 25, 35, 50)),
    ("lucid-origin", (15, 25, 32, 40)),
]
# biggest pixel budget each model handles well
MODEL_MAX_PIXELS = [("dreamshaper", 768 * 768), ("stable-diffusion-xl-lightning", MP), ("stable-diffusion-xl-base", 2 * MP)]


def resolve_quality(quality):
    """"hd" / "high" / None -> canonical name, or None when not given. Raises ProviderError if unknown."""
    q = str(quality or "").strip().lower()
    if not q:
        return None
    q = QUALITY_ALIASES.get(q, q)
    if q not in QUALITY_PRESETS:
        raise ProviderError(f"Invalid quality '{quality}'. Use one of: {', '.join(SUPPORTED_QUALITIES)} "
                            f"(or low, medium, high, hd, auto).")
    return q


def _quality_steps(model_id, quality):
    for frag, table in QUALITY_STEPS:
        if frag in model_id:
            return table[SUPPORTED_QUALITIES.index(quality)]
    return None


def _model_max_pixels(model_id):
    for frag, px in MODEL_MAX_PIXELS:
        if frag in model_id:
            return px
    return None


def resolve_dims(size=None, aspect_ratio=None, max_pixels=None, area=None):
    """Work out (width, height) from ``size`` and/or ``aspect_ratio``.

    * ``aspect_ratio`` ("16:9") wins for the shape; ``size`` (pixels) sets the scale (pixel count).
    * ``size`` may itself be a ratio or preset ("16:9", "widescreen").
    * ``area`` (pixel budget from ``quality``) sets the scale when no pixel size is given.
    * With no hint, IMAGE_SIZE (default 1024x1024) is used.
    Results are multiples of 16 within 256..2048. Raises ProviderError for an unreadable value.
    """
    for label, val in (("aspect_ratio", aspect_ratio), ("size", size)):
        if val not in (None, "") and _parse_dimension(val) is None:
            raise ProviderError(
                f"Invalid {label} '{val}'. Use e.g. 1024x1024, 1280x720, or a ratio like "
                f"{', '.join(SUPPORTED_ASPECT_RATIOS[:6])}."
            )
    ratio_spec = _parse_dimension(aspect_ratio) if aspect_ratio not in (None, "") else None
    size_spec = _parse_dimension(size) if size not in (None, "") else None
    default_spec = _parse_dimension(DEFAULT_SIZE) or ("pixels", (1024.0, 1024.0))

    ratio = None
    if ratio_spec:
        ratio = ratio_spec[1][0] / ratio_spec[1][1]
    elif size_spec and size_spec[0] == "ratio":
        ratio = size_spec[1][0] / size_spec[1][1]

    pixel_size = size_spec[1] if size_spec and size_spec[0] == "pixels" else None
    default_px = default_spec[1] if default_spec[0] == "pixels" else (1024.0, 1024.0)

    if pixel_size and ratio is None:  # exact pixel size: use it as given
        w, h = pixel_size
    elif ratio is None and area is None:  # nothing asked for: IMAGE_SIZE default
        w, h = default_px
    else:
        if pixel_size:
            budget = pixel_size[0] * pixel_size[1]
        elif area is not None:
            budget = area
        else:
            budget = default_px[0] * default_px[1]
        if ratio is None:
            ratio = default_px[0] / default_px[1]  # quality only: keep IMAGE_SIZE's shape
        if max_pixels:
            budget = min(budget, max_pixels)
        ratio = max(0.25, min(4.0, ratio))
        w, h = math.sqrt(budget * ratio), math.sqrt(budget / ratio)
        if max(w, h) > MAX_SIDE:  # keep the ratio intact instead of clipping one side
            f = MAX_SIDE / max(w, h)
            w, h = w * f, h * f
    return _snap(w), _snap(h)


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
                          seed=None, steps=None, response_format="url", base_url="", aspect_ratio=None,
                          quality=None, guidance=None):
    model_id = resolve_image_model(model)
    if not model_id:
        raise ProviderError(
            f"Unknown image model '{model}'. Use one of: {', '.join(CLOUDFLARE_IMAGE_MODELS)}"
        )
    n = max(1, min(int(n or 1), MAX_IMAGES_PER_REQUEST))
    q = resolve_quality(quality)

    # Quality sets the pixel budget; schnell is fixed at 1024x1024, others are capped at what they handle well
    budget = QUALITY_PRESETS[q] if q else None
    width, height = resolve_dims(size, aspect_ratio, max_pixels=_model_max_pixels(model_id), area=budget)

    note = None
    if "flux-1-schnell" in model_id:
        if abs(width - height) >= SNAP or width * height > 1.25 * MP:
            # schnell always renders 1024x1024, so use a fast model that honours width/height instead
            model_id = CLOUDFLARE_IMAGE_MODELS[SCHNELL_FALLBACK]
            note = f"flux-1-schnell only makes 1024x1024 images, so {SCHNELL_FALLBACK} was used for {width}x{height}."
        else:
            width = height = 1024
    if steps is None and q:
        steps = _quality_steps(model_id, q)

    results = await asyncio.gather(*[
        cloudflare.generate_image_bytes(
            model_id, prompt, width=width, height=height, steps=steps, guidance=guidance,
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
    out = {"created": int(time.time()), "model": model_id, "size": f"{width}x{height}",
           "quality": q or "standard", "data": data}
    if note:
        out["note"] = note
    return out

import gzip
import json
import os
import time
import uuid

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import agent, cloudflare, images, providers, tools
from .providers import cf_keyring, freemodel_keyring, gonka_keyring, groq_keyring, keyring, nvidia_keyring

class CachedStatic(StaticFiles):
    async def get_response(self, path, scope):
        if not (path == "fonts.css" or path.endswith(".woff2")):
            raise HTTPException(status_code=404)
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "public, max-age=604800"
        return resp


app = FastAPI(
    title="AharAPI — Free Universal AI API",
    description="OpenAI-compatible free AI API text chat on OpenRouter free models + Gonka + NVIDIA NIM + Cloudflare Workers AI (many accounts), all with rotated keys, image generation (FLUX / Leonardo / Stable Diffusion on Cloudflare, any aspect ratio), image understanding + audio transcription on Groq, tool calling and a terminal sandbox.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# ---------------------------------------------------------------------------
# Optional lightweight rate limiting (in-memory, per IP)
# ---------------------------------------------------------------------------

RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "120"))
_rate = {}
_rate_lock = __import__("threading").Lock()


def _check_rate(request: Request):
    if RATE_LIMIT_PER_MIN <= 0:
        return
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    with _rate_lock:
        hits = [t for t in _rate.get(ip, []) if now - t < 60]
        if len(hits) >= RATE_LIMIT_PER_MIN:
            raise HTTPException(status_code=429, detail=f"Rate limit exceeded ({RATE_LIMIT_PER_MIN}/min). It's a free API — please slow down.")
        hits.append(now)
        _rate[ip] = hits


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.url.path not in ("/health", "/") and not request.url.path.startswith("/static/"):
        try:
            _check_rate(request)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})
    return await call_next(request)


# ---------------------------------------------------------------------------
# Basic endpoints
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok", "time": int(time.time()), "sandbox": tools.sandbox_summary()}


@app.get("/envcheck")
async def envcheck():
    meta = {
        name: os.environ.get(name)
        for name in (
            "RAILWAY_PROJECT_ID",
            "RAILWAY_PROJECT_NAME",
            "RAILWAY_SERVICE_ID",
            "RAILWAY_SERVICE_NAME",
            "RAILWAY_ENVIRONMENT",
            "RAILWAY_ENVIRONMENT_NAME",
            "RAILWAY_GIT_REPO_OWNER",
            "RAILWAY_GIT_REPO_NAME",
            "RAILWAY_GIT_BRANCH",
            "RAILWAY_GIT_COMMIT_SHA",
            "RAILWAY_PRIVATE_DOMAIN",
        )
        if os.environ.get(name)
    }
    return {
        "has_openrouter_keys": bool(os.environ.get("OPENROUTER_API_KEYS") or os.environ.get("OPENROUTER_API_KEY")),
        "gonka_keys": gonka_keyring.count,
        "nvidia_keys": nvidia_keyring.count,
        "freemodel_keys": freemodel_keyring.count,
        "cloudflare_accounts": cf_keyring.count,
        "groq_keys": groq_keyring.count,
        "has_groq": groq_keyring.count > 0,
        "has_google": bool(os.environ.get("GOOGLE_API_KEY") and os.environ.get("GOOGLE_CSE_ID")),
        "railway_meta": meta,
        "env_var_names": sorted(
            name for name in os.environ if not name.upper().startswith(("PATH", "PYTHON", "HOME", "HOST", "TERM", "SHLVL", "PWD", "LANG", "LC_"))
        ),
    }


_DOCS_PATH = os.path.join(os.path.dirname(__file__), "static", "docs.html")


# ---------------------------------------------------------------------------
# Password for the HOME / DOCS PAGE only. The API (/v1/*, /health, /files/*) stays open and keyless.
# Open  https://<domain>/pwd?=<password>  (or type it into the form on "/") to unlock the page.
# Change it with the DOCS_PASSWORD env var in Railway.
# ---------------------------------------------------------------------------

DOCS_PASSWORD = os.environ.get("DOCS_PASSWORD", "aharmax123")
_DOCS_COOKIE = "ahar_docs"
_DOCS_COOKIE_VALUE = __import__("hashlib").sha256(("ahar-docs:" + DOCS_PASSWORD).encode()).hexdigest()

_LOGIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AharAPI — locked</title>
<meta name="color-scheme" content="light dark">
<link rel="stylesheet" href="/static/fonts.css">
<style>
:root{color-scheme:light dark;--bg:#f2f4f8;--panel:#fff;--fg:#0e1320;--mut:#566075;--bd:#cdd4e1;--ac:#4a3df0;--ac2:#c026d3;--err:#d3343a;--glow:rgba(74,61,240,.18);--glow2:rgba(192,38,211,.13);--sh:0 1px 2px rgba(14,19,32,.05),0 24px 60px -20px rgba(14,19,32,.25)}
@media (prefers-color-scheme:dark){:root{--bg:#080b12;--panel:#0f131d;--fg:#e8ecf5;--mut:#8d98b0;--bd:#2b3450;--ac:#8f84ff;--ac2:#e879f9;--err:#ff6b70;--glow:rgba(143,132,255,.2);--glow2:rgba(232,121,249,.1);--sh:0 1px 2px rgba(0,0,0,.4),0 24px 60px -20px rgba(0,0,0,.8)}}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;color:var(--fg);font:16px/1.6 "Instrument Sans",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased;
background:radial-gradient(700px 420px at 12% 8%,var(--glow),transparent 70%),radial-gradient(620px 420px at 92% 96%,var(--glow2),transparent 70%),var(--bg)}
body::before{content:"";position:fixed;inset:0;background-image:radial-gradient(color-mix(in srgb,var(--fg) 13%,transparent) 1px,transparent 1.4px);background-size:24px 24px;-webkit-mask-image:radial-gradient(ellipse at center,#000 0%,transparent 72%);mask-image:radial-gradient(ellipse at center,#000 0%,transparent 72%);opacity:.5;pointer-events:none}
form{position:relative;width:min(400px,100%);display:grid;gap:14px;padding:34px 30px 30px;border-radius:24px;background:var(--panel);border:1px solid color-mix(in srgb,var(--bd) 70%,transparent);box-shadow:var(--sh)}
.logo{width:48px;height:48px;border-radius:14px;display:grid;place-items:center;color:#fff;background:linear-gradient(135deg,var(--ac),var(--ac2));box-shadow:0 12px 26px -8px var(--glow),inset 0 1px 0 rgba(255,255,255,.35)}
.logo svg{width:25px;height:25px}
h1{margin:6px 0 0;font:800 1.7rem/1.1 "Bricolage Grotesque","Instrument Sans",system-ui,sans-serif;letter-spacing:-.03em}
p{margin:0;color:var(--mut);font-size:.93rem}
.err{color:var(--err);background:color-mix(in srgb,var(--err) 10%,transparent);border:1px solid color-mix(in srgb,var(--err) 35%,transparent);padding:9px 13px;border-radius:11px;font-size:.88rem;font-weight:500}
input,button{font:inherit;padding:13px 15px;border-radius:12px;border:1px solid var(--bd);background:transparent;color:var(--fg);width:100%}
input{background:color-mix(in srgb,var(--fg) 4%,transparent);transition:border-color .15s,box-shadow .15s}
input::placeholder{color:var(--mut)}
input:focus{outline:0;border-color:var(--ac);box-shadow:0 0 0 4px color-mix(in srgb,var(--ac) 20%,transparent)}
button{border:0;cursor:pointer;font-weight:600;color:#fff;background:linear-gradient(135deg,var(--ac),var(--ac2));box-shadow:0 10px 22px -8px var(--glow);transition:transform .1s,filter .15s}
button:hover{filter:brightness(1.08)}button:active{transform:scale(.98)}
button:focus-visible{outline:2px solid var(--ac);outline-offset:3px}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
</style></head><body><form method="post" action="/pwd">
<div class="logo"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M13.2 2 4.6 13.4c-.4.5 0 1.2.6 1.2h5.1l-1 7.2c-.1.7.8 1 1.2.5l8.6-11.4c.4-.5 0-1.2-.6-1.2h-5.1l1-7.2c.1-.7-.8-1-1.2-.5Z"/></svg></div>
<h1>AharAPI docs</h1><p>Enter the password to view this page. The API itself needs no password.</p>
__ERR__<input type="password" name="password" placeholder="Password" autofocus required autocomplete="current-password">
<button type="submit">Open</button></form></body></html>"""


def _docs_unlocked(request: Request) -> bool:
    import hmac

    return hmac.compare_digest(request.cookies.get(_DOCS_COOKIE, ""), _DOCS_COOKIE_VALUE)


def _unlock_response(request: Request):
    from fastapi.responses import RedirectResponse

    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(
        _DOCS_COOKIE, _DOCS_COOKIE_VALUE, max_age=60 * 60 * 24 * 30, httponly=True, samesite="lax",
        secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
    )
    return resp


def _password_ok(candidate: str) -> bool:
    import hmac

    return hmac.compare_digest((candidate or "").encode(), DOCS_PASSWORD.encode())


_STATIC = os.path.join(os.path.dirname(__file__), "static")


def _page(request: Request, name: str):
    if not _docs_unlocked(request):
        return HTMLResponse(_LOGIN_HTML.replace("__ERR__", ""), status_code=401)
    with open(os.path.join(_STATIC, name), encoding="utf-8") as f:
        body = f.read().replace("__BASE__", _public_base(request)).encode()
    headers = {"Vary": "Accept-Encoding", "Cache-Control": "private, no-cache"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        body = gzip.compress(body, 6)
        headers["Content-Encoding"] = "gzip"
    return HTMLResponse(body, headers=headers)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return _page(request, "docs.html")


@app.get("/playground", response_class=HTMLResponse)
async def playground(request: Request):
    return _page(request, "playground.html")


app.mount("/static", CachedStatic(directory=os.path.join(os.path.dirname(__file__), "static", "fonts").rsplit(os.sep, 1)[0]), name="static")


@app.get("/pwd")
async def docs_unlock_link(request: Request):
    """/pwd?=PASSWORD (also ?pwd=, ?password=) -> sets the unlock cookie and opens the page."""
    from urllib.parse import parse_qsl

    pairs = parse_qsl(request.url.query, keep_blank_values=True)
    candidates = [v for k, v in pairs if k in ("", "pwd", "password", "p")]
    if not pairs and request.url.query:  # e.g. "/pwd?aharmax123"
        candidates.append(request.url.query)
    if any(_password_ok(c) for c in candidates):
        return _unlock_response(request)
    err = '<p class="err">Wrong password.</p>' if candidates else ""
    return HTMLResponse(_LOGIN_HTML.replace("__ERR__", err), status_code=401)


@app.post("/pwd")
async def docs_unlock_form(request: Request):
    from urllib.parse import parse_qs

    body = (await request.body()).decode("utf-8", "ignore")
    pw = (parse_qs(body).get("password") or [""])[0]
    if _password_ok(pw):
        return _unlock_response(request)
    return HTMLResponse(_LOGIN_HTML.replace("__ERR__", '<p class="err">Wrong password.</p>'), status_code=401)


@app.get("/v1/models")
async def list_models():
    return await providers.available_models()


@app.get("/v1/status")
async def status():
    return {
        "providers": {
            "openrouter_keys": keyring.count,
            "openrouter": keyring.status(),
            "gonka_keys": gonka_keyring.count,
            "gonka": gonka_keyring.status(),
            "gonka_models": providers.GONKA_MODELS,
            "nvidia_keys": nvidia_keyring.count,
            "nvidia": nvidia_keyring.status(),
            "nvidia_models": providers.NVIDIA_MODELS,
            "freemodel_keys": freemodel_keyring.count,
            "freemodel": freemodel_keyring.status(),
            "freemodel_models": providers.FREEMODEL_MODELS,
            "cloudflare_accounts": cf_keyring.count,
            "cloudflare": cf_keyring.status(),
            "cloudflare_models": providers.CLOUDFLARE_MODELS,
            "cloudflare_image_models": list(providers.CLOUDFLARE_IMAGE_MODELS),
            "image_aspect_ratios": images.SUPPORTED_ASPECT_RATIOS,
            "image_qualities": images.SUPPORTED_QUALITIES,
            "cloudflare_whisper_models": list(providers.CLOUDFLARE_WHISPER_MODELS),
            "groq_keys": groq_keyring.count,
            "groq_rotation": groq_keyring.status(),
            "default_model": providers.DEFAULT_MODEL,
            "vision_model": f"groq:{providers.GROQ_VISION_MODEL}",
            "groq": groq_keyring.count > 0,
            "web_search": bool(os.environ.get("GOOGLE_API_KEY") and os.environ.get("GOOGLE_CSE_ID")),
        },
        "sandbox": tools.sandbox_summary(),
    }


# ---------------------------------------------------------------------------
# Admin: add / remove provider keys at runtime (in memory; set env vars in Railway to persist)
# Enabled only when ADMIN_TOKEN is set. Send header: Authorization: Bearer <ADMIN_TOKEN>
# ---------------------------------------------------------------------------

ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
_RINGS = {"gonka": gonka_keyring, "nvidia": nvidia_keyring, "groq": groq_keyring, "openrouter": keyring,
          "freemodel": freemodel_keyring, "cloudflare": cf_keyring}  # cloudflare "key" = account_id:api_token


class KeyChange(BaseModel):
    provider: str = "gonka"
    key: str | None = None      # key to add (Cloudflare: "account_id:api_token")
    remove: str | None = None   # last 4+ characters of the key to remove


@app.post("/v1/admin/keys")
async def admin_keys(change: KeyChange, request: Request):
    import hmac

    if not ADMIN_TOKEN:
        raise HTTPException(status_code=404, detail="Admin API disabled (set ADMIN_TOKEN to enable)")
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    ring = _RINGS.get(change.provider.lower())
    if ring is None:
        raise HTTPException(status_code=400, detail=f"provider must be one of {sorted(_RINGS)}")
    added = ring.add(change.key) if change.key else None
    removed = ring.remove(change.remove) if change.remove else None
    return {"provider": change.provider, "added": added, "removed": removed, "total_keys": ring.count}


# ---------------------------------------------------------------------------
# Chat completions (OpenAI-compatible, streaming + non-streaming)
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    model: str = "ahari"
    messages: list[dict] = Field(...)
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None
    top_p: float | None = None
    tools: list[dict] | None = None
    tool_choice: str | dict | None = None
    seed: int | None = None
    stop: str | list[str] | None = None
    response_format: dict | None = None
    user: str | None = None


def _base_id():
    return f"chatcmpl-{uuid.uuid4().hex}"


@app.post("/v1/chat/completions")
async def chat_completions(req: ChatRequest):
    try:
        provider, model = (
            await providers.resolve_model(req.model, providers.has_image_content(req.messages))
        ).split(":", 1)
    except providers.ModelNotAllowed as exc:
        return JSONResponse(status_code=400, content={"error": {"message": str(exc), "type": "invalid_request_error"}})

    kwargs = dict(tools=req.tools or None, temperature=req.temperature, max_tokens=req.max_tokens)
    # extra OpenAI params understood by both OpenRouter and Groq
    kwargs["extra"] = {
        "top_p": req.top_p, "tool_choice": req.tool_choice if req.tools else None,
        "seed": req.seed, "stop": req.stop, "response_format": req.response_format,
    }
    gen = providers.chat_stream(provider, model, req.messages, **kwargs)

    if req.stream:
        async def sse_gen():
            try:
                async for chunk in gen:
                    yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
            except providers.ProviderError as exc:
                yield f"data: {json.dumps({'error': {'message': str(exc), 'type': 'provider_error'}})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            sse_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    try:
        done = await providers.collect_completion(gen)
    except providers.ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {
        "id": done["id"] or _base_id(),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": done["model"] or req.model,
        "choices": [{"index": 0, "message": done["message"], "finish_reason": done["finish_reason"]}],
        "usage": done["usage"],
    }


# ---------------------------------------------------------------------------
# Agent endpoint (autonomous tool calling + terminal sandbox)
# ---------------------------------------------------------------------------

class AgentRequest(BaseModel):
    messages: list[dict] = Field(...)
    model: str | None = None
    stream: bool = True
    max_steps: int | None = None


def _public_base(request: Request):
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    if domain:
        return f"https://{domain}"
    return str(request.base_url).rstrip("/")


@app.post("/v1/agent/run")
async def agent_run_endpoint(req: AgentRequest, request: Request):
    base_url = _public_base(request)

    if req.stream:
        async def sse_gen():
            try:
                async for ev in agent.agent_run(
                    req.messages, model=req.model, base_url=base_url, max_steps=req.max_steps
                ):
                    yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
            except providers.ProviderError as exc:
                yield f"event: error\ndata: {json.dumps({'error': str(exc)})}\n\n"

        return StreamingResponse(
            sse_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    content_parts = []
    executed = []
    usage = None
    steps = 0
    truncated = False
    try:
        async for ev in agent.agent_run(req.messages, model=req.model, base_url=base_url, max_steps=req.max_steps):
            if ev["type"] == "delta":
                content_parts.append(ev["content"])
            elif ev["type"] == "tool":
                executed.append(ev)
            elif ev["type"] == "done":
                usage = ev.get("usage")
                steps = ev.get("steps", 0)
                truncated = ev.get("truncated", False)
    except providers.ModelNotAllowed as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except providers.ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {
        "object": "agent.run",
        "content": "".join(content_parts),
        "steps": steps,
        "usage": usage,
        "executed_tools": executed,
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# Image generation (Cloudflare Workers AI: FLUX / Leonardo, OpenAI-compatible /v1/images/generations)
# ---------------------------------------------------------------------------

class ImageRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    model: str = "flux-1-schnell"        # flux-1-schnell | flux-2-klein-4b | flux-2-klein-9b | flux-2-dev | phoenix-1.0 | lucid-origin | sdxl | sdxl-lightning | dreamshaper-8-lcm
    n: int = 1
    size: str | None = None              # "1024x1024" (default), "1280x720", or a ratio/preset like "16:9" / "widescreen"
    aspect_ratio: str | None = None      # "1:1" | "16:9" | "9:16" | "4:3" | "3:4" | "3:2" | "2:3" | "21:9" ...
    quality: str | None = None           # draft | standard | high | ultra (also low / medium / high / hd / auto)
    guidance: float | None = None        # prompt adherence, Leonardo + Stable Diffusion models
    negative_prompt: str | None = None   # Leonardo + Stable Diffusion models
    seed: int | None = None
    steps: int | None = None             # overrides quality: schnell 1-8, Stable Diffusion 1-20, phoenix 1-50, lucid-origin 1-40
    response_format: str = "url"         # "url" (default) or "b64_json"
    user: str | None = None


@app.post("/v1/images/generations")
async def image_generations(req: ImageRequest, request: Request):
    if not images.resolve_image_model(req.model):
        return JSONResponse(status_code=400, content={"error": {
            "message": f"Unknown image model '{req.model}'. Use one of: {', '.join(providers.CLOUDFLARE_IMAGE_MODELS)}.",
            "type": "invalid_request_error"}})
    try:
        return await images.generate_images(
            req.prompt, n=req.n, size=req.size, model=req.model, aspect_ratio=req.aspect_ratio,
            quality=req.quality, guidance=req.guidance,
            negative_prompt=req.negative_prompt or "", seed=req.seed, steps=req.steps,
            response_format=req.response_format, base_url=_public_base(request),
        )
    except providers.ProviderError as exc:
        status = 400 if str(exc).startswith("Invalid ") else 502
        raise HTTPException(status_code=status, detail=str(exc))


# ---------------------------------------------------------------------------
# Audio transcription: Cloudflare Whisper (cf/whisper, cf/whisper-large-v3-turbo) or Groq Whisper
# ---------------------------------------------------------------------------

@app.post("/v1/audio/transcriptions")
async def transcribe_audio(
    request: Request,
    file: UploadFile = File(...),
    model: str = Form("whisper-large-v3-turbo"),
    language: str | None = Form(None),
    temperature: float = Form(0.0),
    response_format: str = Form("json"),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio file")

    cf_model = cloudflare.resolve_whisper(model)
    if cf_model:  # "cf/whisper", "cf/whisper-large-v3-turbo" or "@cf/openai/whisper..."
        try:
            out = await cloudflare.transcribe(data, cf_model, language=language)
        except providers.ProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        if response_format == "text":
            return PlainTextResponse(out["text"])
        if response_format == "vtt":
            return PlainTextResponse(out["vtt"], media_type="text/vtt")
        if response_format == "verbose_json":
            return {"task": "transcribe", "model": cf_model, **out}
        return {"text": out["text"]}

    try:
        result = await providers.groq_transcribe(
            data, file.filename or "audio.m4a", model=model,
            response_format=response_format, language=language, temperature=temperature,
        )
    except providers.ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if response_format == "verbose_json":
        return JSONResponse(content=json.loads(result.model_dump_json()))
    return {"text": result.text}


# ---------------------------------------------------------------------------
# Embeddings (Cloudflare bge models, OpenAI-compatible /v1/embeddings)
# ---------------------------------------------------------------------------

class EmbeddingRequest(BaseModel):
    model: str = "@cf/baai/bge-m3"
    input: str | list[str]
    user: str | None = None


@app.post("/v1/embeddings")
async def embeddings(req: EmbeddingRequest):
    nvidia = req.model in providers.NVIDIA_EMBEDDING_MODELS
    model_id = req.model if nvidia else cloudflare.resolve_embedding_model(req.model)
    if not model_id:
        return JSONResponse(status_code=400, content={"error": {
            "message": f"Unknown embedding model '{req.model}'. Use one of: {', '.join(providers.CLOUDFLARE_EMBEDDING_MODELS + providers.NVIDIA_EMBEDDING_MODELS)}.",
            "type": "invalid_request_error"}})
    texts = [req.input] if isinstance(req.input, str) else list(req.input)
    if not texts:
        raise HTTPException(status_code=400, detail="input must not be empty")
    try:
        vectors = await (providers.nvidia_embed if nvidia else cloudflare.embed)(model_id, texts)
    except providers.ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {
        "object": "list",
        "model": model_id,
        "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)],
        "usage": {"prompt_tokens": 0, "total_tokens": 0},
    }


# ---------------------------------------------------------------------------
# Sandbox file serving (public download links)
# ---------------------------------------------------------------------------

@app.get("/files/{path:path}")
async def serve_sandbox_file(path: str, download: int = 0):
    resp = tools.get_file_response(path, download=bool(download))
    if resp is None:
        raise HTTPException(status_code=404, detail="File not found in sandbox")
    return resp

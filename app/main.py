import json
import os
import time
import uuid

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import agent, images, providers, tools
from .providers import gonka_keyring, groq_keyring, keyring, nvidia_keyring

app = FastAPI(
    title="AharAPI — Free Universal AI API",
    description="OpenAI-compatible free AI API text chat on OpenRouter free models + Gonka + NVIDIA NIM models, all with rotated keys, image understanding + audio transcription on Groq, tool calling and a terminal sandbox.",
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
    if request.url.path not in ("/health", "/"):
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
        "groq_keys": groq_keyring.count,
        "has_groq": groq_keyring.count > 0,
        "has_google": bool(os.environ.get("GOOGLE_API_KEY") and os.environ.get("GOOGLE_CSE_ID")),
        "railway_meta": meta,
        "env_var_names": sorted(
            name for name in os.environ if not name.upper().startswith(("PATH", "PYTHON", "HOME", "HOST", "TERM", "SHLVL", "PWD", "LANG", "LC_"))
        ),
    }


_DOCS_PATH = os.path.join(os.path.dirname(__file__), "static", "docs.html")


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    with open(_DOCS_PATH, encoding="utf-8") as f:
        html = f.read()
    return HTMLResponse(html.replace("__BASE__", _public_base(request)))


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
_RINGS = {"gonka": gonka_keyring, "nvidia": nvidia_keyring, "groq": groq_keyring, "openrouter": keyring}


class KeyChange(BaseModel):
    provider: str = "gonka"
    key: str | None = None      # key to add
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
# Image generation (NVIDIA Cosmos3 Nano, OpenAI-compatible /v1/images/generations)
# ---------------------------------------------------------------------------

class ImageRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    model: str = "cosmos3-nano"
    n: int = 1
    size: str | None = None              # e.g. "1024x1024" -> 720 tier; <=512 -> 480 tier
    resolution: str | None = None        # Cosmos native: "480" | "720" (overrides size)
    negative_prompt: str | None = None
    seed: int | None = None
    steps: int | None = None             # num_inference_steps
    response_format: str = "url"         # "url" (default) or "b64_json"
    user: str | None = None


@app.post("/v1/images/generations")
async def image_generations(req: ImageRequest, request: Request):
    if req.model.strip().lower() not in images.IMAGE_MODEL_ALIASES:
        return JSONResponse(status_code=400, content={"error": {
            "message": f"Unknown image model '{req.model}'. Use 'cosmos3-nano'.", "type": "invalid_request_error"}})
    try:
        return await images.generate_images(
            req.prompt, n=req.n, size=req.size, resolution=req.resolution,
            negative_prompt=req.negative_prompt or "", seed=req.seed, steps=req.steps,
            response_format=req.response_format, base_url=_public_base(request),
        )
    except providers.ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


# ---------------------------------------------------------------------------
# Audio transcription (Groq Whisper)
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
# Sandbox file serving (public download links)
# ---------------------------------------------------------------------------

@app.get("/files/{path:path}")
async def serve_sandbox_file(path: str, download: int = 0):
    resp = tools.get_file_response(path, download=bool(download))
    if resp is None:
        raise HTTPException(status_code=404, detail="File not found in sandbox")
    return resp

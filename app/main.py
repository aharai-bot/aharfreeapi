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

from . import agent, providers, tools
from .providers import keyring

app = FastAPI(
    title="AharAPI — Free Universal AI API",
    description="OpenAI-compatible free AI API with rotated Ollama keys, Groq fast models, tool calling, vision, audio transcription and a terminal sandbox.",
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
        "has_ollama_keys": bool(os.environ.get("OLLAMA_API_KEYS")),
        "has_groq": bool(os.environ.get("GROQ_API_KEY")),
        "has_google": bool(os.environ.get("GOOGLE_API_KEY") and os.environ.get("GOOGLE_CSE_ID")),
        "railway_meta": meta,
        "env_var_names": sorted(
            name for name in os.environ if not name.upper().startswith(("PATH", "PYTHON", "HOME", "HOST", "TERM", "SHLVL", "PWD", "LANG", "LC_"))
        ),
    }


@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(
        """<!doctype html><html><head><meta charset="utf-8"><title>AharAPI</title>
<style>body{font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 16px;color:#e8e8e8;background:#0d1117}
h1{color:#58a6ff}code{background:#21262d;padding:2px 6px;border-radius:4px}a{color:#58a6ff}pre{background:#161b22;padding:12px;border-radius:8px;overflow-x:auto}
footer{margin-top:32px;padding-top:16px;border-top:1px solid #30363d;color:#8b949e;font-size:0.9em}</style></head>
<body><h1>⚡ AharAPI — Free Universal AI API</h1>
<p>OpenAI-compatible. No API key needed. Free for everyone.</p>
<h2>Endpoints</h2>
<ul>
<li><code>POST /v1/chat/completions</code> — chat, streaming, tool calling, vision</li>
<li><code>POST /v1/agent/run</code> — autonomous agent with terminal + file tools</li>
<li><code>POST /v1/audio/transcriptions</code> — speech to text</li>
<li><code>GET /v1/models</code> — available models</li>
<li><code>GET /files/&lt;path&gt;</code> — download files the agent created</li>
<li><code>GET /health</code> — health check</li>
</ul>
<h2>Try it</h2>
<pre>curl {BASE}/v1/chat/completions \\
  -H "Content-Type: application/json" \\
  -d '{"model":"ahari-fast","messages":[{"role":"user","content":"Hello!"}]}'</pre>
<p>Full docs: <a href="https://github.com/ahari/aharapi">GitHub README</a></p>
<footer>Powered by © 2026 <a href="https://izzidevelopers.qzz.io/">Izzi Developers</a></footer>
</body></html>""".replace("{BASE}", os.environ.get("RAILWAY_PUBLIC_DOMAIN", "https://your-app.up.railway.app") if os.environ.get("RAILWAY_PUBLIC_DOMAIN") else ""),
    )


@app.get("/v1/models")
async def list_models():
    return providers.available_models()


@app.get("/v1/status")
async def status():
    return {
        "providers": {
            "ollama_keys": keyring.count,
            "ollama": keyring.status(),
            "groq": bool(os.environ.get("GROQ_API_KEY")),
            "web_search": bool(os.environ.get("GOOGLE_API_KEY") and os.environ.get("GOOGLE_CSE_ID")),
        },
        "sandbox": tools.sandbox_summary(),
    }


# ---------------------------------------------------------------------------
# Chat completions (OpenAI-compatible, streaming + non-streaming)
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    role: str
    content: str | list | None = None
    tool_calls: list | None = None
    tool_call_id: str | None = None
    name: str | None = None
    thinking: str | None = None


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
    user: str | None = None


def _base_id():
    return f"chatcmpl-{uuid.uuid4().hex}"


@app.post("/v1/chat/completions")
async def chat_completions(req: ChatRequest):
    has_img = providers.has_image_content(req.messages)
    provider, model = providers.resolve_model(req.model, has_img).split(":", 1)
    msg_id = _base_id()
    created = int(time.time())
    tools_param = req.tools or None

    if req.stream:
        async def sse_gen():
            sent_usage = False
            try:
                if provider == "groq":
                    gen = providers.groq_chat(model, req.messages, tools=tools_param, temperature=req.temperature, max_tokens=req.max_tokens)
                    async for chunk in gen:
                        data = chunk.model_dump()
                        yield f"data: {json.dumps(data)}\n\n"
                        if getattr(chunk, "usage", None) and not sent_usage:
                            sent_usage = True
                    yield "data: [DONE]\n\n"
                else:
                    tool_index_ref = [0]
                    gen = providers.ollama_chat(model, req.messages, tools=tools_param, temperature=req.temperature, max_tokens=req.max_tokens)
                    async for obj in gen:
                        chunk = providers._ollama_chunk_to_openai(obj, req.model, msg_id, created, tool_index_ref)
                        yield f"data: {json.dumps(chunk)}\n\n"
                    yield "data: [DONE]\n\n"
            except providers.ProviderError as exc:
                yield f"data: {json.dumps({'error': {'message': str(exc), 'type': 'provider_error'}})}\n\n"
                yield "data: [DONE]\n\n"

        return StreamingResponse(
            sse_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # non-streaming
    try:
        if provider == "groq":
            chunks = []
            async for chunk in providers.groq_chat(model, req.messages, tools=tools_param, temperature=req.temperature, max_tokens=req.max_tokens):
                chunks.append(chunk)
            content = "".join(c.choices[0].delta.content or "" for c in chunks if c.choices)
            tool_calls = []
            seen = {}
            for c in chunks:
                for tc in (c.choices[0].delta.tool_calls if c.choices and c.choices[0].delta else None) or []:
                    entry = seen.setdefault(tc.index, {"id": tc.id or "", "name": "", "arguments": ""})
                    if tc.id:
                        entry["id"] = tc.id
                    if tc.function:
                        entry["name"] += tc.function.name or ""
                        entry["arguments"] += tc.function.arguments or ""
            for idx in sorted(seen):
                e = seen[idx]
                tool_calls.append({"id": e["id"], "type": "function", "function": {"name": e["name"], "arguments": e["arguments"]}})
            usage = chunks[-1].usage.model_dump() if chunks and getattr(chunks[-1], "usage", None) else None
            finish_reason = "tool_calls" if tool_calls else "stop"
            message = {"role": "assistant", "content": content or None}
            if tool_calls:
                message["tool_calls"] = tool_calls
            return {
                "id": msg_id,
                "object": "chat.completion",
                "created": created,
                "model": req.model,
                "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
                "usage": usage,
            }
        else:
            content_parts = []
            thinking_parts = []
            tool_calls = []
            usage = None
            async for obj in providers.ollama_chat(model, req.messages, tools=tools_param, temperature=req.temperature, max_tokens=req.max_tokens):
                msg = obj.get("message", {})
                if msg.get("content"):
                    content_parts.append(msg["content"])
                if msg.get("thinking"):
                    thinking_parts.append(msg["thinking"])
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    tool_calls.append(
                        {
                            "id": f"call_{uuid.uuid4().hex[:16]}",
                            "type": "function",
                            "function": {"name": fn.get("name"), "arguments": json.dumps(fn.get("arguments") or {})},
                        }
                    )
                if obj.get("done"):
                    usage = {
                        "prompt_tokens": obj.get("prompt_eval_count", 0),
                        "completion_tokens": obj.get("eval_count", 0),
                        "total_tokens": (obj.get("prompt_eval_count", 0) or 0) + (obj.get("eval_count", 0) or 0),
                    }
            content = "".join(content_parts)
            message = {"role": "assistant", "content": content or None}
            if thinking_parts:
                message["reasoning_content"] = "".join(thinking_parts)
            if tool_calls:
                message["tool_calls"] = tool_calls
            return {
                "id": msg_id,
                "object": "chat.completion",
                "created": created,
                "model": req.model,
                "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if tool_calls else "stop"}],
                "usage": usage,
            }
    except providers.ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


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
    async for ev in agent.agent_run(req.messages, model=req.model, base_url=base_url, max_steps=req.max_steps):
        if ev["type"] == "delta":
            content_parts.append(ev["content"])
        elif ev["type"] == "tool":
            executed.append(ev)
        elif ev["type"] == "done":
            usage = ev.get("usage")
            steps = ev.get("steps", 0)
            truncated = ev.get("truncated", False)
    return {
        "object": "agent.run",
        "content": "".join(content_parts),
        "steps": steps,
        "usage": usage,
        "executed_tools": executed,
        "truncated": truncated,
    }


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

<div align="center">

# ⚡ AharAPI — Free Universal AI API

**OpenAI-compatible · No API key required · Free forever · Runs on Railway**

Chat · Streaming · Tool calling · Vision · Audio transcription · Terminal sandbox agent

**Text on OpenRouter free models (rotated API keys) · Image understanding & audio on Groq**

---

## 🌐 Live endpoint (no API key required)

**Base URL:** `https://api.aharbot.qzz.io/v1`

Try it right now:

```bash
curl https://api.aharbot.qzz.io/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"ahari-fast","messages":[{"role":"user","content":"Hello!"}]}'
```

| Check | Endpoint |
|---|---|
| Health | `GET https://api.aharbot.qzz.io/health` |
| Models | `GET https://api.aharbot.qzz.io/v1/models` |
| Status | `GET https://api.aharbot.qzz.io/v1/status` |
| Chat | `POST https://api.aharbot.qzz.io/v1/chat/completions` |
| Agent | `POST https://api.aharbot.qzz.io/v1/agent/run` |
| Audio | `POST https://api.aharbot.qzz.io/v1/audio/transcriptions` |

> All examples below use the live endpoint — you can copy-paste them as-is.

---

</div>

## ✨ Features

- **Free OpenRouter models** — text chat and tool calling run on OpenRouter's free models. Default is `openrouter/free` (OpenRouter picks an available free model per request); pin any specific free model with `DEFAULT_MODEL`.
- **OpenAI-compatible API** — works with every language and library that speaks OpenAI's protocol: Python `openai`, curl, Node.js, Java, Go, Rust, PHP, JS fetch... no special SDK needed.
- **100% free & keyless** for end users — all real API keys live only inside your Railway environment variables.
- **Rotating OpenRouter keys** — `OPENROUTER_API_KEYS` are used round-robin (key1 → key2 → … → keyN → key1). If a key is rejected, out of credit or rate-limited (401/402/403/429), or OpenRouter errors, the service fails over to the next healthy key, and dead keys get a short cooldown.
- **Blazing fast streaming (SSE)** — realtime token-by-token output over `text/event-stream`, ready for chatbots and agent UIs. Reasoning/thinking tokens are streamed as `reasoning_content`.
- **Tool calling** — OpenAI-style `tools` pass straight through to OpenRouter, so you can plug your own functions (pick a free model that supports tools).
- **Autonomous agent with a terminal sandbox** — the AI can run real shell commands, create/edit/list files, run servers and scripts, and give the user **public download links** to generated files (`/files/...`).
- **Vision (Groq)** — send images (base64 data URI or public URL) in chat messages; every request containing an image is served by a Groq vision model (`GROQ_VISION_MODEL`), never OpenRouter.
- **Audio transcription** — Groq Whisper (`whisper-large-v3-turbo`) speech-to-text.
- **Web search tool** — the agent can search the web via Google Custom Search.
- **CORS open** — works directly from browser JavaScript.
- **Rate limited** (per-IP, in-memory) so the free tier stays fair.

---

## 🚀 Quick Deploy on Railway

1. Fork/push this repo to GitHub.
2. Go to [railway.app](https://railway.app) → **New Project** → **Deploy from GitHub repo**.
3. Railway auto-detects the `Dockerfile` + `railway.toml` and builds it.
4. Open **Settings → Variables** and add your keys (see below) — never put them in the repo.
5. Click deploy, wait for the build, then use your generated domain (the live demo instance runs at `https://api.aharbot.qzz.io`).

### Environment variables (set in Railway)

| Variable | Required | Description |
|---|---|---|
| `OPENROUTER_API_KEYS` | ✅ | Comma-separated OpenRouter keys (`sk-or-v1-...`, from [openrouter.ai/settings/keys](https://openrouter.ai/settings/keys)). Rotated automatically: key1, key2, ... keyN, then loops back to key1. Failover skips dead keys. A single `OPENROUTER_API_KEY` also works. |
| `GONKA_API_KEYS` | ✅ for Gonka models | Comma-separated Gonka keys (`key1,key2,key3`). Rotated round-robin with failover, same as OpenRouter. Also accepts `GONKA_API_KEY` or numbered `GONKA_API_KEY_1`, `GONKA_API_KEY_2`, ... so you can add keys one at a time. |
| `GONKA_BASE_URL` | ❌ | Default `https://proxy.gonkabroker.com/v1` |
| `GONKA_MODELS` | ❌ | Comma-separated Gonka model ids. Default `MiniMaxAI/MiniMax-M2.7,deepseek-ai/DeepSeek-V4-Flash-0731,zai-org/GLM-5.3-Flash` |
| `ADMIN_TOKEN` | ❌ | Enables `POST /v1/admin/keys` to add/remove keys at runtime (see below). Disabled if unset. |
| `NVIDIA_API_KEYS` | ✅ for NVIDIA models | Comma-separated NVIDIA NIM keys (`nvapi-...`, from [build.nvidia.com](https://build.nvidia.com)). Rotated + failover. Also `NVIDIA_API_KEY` or `NVIDIA_API_KEY_1`, `NVIDIA_API_KEY_2`, ... |
| `NVIDIA_BASE_URL` | ❌ | Default `https://integrate.api.nvidia.com/v1` |
| `NVIDIA_MODELS` | ❌ | Comma-separated NVIDIA model ids (default: the six listed in the Models table) |
| `NVIDIA_REASONING_EFFORT` | ❌ | Optional `low` / `medium` / `high`. Sent to NVIDIA models; automatically retried without it if a model rejects it. |
| `NVIDIA_IMAGE_URL` | ❌ | Default `https://ai.api.nvidia.com/v1/cosmos/nvidia/cosmos3-nano` |
| `IMAGE_RESOLUTION` | ❌ | Default `720`. Use `480` for faster generation |
| `IMAGE_TIMEOUT` | ❌ | Default `300` seconds (includes polling when NVIDIA queues the request) |
| `GROQ_API_KEYS` | ✅ | **Multiple Groq keys**, comma-separated (`gsk_a,gsk_b,gsk_c`), rotated + failover for vision, chat and audio. Also `GROQ_API_KEY` or `GROQ_API_KEY_1`, `GROQ_API_KEY_2`, ... |
| `GROQ_API_KEY` | ✅ (if not using `GROQ_API_KEYS`) | Required for **image understanding** and **audio transcription**. |
| `GOOGLE_API_KEY` | ❌ | Needed only for the agent's `web_search` tool. |
| `GOOGLE_CSE_ID` | ❌ | Needed only for the agent's `web_search` tool. |
| `DEFAULT_MODEL` | ❌ | Default `openrouter/free`. Set to a specific free model id (e.g. `meta-llama/llama-3.3-70b-instruct:free`) to pin it. |
| `GROQ_VISION_MODEL` | ❌ | Groq model used for every image request. Default `qwen/qwen3.8-27b`. |
| `GROQ_VISION_FALLBACKS` | ❌ | Comma-separated backup Groq vision models tried if the main one is unavailable or rate limited. Default `qwen/qwen3.6-27b,meta-llama/llama-4-scout-17b-16e-instruct`. |
| `GROQ_REASONING_FORMAT` | ❌ | Optional (`hidden`, `parsed` or `raw`) — sent to Groq as `reasoning_format` to control Qwen thinking output. |
| `GROQ_WHISPER_MODEL` | ❌ | Default `whisper-large-v3-turbo` |
| `AGENT_MODEL` | ❌ | Default `ahari`. Any alias or free model id; must support tool calling. |
| `FALLBACK_MODELS` | ❌ | Comma-separated backup model ids OpenRouter tries if the main model fails. |
| `ALLOW_PAID_MODELS` | ❌ | Default off. **Keep it off** on a public keyless API, otherwise anyone can spend your credits on paid models. |
| `KEY_COOLDOWN_SECONDS` | ❌ | Default `30` — how long a failing key is skipped. |
| `MAX_AGENT_STEPS` | ❌ | Default `12` |
| `RATE_LIMIT_PER_MIN` | ❌ | Per-IP limit, default `120`; `0` disables |
| `SANDBOX_DIR` | ❌ | Default `/app/sandbox` |

---

## 🖥️ Run locally

```bash
pip install -r requirements.txt

# export the same env vars as above (or copy .env.example to .env)
uvicorn app.main:app --port 8000
```

---

## 📚 API Reference

| Endpoint | Description |
|---|---|
| `GET /` | Landing page with quick examples |
| `GET /health` | Health check (used by Railway) |
| `GET /v1/models` | List available models |
| `GET /v1/status` | Provider + key rotation + sandbox status |
| `POST /v1/chat/completions` | OpenAI-compatible chat (streaming + tools + vision) |
| `POST /v1/agent/run` | Autonomous agent (terminal + files + web search) |
| `POST /v1/images/generations` | Image generation (NVIDIA Cosmos3 Nano, OpenAI-compatible) |
| `POST /v1/audio/transcriptions` | Whisper speech-to-text |
| `GET /files/{path}` | Public download of agent-created files |

### Models

| Model name | Backend |
|---|---|
| `ahari` (default) | `DEFAULT_MODEL` (default `openrouter/free`) — chat, tool calling; any request with an image is routed to Groq vision |
| `ahari-vision` | Groq vision model (`GROQ_VISION_MODEL`) |
| `MiniMaxAI/MiniMax-M2.7` · `deepseek-ai/DeepSeek-V4-Flash-0731` · `zai-org/GLM-5.3-Flash` | Gonka models (rotated `GONKA_API_KEYS`). Also work as `gonka/<id>` or short aliases `minimax`, `deepseek`, `glm` |
| `nvidia/nemotron-3.5-bolt-e4b` · `nvidia/nemotron-3.5-lightning-30b-a3b` · `minimaxai/minimax-m3.1-flash` · `nvidia/nemotron-3.5-super-vl-120b-a12b` · `z-ai/glm-5.3-flash` · `nvidia/nemotron-3-ultra-550b-a55b` | NVIDIA NIM models (rotated `NVIDIA_API_KEYS`). Use the exact id, or `nim/<short name>` (e.g. `nim/glm-5.3-flash`, `nim/minimax`) |
| `<provider>/<model>:free` | Any free OpenRouter model directly, e.g. `meta-llama/llama-3.3-70b-instruct:free` — list them with `GET /v1/models` |
| `groq/<model>` | Any Groq model directly, e.g. `groq/qwen/qwen3.8-27b` |
| unknown bare name (e.g. `gpt-4o`) | Routes to the default free model. Paid OpenRouter models are rejected with HTTP 400 |

---

## 💬 Usage Examples (every language)

### curl — streaming chat

```bash
curl https://api.aharbot.qzz.io/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "ahari",
    "stream": true,
    "messages": [{"role": "user", "content": "Tell me a fun fact about space"}]
  }'
```

> Reasoning/thinking tokens arrive in the stream as `delta.reasoning_content` before the final answer (for models that emit them).

### curl — tool calling

```bash
curl https://api.aharbot.qzz.io/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "ahari",
    "messages": [{"role": "user", "content": "What is the weather in Paris? Use the weather tool."}],
    "tools": [{
      "type": "function",
      "function": {
        "name": "get_weather",
        "description": "Get weather for a city",
        "parameters": {
          "type": "object",
          "properties": {"city": {"type": "string"}},
          "required": ["city"]
        }
      }
    }]
  }'
```

### Python (official `openai` library)

```python
from openai import OpenAI

client = OpenAI(base_url="https://api.aharbot.qzz.io/v1", api_key="unused")

stream = client.chat.completions.create(
    model="ahari",
    messages=[{"role": "user", "content": "Write a haiku about APIs"}],
    stream=True,
)
for chunk in stream:
    print(chunk.choices[0].delta.content or "", end="")
```

### Node.js (official `openai` library)

```js
import OpenAI from "openai";

const client = new OpenAI({
  baseURL: "https://api.aharbot.qzz.io/v1",
  apiKey: "unused",
});

const stream = await client.chat.completions.create({
  model: "ahari",
  messages: [{ role: "user", content: "Hello!" }],
  stream: true,
});
for await (const chunk of stream) {
  process.stdout.write(chunk.choices[0]?.delta?.content ?? "");
}
```

### Java

```java
// Add dependency: com.openai:openai-java (or use OkHttp directly)
OpenAIClient client = OpenAIClient.builder()
    .baseUrl("https://api.aharbot.qzz.io/v1")
    .apiKey("unused")
    .build();

var req = ChatCompletionCreateParams.builder()
    .model(ChatCompletionCreateParams.Model.of("ahari"))
    .addMessage(ChatCompletionMessage.builder()
        .role(ChatCompletionMessage.Role.USER)
        .content("Say hi!")
        .build())
    .build();
var resp = client.chat().completions().create(req);
System.out.println(resp.choices().get(0).message().content().orElse(""));
```

### Go

```go
import (
    "bytes"
    "encoding/json"
    "fmt"
    "net/http"
)

payload, _ := json.Marshal(map[string]any{
    "model": "ahari",
    "messages": []map[string]string{{"role": "user", "content": "Say hi!"}},
})
req, _ := http.NewRequest("POST", "https://api.aharbot.qzz.io/v1/chat/completions", bytes.NewReader(payload))
req.Header.Set("Content-Type", "application/json")
resp, err := http.DefaultClient.Do(req)
// ... read resp.Body into {"choices":[{"message":{"content": ...}}]}
```

### Browser JS (fetch)

```js
const res = await fetch("https://api.aharbot.qzz.io/v1/chat/completions", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    model: "ahari",
    stream: true,
    messages: [{ role: "user", content: "Hello!" }],
  }),
});
const reader = res.body.getReader();
// decode SSE lines and append chunk.choices[0].delta.content
```

---

## 🖼️ Vision (image input)

Send a base64 data URI or a public image URL (the request is served by a Groq vision model):

```python
import base64
from openai import OpenAI

client = OpenAI(base_url="https://api.aharbot.qzz.io/v1", api_key="unused")
b64 = base64.b64encode(open("cat.png", "rb").read()).decode()

resp = client.chat.completions.create(
    model="ahari",
    messages=[{
        "role": "user",
        "content": [
            {"type": "text", "text": "What is in this image?"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ],
    }],
)
print(resp.choices[0].message.content)
```

> Any request containing an image is automatically served by Groq (`GROQ_VISION_MODEL`), whatever `model` you send. To pick a specific Groq model, use `groq/<model>`.

---

## 🎨 Image generation

Powered by NVIDIA **Cosmos3 Nano** (`text2image`), using your rotated `NVIDIA_API_KEYS`. Images are JPEGs saved in the sandbox and returned as public links (NVIDIA adds an invisible SynthID watermark).

```bash
curl https://api.aharbot.qzz.io/v1/images/generations \
  -H "Content-Type: application/json" \
  -d '{"prompt":"a flying cat","size":"1024x1024","n":1}'
# => {"data":[{"url":"https://api.aharbot.qzz.io/files/images/<id>.jpg"}], ...}
```

| Field | Description |
|---|---|
| `prompt` | Required |
| `negative_prompt` | What to avoid |
| `n` | 1–4 images (default 1) |
| `size` | OpenAI-style, e.g. `1024x1024` → 720 tier; `512x512` or smaller → 480 tier |
| `resolution` | Cosmos-native `"480"` or `"720"` (overrides `size`) |
| `seed`, `steps` | Optional (`steps` = `num_inference_steps`) |
| `response_format` | `url` (default) or `b64_json` (also includes `url`) |

```python
from openai import OpenAI
client = OpenAI(base_url="https://api.aharbot.qzz.io/v1", api_key="unused")
img = client.images.generate(model="cosmos3-nano", prompt="a flying cat", size="1024x1024")
print(img.data[0].url)
```

The agent (`/v1/agent/run`) also has a `generate_image` tool, so it can create an image and hand you the link.

---

## 🎙️ Audio transcription

```bash
curl https://api.aharbot.qzz.io/v1/audio/transcriptions \
  -F "file=@meeting.m4a" \
  -F "model=whisper-large-v3-turbo"
# => {"text": "..."}
```

```python
from openai import OpenAI

client = OpenAI(base_url="https://api.aharbot.qzz.io/v1", api_key="unused")
with open("meeting.m4a", "rb") as f:
    result = client.audio.transcriptions.create(model="whisper-large-v3-turbo", file=f)
print(result.text)
```

---

## 🤖 Agent Mode — terminal sandbox + download links

`POST /v1/agent/run` gives the AI superpowers: it can run real shell commands, install packages, create and edit files, run servers, search the web, and hand the user **public download links** to anything it created.

### curl

```bash
curl https://api.aharbot.qzz.io/v1/agent/run \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [{"role": "user", "content": "Build a tiny HTML page, put a countdown timer in it, then give me the link to download it"}]
  }'
```

The response is a stream of events:

```
event: tool        → {"type":"tool","name":"write_file","arguments":{...}}
event: tool_result → {"type":"tool_result","name":"write_file","result":{...}}
event: delta       → {"type":"delta","content":"..."}       (final answer tokens)
event: done        → {"type":"done","content":"...", "usage":{...}, "steps":2}
```

Set `"stream": false` to get a single JSON response instead.

### Agent tools

| Tool | What it does |
|---|---|
| `terminal` | Run any shell command in the sandbox (with timeout, output returned to the model) |
| `write_file` / `read_file` / `list_files` | Work with files inside `/app/sandbox` |
| `serve_file` | Creates a public link like `https://api.aharbot.qzz.io/files/hello.py` |
| `web_search` | Google Custom Search (needs `GOOGLE_API_KEY` + `GOOGLE_CSE_ID`) |

Example request in Python:

```python
import json, requests

r = requests.post("https://api.aharbot.qzz.io/v1/agent/run", json={
    "messages": [{"role": "user", "content":
        "Create a python script that prints the first 10 Fibonacci numbers, run it, and give me the download link"}],
}, stream=True)

for line in r.iter_lines():
    if line:
        print(line.decode())
```

---

## 🔑 How key rotation works

- `OPENROUTER_API_KEYS` is split on commas: `key1,key2,key3,...,key10`.
- Every request takes the **next key in the ring**; after `key10` it loops back to `key1`.
- On `401 / 402 / 403 / 429` (or 5xx / network failure) the request is **immediately retried with the next key**.
- After 2 consecutive failures a key enters a **cooldown** (30s default, `KEY_COOLDOWN_SECONDS`), so exhausted keys are skipped instead of slowing everyone down.
- Watch it live: `GET /v1/status` shows per-key usage and cooldowns.

---

## ➕ Adding more API keys

**Permanent (recommended):** in Railway → Variables, append keys to the comma-separated list and redeploy:

```
GONKA_API_KEYS=key1,key2,key3,key4
OPENROUTER_API_KEYS=sk-or-v1-a,sk-or-v1-b
```

The same works for NVIDIA and Groq (`NVIDIA_API_KEYS=nvapi-a,nvapi-b`, `GROQ_API_KEYS=gsk_a,gsk_b`).

**At runtime (no redeploy, lost on restart):** set `ADMIN_TOKEN` in Railway, then:

```bash
# add a key
curl https://api.aharbot.qzz.io/v1/admin/keys \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"provider":"gonka","key":"NEW_KEY"}'

# remove a key (last 4+ characters)
curl https://api.aharbot.qzz.io/v1/admin/keys \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"provider":"gonka","remove":"a1b2"}'
```

`provider` is `gonka`, `nvidia`, `groq` or `openrouter`. Check rotation with `GET /v1/status`.

---

## 🛡️ Notes & security

- **Free-tier limits:** OpenRouter limits free models per account (requests/minute and requests/day). A public keyless service shares those limits between all users, so add several keys to `OPENROUTER_API_KEYS` and keep `RATE_LIMIT_PER_MIN` sensible.
- **Only free models are served** unless you set `ALLOW_PAID_MODELS=1`.

- The API is **intentionally open** (no user keys) — protect it with Railway network policies, Cloudflare, or a proxy if you deploy publicly at scale.
- The terminal sandbox runs inside the Railway container and is path-restricted (`SANDBOX_DIR`); commands are killed after their timeout. Treat it as a **demo/code-execution playground** — do not mount it to production data.
- Secrets stay in Railway Variables only; `.env` is git-ignored.
- Default rate limit: 120 requests/min/IP (`RATE_LIMIT_PER_MIN`).

## 🗂️ Project structure

```
├── app/
│   ├── main.py        # FastAPI app — all endpoints
│   ├── providers.py   # OpenRouter (rotated keys, text) + Groq (vision, Whisper), model routing
│   ├── keys.py        # KeyRing: round-robin rotation + failover + cooldown
│   ├── tools.py       # terminal / file / web-search tools + sandbox
│   ├── images.py      # NVIDIA Cosmos3 Nano image generation
│   ├── static/docs.html  # the docs home page served at /
│   └── agent.py       # autonomous tool-calling agent loop
├── Dockerfile         # Railway build
├── railway.toml       # Railway config (healthcheck, port)
├── requirements.txt
└── .env.example       # all configurable variables
```

## 📄 License

MIT — free to use, fork, and deploy. Share it with everyone who needs a free AI API.

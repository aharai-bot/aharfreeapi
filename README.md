<div align="center">

# ⚡ AharAPI — Free Universal AI API

**OpenAI-compatible · No API key required · Free forever · Runs on Railway**

Chat · Streaming · Tool calling · Vision · Audio transcription · Terminal sandbox agent

**One model everywhere: Minimax `minimax-m3:cloud` (rotated Ollama keys)**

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

- **One Minimax model for everything** — chat, vision and tool calling all run on `minimax-m3:cloud` via Ollama cloud. No provider juggling.
- **OpenAI-compatible API** — works with every language and library that speaks OpenAI's protocol: Python `openai`, curl, Node.js, Java, Go, Rust, PHP, JS fetch... no special SDK needed.
- **100% free & keyless** for end users — all real API keys live only inside your Railway environment variables.
- **Rotating Ollama cloud keys** — `OLLAMA_API_KEYS` are used round-robin (key1 → key2 → … → keyN → key1). If a key hits quota/rate limits or errors, the service automatically fails over to the next healthy key, and dead keys get a short cooldown.
- **Blazing fast streaming (SSE)** — realtime token-by-token output over `text/event-stream`, ready for chatbots and agent UIs. Minimax thinking blocks are streamed as `reasoning_content`.
- **Tool calling** — Minimax handles OpenAI-style `tools` natively, so you can plug your own functions.
- **Autonomous agent with a terminal sandbox** — the AI can run real shell commands, create/edit/list files, run servers and scripts, and give the user **public download links** to generated files (`/files/...`).
- **Vision** — send images (base64 data URI or public URL) in chat messages; same Minimax model understands them.
- **Audio transcription** — Groq Whisper (`whisper-large-v3-turbo`) speech-to-text (the only part using Groq).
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
| `OLLAMA_API_KEYS` | ✅ | Comma-separated Ollama cloud keys. Rotated automatically: key1, key2, ... keyN, then loops back to key1. Failover skips dead keys. Powers **all chat + vision + tool calling** via Minimax. |
| `GROQ_API_KEY` | ⚠️ | Only needed for **audio transcription** (Whisper). Not required for chat/vision. |
| `GOOGLE_API_KEY` | ❌ | Needed only for the agent's `web_search` tool. |
| `GOOGLE_CSE_ID` | ❌ | Needed only for the agent's `web_search` tool. |
| `OLLAMA_HOST` | ❌ | Default `https://ollama.com` |
| `DEFAULT_OLLAMA_MODEL` | ❌ | Default `minimax-m3:cloud` — the single model used for chat, vision and tool calling |
| `GROQ_WHISPER_MODEL` | ❌ | Default `whisper-large-v3-turbo` |
| `AGENT_MODEL` | ❌ | Default `ollama:minimax-m3:cloud` |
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
| `POST /v1/audio/transcriptions` | Whisper speech-to-text |
| `GET /files/{path}` | Public download of agent-created files |

### Models

| Model name | Backend |
|---|---|
| `ahari` (default) | **Minimax** `minimax-m3:cloud` via Ollama cloud (rotated keys) — chat, vision, tool calling |
| `ahari-vision` | Same Minimax model (alias kept for clarity) |
| `ollama/<model>` | Any Ollama model directly |
| `groq/<model>` | Any Groq model directly (chat passthrough; Groq is mainly used for audio) |
| unknown name | Always routes to Minimax `minimax-m3:cloud` |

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

> Minimax thinking blocks arrive in the stream as `delta.reasoning_content` before the final answer.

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

The same Minimax model handles images — send a base64 data URI or a public image URL:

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

> Any request containing an image automatically stays on Minimax — no separate vision model needed.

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

- `OLLAMA_API_KEYS` is split on commas: `key1,key2,key3,...,key10`.
- Every request takes the **next key in the ring**; after `key10` it loops back to `key1`.
- On `401 / 403 / 429` (or network failure) the request is **immediately retried with the next key**.
- After 2 consecutive failures a key enters a **cooldown** (30s default, `KEY_COOLDOWN_SECONDS`), so exhausted keys are skipped instead of slowing everyone down.
- Watch it live: `GET /v1/status` shows per-key usage and cooldowns.

---

## 🛡️ Notes & security

- The API is **intentionally open** (no user keys) — protect it with Railway network policies, Cloudflare, or a proxy if you deploy publicly at scale.
- The terminal sandbox runs inside the Railway container and is path-restricted (`SANDBOX_DIR`); commands are killed after their timeout. Treat it as a **demo/code-execution playground** — do not mount it to production data.
- Secrets stay in Railway Variables only; `.env` is git-ignored.
- Default rate limit: 120 requests/min/IP (`RATE_LIMIT_PER_MIN`).

## 🗂️ Project structure

```
├── app/
│   ├── main.py        # FastAPI app — all endpoints
│   ├── providers.py   # Ollama (rotated keys) + Groq Whisper, model routing
│   ├── keys.py        # KeyRing: round-robin rotation + failover + cooldown
│   ├── tools.py       # terminal / file / web-search tools + sandbox
│   └── agent.py       # autonomous tool-calling agent loop
├── Dockerfile         # Railway build
├── railway.toml       # Railway config (healthcheck, port)
├── requirements.txt
└── .env.example       # all configurable variables
```

## 📄 License

MIT — free to use, fork, and deploy. Share it with everyone who needs a free AI API.

<div align="center">

# ⚡ AharAPI — Free Universal AI API

**OpenAI-compatible · No API key required · Free forever · Runs on Railway**

Chat · Streaming · Tool calling · Vision · Audio transcription · Terminal sandbox agent

**Text on OpenRouter free models (rotated API keys) · Cloudflare Workers AI (many accounts) · Image understanding & audio on Groq**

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

- **Claude, GPT, Gemini & Grok via FreeModel** — [freemodel.in](https://freemodel.in/models) models (Claude Opus/Sonnet/Haiku 5.x, GPT-6.x, Gemini 4, Grok 4.x) behind the same keyless endpoint, with rotated `FREEMODEL_API_KEYS` and automatic failover. Streaming, tool calling and vision pass straight through.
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
| `DOCS_PASSWORD` | ❌ | Password for the home/docs page only (default `aharmax123`). Unlock with `https://<domain>/pwd?=<password>` or the form on `/`. The API (`/v1/*`, `/health`, `/files/*`) never needs a password. |
| `ADMIN_TOKEN` | ❌ | Enables `POST /v1/admin/keys` to add/remove keys at runtime (see below). Disabled if unset. |
| `FREEMODEL_API_KEYS` | ✅ for Claude / GPT / Gemini / Grok models | Comma-separated FreeModel keys (`fm_...`, from [freemodel.in](https://freemodel.in)). Rotated round-robin with failover: key1 → key2 → … → keyN → key1; a rejected, out-of-quota or rate-limited key is skipped for a while. Also accepts `FREEMODEL_API_KEY` or numbered `FREEMODEL_API_KEY_1`, `FREEMODEL_API_KEY_2`, ... |
| `FREEMODEL_BASE_URL` | ❌ | Default `https://freemodel.in/v1` |
| `FREEMODEL_MODELS` | ❌ | Comma-separated FreeModel model ids. Default: the 15 Claude / GPT / Gemini / Grok ids in the Models table |
| `NVIDIA_API_KEYS` | ✅ for NVIDIA models | Comma-separated NVIDIA NIM keys (`nvapi-...`, from [build.nvidia.com](https://build.nvidia.com)). Rotated + failover. Also `NVIDIA_API_KEY` or `NVIDIA_API_KEY_1`, `NVIDIA_API_KEY_2`, ... |
| `NVIDIA_BASE_URL` | ❌ | Default `https://integrate.api.nvidia.com/v1` |
| `NVIDIA_MODELS` | ❌ | Comma-separated NVIDIA model ids (default: the 15 listed in the Models table) |
| `NVIDIA_REASONING_EFFORT` | ❌ | Optional `low` / `medium` / `high`. Sent to NVIDIA models; automatically retried without it if a model rejects it. |
| `CLOUDFLARE_ACCOUNTS` | ✅ for Cloudflare models, images, Whisper, embeddings | **Many accounts:** `account_id:api_token,account_id:api_token,...`. Rotated round-robin with failover (bad token, rate limit, exhausted free quota → next account, then loops back to the first). Also accepts numbered `CLOUDFLARE_ACCOUNT_1=id:token`, `CLOUDFLARE_ACCOUNT_2=...`, or pairs `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ACCOUNT_ID_1` + `CLOUDFLARE_API_TOKEN_1`, ... |
| `CLOUDFLARE_MODELS` | ❌ | Comma-separated Cloudflare chat model ids (default: all Cloudflare text-generation models, see Models table) |
| `CLOUDFLARE_QUOTA_COOLDOWN` | ❌ | Default `3600`. Seconds an account rests after using up its daily free neurons (quota resets 00:00 UTC) |
| `CLOUDFLARE_TIMEOUT` | ❌ | Default `180` seconds for image / Whisper / embedding requests |
| `IMAGE_MODEL` | ❌ | Default image model, default `flux-1-schnell` |
| `IMAGE_SIZE` | ❌ | Default `1024x1024` |
| `GROQ_API_KEYS` | ✅ | **Multiple Groq keys**, comma-separated (`gsk_a,gsk_b,gsk_c`), rotated + failover for vision, chat and audio. Also `GROQ_API_KEY` or `GROQ_API_KEY_1`, `GROQ_API_KEY_2`, ... |
| `GROQ_API_KEY` | ✅ (if not using `GROQ_API_KEYS`) | Required for **image understanding** and **audio transcription**. |
| `GOOGLE_API_KEY` | ❌ | Needed only for the agent's `web_search` tool. |
| `GOOGLE_CSE_ID` | ❌ | Needed only for the agent's `web_search` tool. |
| `DEFAULT_MODEL` | ❌ | Default `openrouter/free`. Set to a specific free model id (e.g. `meta-llama/llama-3.3-70b-instruct:free`) to pin it. |
| `GROQ_VISION_MODEL` | ❌ | Groq model used for every image request. Default `qwen/qwen3.8-27b`. |
| `GROQ_VISION_FALLBACKS` | ❌ | Comma-separated backup Groq vision models tried if the main one is unavailable or rate limited. Default `qwen/qwen3.6-27b,meta-llama/llama-4-scout-17b-16e-instruct`. |
| `GROQ_REASONING_FORMAT` | ❌ | Optional (`hidden`, `parsed` or `raw`) — sent to Groq as `reasoning_format` to control Qwen thinking output. |
| `GROQ_WHISPER_MODEL` | ❌ | Default `whisper-large-v3-turbo` (Groq). Cloudflare Whisper is chosen with `cf/whisper` or `cf/whisper-large-v3-turbo` |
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
| `POST /v1/images/generations` | Image generation (Cloudflare FLUX / Leonardo / SDXL, any aspect ratio, OpenAI-compatible) |
| `POST /v1/audio/transcriptions` | Whisper speech-to-text (Groq or Cloudflare) |
| `POST /v1/embeddings` | Text embeddings (Cloudflare bge models) |
| `GET /files/{path}` | Public download of agent-created files |

### Models

| Model name | Backend |
|---|---|
| `ahari` (default) | `DEFAULT_MODEL` (default `openrouter/free`) — chat, tool calling; any request with an image is routed to Groq vision |
| `ahari-vision` | Groq vision model (`GROQ_VISION_MODEL`) |
| `claude-opus-5-5` · `claude-sonnet-5-5` · `claude-sonnet-5` · `claude-haiku-5.5` | **FreeModel — Anthropic Claude** (rotated `FREEMODEL_API_KEYS`) |
| `gpt-6.2-astra` · `gpt-6-luna` · `gpt-6.2-sol` · `gpt-6.1-terra` · `gpt-5.6-terra` | **FreeModel — OpenAI GPT** |
| `gemini-4-argon` · `gemini-4-hydrogen` · `gemini-4-carbon` | **FreeModel — Google Gemini** |
| `grok-4.6` · `grok-4.7` · `grok-4.5` | **FreeModel — xAI Grok** |
| `MiniMaxAI/MiniMax-M2.7` · `deepseek-ai/DeepSeek-V4-Flash-0731` · `zai-org/GLM-5.3-Flash` | Gonka models (rotated `GONKA_API_KEYS`). Also work as `gonka/<id>` or short aliases `minimax`, `deepseek`, `glm` |
| `nvidia/nemotron-3.5-bolt-e4b` · `nvidia/nemotron-3.5-lightning-30b-a3b` · `minimaxai/minimax-m3.1-flash` · `nvidia/nemotron-3.5-super-vl-120b-a12b` · `z-ai/glm-5.3-flash` · `nvidia/nemotron-3-ultra-550b-a55b` · `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` · `moonshotai/kimi-k3.1-pro` · `stepfun-ai/step-5-preview` · `thinkingmachines/inkling-2-small` · `thinkingmachines/inkling-2-mini` · `poolside/laguna-xs-2.1` · `nvidia/ising-calibration-1.5-31b` · `nvidia/llama-3.1-nemotron-safety-guard-8b-v3` · `nvidia/riva-translate-4b-instruct-v2` | NVIDIA NIM models (rotated `NVIDIA_API_KEYS`). Use the exact id, or `nim/<short name>` (e.g. `nim/glm-5.3-flash`, `nim/minimax`) |
| `@cf/openai/gpt-oss-120b` · `@cf/meta/llama-3.3-70b-instruct-fp8-fast` · `@cf/qwen/qwen3.8-27b` · `@cf/zai-org/glm-5.3` · `@cf/google/gemma-4-26b-a4b-it` · `@cf/deepseek-ai/deepseek-v4.1-flash-1017` · … (22 text models, see `GET /v1/models`) | Cloudflare Workers AI (rotated across all `CLOUDFLARE_ACCOUNTS`). Use the full `@cf/...` id, `cf/<id without @cf/>`, or `cf/<short name>` (e.g. `cf/gpt-oss-120b`, `cf/llama-4-scout-17b-16e-instruct`). Unknown `@cf/...` ids pass through, so new Cloudflare models work immediately |
| `<provider>/<model>:free` | Any free OpenRouter model directly, e.g. `meta-llama/llama-3.3-70b-instruct:free` — list them with `GET /v1/models` |
| `groq/<model>` | Any Groq model directly, e.g. `groq/qwen/qwen3.8-27b` |
| unknown bare name (e.g. `gpt-4o`) | Routes to the default free model. Paid OpenRouter models are rejected with HTTP 400 |

---

## 💬 Usage Examples (every language)

### Claude / GPT / Gemini / Grok (FreeModel)

Use the exact model id. Dots and dashes are interchangeable (`claude-haiku-5.5` = `claude-haiku-5-5`). The `fm/` prefix also works and unlocks short aliases (`fm/claude`, `fm/sonnet`, `fm/opus`, `fm/gpt`, `fm/gemini`, `fm/grok`) and lets you use a brand-new FreeModel id that is not in the list yet.

```python
from openai import OpenAI

client = OpenAI(base_url="https://api.aharbot.qzz.io/v1", api_key="unused")

result = client.chat.completions.create(
    model="claude-haiku-5.5",   # or gpt-6-luna, gemini-4-hydrogen, grok-4.7, ...
    messages=[
        {"role": "system", "content": "You are a helpful Python reviewer."},
        {"role": "user", "content": "Is `if x == None:` good style?"},
    ],
)
print(result.choices[0].message.content)
```

```bash
curl https://api.aharbot.qzz.io/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"claude-sonnet-5-5","stream":true,"messages":[{"role":"user","content":"Hi!"}]}'
```

> FreeModel's own plan limits apply to your keys (the free plan covers `claude-haiku-5.5`, `gpt-6.2-astra`, `gpt-6-luna` and `grok-4.7`). Some models can be in maintenance, see [freemodel.in/status](https://freemodel.in/status).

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

Powered by **Cloudflare Workers AI** text-to-image models, rotated across all your Cloudflare accounts. Images are saved in the sandbox and returned as public links.

| `model` | Cloudflare model |
|---|---|
| `flux-1-schnell` (default, fastest) | `@cf/black-forest-labs/flux-1-schnell` |
| `flux-2-klein-4b` | `@cf/black-forest-labs/flux-2-klein-4b` |
| `flux-2-klein-9b` | `@cf/black-forest-labs/flux-2-klein-9b` |
| `flux-2-dev` | `@cf/black-forest-labs/flux-2-dev` |
| `phoenix-1.0` | `@cf/leonardo/phoenix-1.0` |
| `lucid-origin` | `@cf/leonardo/lucid-origin` |
| `sdxl` | `@cf/stabilityai/stable-diffusion-xl-base-1.0` |
| `sdxl-lightning` | `@cf/bytedance/stable-diffusion-xl-lightning` |
| `dreamshaper-8-lcm` | `@cf/lykon/dreamshaper-8-lcm` |

`dall-e-3`, `gpt-image-1` and `ahari-image` map to the default model. You can also pass `cf/<short name>` or the full `@cf/...` id.

```bash
curl https://api.aharbot.qzz.io/v1/images/generations \
  -H "Content-Type: application/json" \
  -d '{"prompt":"a flying cat","model":"flux-2-klein-9b","aspect_ratio":"16:9","quality":"high","n":1}'
# => {"data":[{"url":"https://api.aharbot.qzz.io/files/images/<id>.png"}], ...}
```

| Field | Description |
|---|---|
| `prompt` | Required |
| `model` | See table above (default `flux-1-schnell`) |
| `n` | 1–4 images (default 1) |
| `size` | Pixels (`1024x1024` default, `1280x720` ...) **or** a ratio / preset (`16:9`, `widescreen`, `portrait` ...). Snapped to multiples of 16 (256–2048) |
| `aspect_ratio` | `1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `21:9`, `9:21`, `5:4`, `4:5`. Keeps ≈1 megapixel (16:9 → 1360×768); with a pixel `size` it uses that size's pixel count |
| `quality` | `draft` · `standard` (default) · `high` · `ultra`; also OpenAI's `low`, `medium`, `high`, `hd`, `auto`. Sets the pixel budget (≈0.5 / 1 / 2 / 4 MP) and the model's diffusion steps. An exact pixel `size` keeps its size |
| `guidance` | Prompt adherence: `phoenix-1.0` (2–10), `lucid-origin` (0–10), Stable Diffusion models (0–20) |
| `negative_prompt` | Leonardo (`phoenix-1.0`, `lucid-origin`) and Stable Diffusion (`sdxl`, `sdxl-lightning`, `dreamshaper-8-lcm`) models |
| `steps` | Overrides the quality preset: `flux-1-schnell` (1–8), Stable Diffusion models (1–20), `phoenix-1.0` (1–50), `lucid-origin` (1–40). FLUX.2 has no steps |
| `seed` | Optional |
| `response_format` | `url` (default) or `b64_json` (also includes `url`) |

**Aspect ratios:** `flux-1-schnell` can only render 1024×1024, so for any other shape or for `high` / `ultra` quality it automatically uses `flux-2-klein-4b` (the response's `model` and `note` fields say so). The response also includes the final `size`, e.g. `"size": "1360x768"`.

| Ratio | Size | Ratio | Size |
|---|---|---|---|
| `1:1` | 1024×1024 | `3:2` | 1248×832 |
| `16:9` | 1360×768 | `2:3` | 832×1248 |
| `9:16` | 768×1360 | `21:9` | 1568×672 |
| `4:3` | 1184×880 | `4:5` | 912×1152 |
| `3:4` | 880×1184 | `5:4` | 1152×912 |

**Quality presets** (pixel budget, shown for `1:1` and `16:9`; the steps column is what each model gets):

| `quality` | `1:1` | `16:9` | Steps: schnell / SDXL-Lightning | SDXL | DreamShaper | Phoenix | Lucid Origin |
|---|---|---|---|---|---|---|---|
| `draft` | 720×720 | 960×544 | 2 | 10 | 2 | 15 | 15 |
| `standard` | 1024×1024 | 1360×768 | 4 | 20 | 4 | 25 | 25 |
| `high` | 1456×1456 | 1936×1088 | 6 | 20 | 8 | 35 | 32 |
| `ultra` | 2048×2048 | 2048×1152 | 8 | 20 | 12 | 50 | 40 |

Some models are capped to what they handle well: DreamShaper stays at 768×768 (≈0.6 MP) and SDXL-Lightning at ≈1 MP. FLUX.2 models only use the pixel budget. The response includes `quality` and the final `size`.

```python
from openai import OpenAI
client = OpenAI(base_url="https://api.aharbot.qzz.io/v1", api_key="unused")
img = client.images.generate(model="flux-1-schnell", prompt="a flying cat", size="1024x1024")
print(img.data[0].url)
```

The agent (`/v1/agent/run`) also has a `generate_image` tool, so it can create an image and hand you the link.

---

## 🎙️ Audio transcription

Three Whisper options behind one endpoint:

| `model` | Backend |
|---|---|
| `whisper-large-v3-turbo` (default) | Groq Whisper (`GROQ_API_KEYS`) |
| `cf/whisper` | Cloudflare `@cf/openai/whisper` (rotated `CLOUDFLARE_ACCOUNTS`) |
| `cf/whisper-large-v3-turbo` | Cloudflare `@cf/openai/whisper-large-v3-turbo` |

```bash
curl https://api.aharbot.qzz.io/v1/audio/transcriptions \
  -F "file=@meeting.mp3" \
  -F "model=cf/whisper-large-v3-turbo"
# => {"text": "..."}
```

`response_format`: `json` (default), `text`, `verbose_json` (adds `language`, `words`, `segments`, `vtt` on the Cloudflare models) or `vtt` (Cloudflare only).

```python
from openai import OpenAI

client = OpenAI(base_url="https://api.aharbot.qzz.io/v1", api_key="unused")
with open("meeting.mp3", "rb") as f:
    result = client.audio.transcriptions.create(model="cf/whisper", file=f)
print(result.text)
```

---

## 🧮 Embeddings

```bash
curl https://api.aharbot.qzz.io/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"model":"@cf/baai/bge-m3","input":["hello","world"]}'
```

Models: `@cf/baai/bge-m3`, `@cf/baai/bge-small-en-v1.5`, `@cf/baai/bge-base-en-v1.5`, `@cf/baai/bge-large-en-v1.5` (short names like `bge-m3` also work).

---

## ☁️ Multiple Cloudflare accounts

Each Cloudflare account gives you its own free daily allowance (10,000 neurons), so add as many as you like. In Railway → Variables:

```
CLOUDFLARE_ACCOUNTS=7803b935...:cfut_abc...,9a1c44e0...:cfut_def...,5b2d77f1...:cfut_ghi...
```

or one variable per account (easier to edit): `CLOUDFLARE_ACCOUNT_1=id:token`, `CLOUDFLARE_ACCOUNT_2=id:token`, ... or pairs: `CLOUDFLARE_ACCOUNT_ID_1` + `CLOUDFLARE_API_TOKEN_1`, `CLOUDFLARE_ACCOUNT_ID_2` + `CLOUDFLARE_API_TOKEN_2`, ...

Requests go account 1 → 2 → 3 → back to 1. If an account's token is rejected, it is rate limited, or its free daily neurons run out (Cloudflare error `4006`), the request is retried on the next account and the bad one rests (`CLOUDFLARE_QUOTA_COOLDOWN`, default 1 hour). Chat, images, Whisper and embeddings all share the same rotation. Create each token at *dash.cloudflare.com → My Profile → API Tokens* with the **Workers AI** permission.

---

## ➕ Adding more API keys

**Permanent (recommended):** in Railway → Variables, append keys to the comma-separated list and redeploy:

```
GONKA_API_KEYS=key1,key2,key3,key4
OPENROUTER_API_KEYS=sk-or-v1-a,sk-or-v1-b
```

The same works for FreeModel (`FREEMODEL_API_KEYS=fm_a,fm_b`), NVIDIA and Groq (`NVIDIA_API_KEYS=nvapi-a,nvapi-b`, `GROQ_API_KEYS=gsk_a,gsk_b`) and Cloudflare (`CLOUDFLARE_ACCOUNTS=acct1:token1,acct2:token2`).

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

`provider` is `gonka`, `nvidia`, `freemodel`, `groq`, `cloudflare` or `openrouter`. For `cloudflare` the key is `account_id:api_token`. Check rotation with `GET /v1/status`.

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
│   ├── providers.py   # OpenRouter, FreeModel (Claude/GPT/Gemini/Grok), Gonka, NVIDIA, Cloudflare, Groq + model routing
│   ├── keys.py        # KeyRing: round-robin rotation + failover + cooldown
│   ├── tools.py       # terminal / file / web-search tools + sandbox
│   ├── cloudflare.py  # Cloudflare Workers AI: multi-account images, Whisper, embeddings
│   ├── images.py      # image generation (Cloudflare FLUX / Leonardo)
│   ├── static/docs.html  # the docs home page served at /
│   └── agent.py       # autonomous tool-calling agent loop
├── test_freemodel.py  # live smoke test for the FreeModel provider
├── Dockerfile         # Railway build
├── railway.toml       # Railway config (healthcheck, port)
├── requirements.txt
└── .env.example       # all configurable variables
```

## 📄 License

MIT — free to use, fork, and deploy. Share it with everyone who needs a free AI API.

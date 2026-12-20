"""Smoke test for the FreeModel provider (Claude / GPT / Gemini / Grok).

Direct mode (talks to freemodel.in with your key, same as the official snippet):
    FREEMODEL_API_KEY=fm_... python test_freemodel.py

Through your deployed AharAPI (no key needed on the client side):
    python test_freemodel.py --base-url https://your-app.up.railway.app/v1

Options: --models claude-haiku-5.5,gpt-6-luna   --all (every model)   --stream   --tools
"""
import argparse
import json
import os
import sys
import time

from openai import OpenAI

FREE_PLAN = ["claude-haiku-5.5", "gpt-6-luna", "gpt-6.2-astra", "grok-4.7"]
ALL = FREE_PLAN + [
    "claude-opus-5-5", "claude-sonnet-5-5", "claude-sonnet-5", "gpt-6.2-sol", "gpt-6.1-terra",
    "gpt-5.6-terra", "gemini-4-argon", "gemini-4-hydrogen", "gemini-4-carbon", "grok-4.6", "grok-4.5",
]
WEATHER = [{"type": "function", "function": {
    "name": "get_weather", "description": "Get weather for a city",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="https://freemodel.in/v1")
    ap.add_argument("--models", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--stream", action="store_true")
    ap.add_argument("--tools", action="store_true")
    a = ap.parse_args()

    direct = "freemodel.in" in a.base_url
    key = os.environ.get("FREEMODEL_API_KEY") or ("" if direct else "unused")
    if not key:
        sys.exit("Set FREEMODEL_API_KEY=fm_... first")
    client = OpenAI(base_url=a.base_url, api_key=key, timeout=120)
    models = [m for m in a.models.split(",") if m] or (ALL if a.all else FREE_PLAN)

    ok = 0
    for model in models:
        t0 = time.time()
        try:
            kw = dict(model=model, messages=[
                {"role": "system", "content": "You are a helpful Python reviewer."},
                {"role": "user", "content": "Is `if x == None:` good style? Answer in one sentence."
                 if not a.tools else "What is the weather in Paris? Use the tool."},
            ], max_tokens=300)
            if a.tools:
                kw["tools"] = WEATHER
            if a.stream:
                text = ""
                for ch in client.chat.completions.create(stream=True, **kw):
                    if ch.choices and ch.choices[0].delta.content:
                        text += ch.choices[0].delta.content
                out = text
            else:
                msg = client.chat.completions.create(**kw).choices[0].message
                out = msg.content or ""
                if msg.tool_calls:
                    out = "TOOL CALL: " + json.dumps([t.function.model_dump() for t in msg.tool_calls])
            print(f"PASS {model:<22} {time.time() - t0:5.1f}s  {out.strip()[:110]!r}")
            ok += 1
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL {model:<22} {time.time() - t0:5.1f}s  {str(exc)[:160]}")
    print(f"\n{ok}/{len(models)} passed")
    sys.exit(0 if ok == len(models) else 1)


if __name__ == "__main__":
    main()

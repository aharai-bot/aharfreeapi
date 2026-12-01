"""Terminal chat client for the Gonka models, with multi-key rotation.

Keys: GONKA_API_KEYS=key1,key2,key3 (or GONKA_API_KEY). On 401/402/403/429 the
next key is used automatically, looping back to the first after the last.
Runs standalone (talks to proxy.gonkabroker.com directly):  python chat_cli.py
"""
import os
import sys

from openai import OpenAI

BASE_URL = os.getenv("GONKA_BASE_URL", "https://proxy.gonkabroker.com/v1")
KEYS = [k.strip() for k in (os.getenv("GONKA_API_KEYS") or os.getenv("GONKA_API_KEY") or "").split(",") if k.strip()]
if not KEYS:
    sys.exit("Set GONKA_API_KEYS=key1,key2,... first.")

MODELS = [
    "MiniMaxAI/MiniMax-M2.7",
    "deepseek-ai/DeepSeek-V4-Flash-0731",
    "zai-org/GLM-5.3-Flash",
]
current = MODELS[1]
messages = []
key_idx = 0

HELP = """Commands:
  /models        list models
  /model <n>     switch by number (e.g. /model 1)
  /model <name>  switch by name or part of it (e.g. /model glm)
  /keys          show keys (masked)
  /addkey <key>  add another API key
  /reset         clear history
  /help          show this help
  /exit          quit
Press Ctrl+C during a reply to stop it."""


def client_for(i):
    return OpenAI(base_url=BASE_URL, api_key=KEYS[i])


def show_models():
    for i, m in enumerate(MODELS, 1):
        print(f" {'*' if m == current else ' '} {i}. {m}")


def pick_model(arg):
    arg = arg.strip()
    if arg.isdigit() and 1 <= int(arg) <= len(MODELS):
        return MODELS[int(arg) - 1]
    matches = [m for m in MODELS if arg.lower() in m.lower()]
    return matches[0] if len(matches) == 1 else None


def open_stream():
    """Try each key once, starting at the current one; rotate on failure."""
    global key_idx
    last = None
    for _ in range(len(KEYS)):
        try:
            return client_for(key_idx).chat.completions.create(model=current, messages=messages, stream=True)
        except Exception as e:
            last = e
            code = getattr(e, "status_code", None)
            if code in (401, 402, 403, 429) or code is None or code >= 500:
                print(f"\n[key #{key_idx + 1} failed ({code}), trying next]", flush=True)
                key_idx = (key_idx + 1) % len(KEYS)
                continue
            raise
    raise last


print(HELP, "\n")
show_models()
print(f"\n{len(KEYS)} key(s) loaded.\n")

while True:
    try:
        user_input = input(f"You [{current.split('/')[-1]}]: ").strip()
    except (KeyboardInterrupt, EOFError):
        print("\nBye!")
        break
    if not user_input:
        continue

    if user_input.startswith("/"):
        cmd, _, arg = user_input.partition(" ")
        cmd = cmd.lower()
        if cmd in ("/exit", "/quit"):
            print("Bye!")
            break
        elif cmd == "/reset":
            messages.clear()
            print("History cleared.\n")
        elif cmd == "/models":
            show_models()
            print()
        elif cmd == "/model":
            if not arg:
                show_models()
            else:
                chosen = pick_model(arg)
                if chosen:
                    current = chosen
                    print(f"Switched to {current}\n")
                else:
                    print("No unique match. Use /models to see the list.\n")
        elif cmd == "/keys":
            for i, k in enumerate(KEYS, 1):
                print(f" {'*' if i - 1 == key_idx else ' '} {i}. ...{k[-4:]}")
            print()
        elif cmd == "/addkey":
            if arg.strip() and arg.strip() not in KEYS:
                KEYS.append(arg.strip())
                print(f"Added. {len(KEYS)} key(s) total.\n")
            else:
                print("Usage: /addkey <key> (must be new)\n")
        elif cmd == "/help":
            print(HELP, "\n")
        else:
            print("Unknown command. Type /help\n")
        continue

    messages.append({"role": "user", "content": user_input})
    reply = ""
    try:
        stream = open_stream()
        print("AI: ", end="", flush=True)
        try:
            for chunk in stream:
                if not chunk.choices:
                    continue
                text = getattr(chunk.choices[0].delta, "content", None) or ""
                if text:
                    print(text, end="", flush=True)
                    reply += text
        except KeyboardInterrupt:
            stream.close()
            print("\n[stopped]", end="")
        print("\n")
        # rotate to the next key after each request (round-robin)
        key_idx = (key_idx + 1) % len(KEYS)
        if reply:
            messages.append({"role": "assistant", "content": reply})
        else:
            messages.pop()
    except Exception as e:
        print(f"\n[Error] {e}\n")
        messages.pop()

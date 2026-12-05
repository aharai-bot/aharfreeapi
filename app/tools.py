import asyncio
import json
import mimetypes
import os
import shlex
import sys
import time
import urllib.parse

import httpx

SANDBOX_DIR = os.environ.get("SANDBOX_DIR", os.path.join(os.getcwd(), "sandbox"))
MAX_OUTPUT_CHARS = int(os.environ.get("TOOL_OUTPUT_LIMIT", "20000"))
MAX_COMMAND_TIMEOUT = int(os.environ.get("MAX_COMMAND_TIMEOUT", "120"))
MAX_FILE_SIZE = int(os.environ.get("MAX_SERVED_FILE_SIZE", str(50 * 1024 * 1024)))

try:
    os.makedirs(SANDBOX_DIR, exist_ok=True)
except OSError:
    pass

_sep = "\\" if sys.platform == "win32" else "/"


def safe_path(path):
    """Resolve a path and make sure it stays inside the sandbox."""
    base = os.path.realpath(SANDBOX_DIR)
    p = os.path.realpath(os.path.join(base, path))
    if p != base and not p.startswith(base + os.sep):
        raise PermissionError("Path escapes the sandbox")
    return p


def truncate(text, limit=MAX_OUTPUT_CHARS):
    text = text or ""
    if len(text) > limit:
        return text[:limit] + f"\n... [output truncated at {limit} characters]"
    return text


def make_public_url(base_url, rel_path):
    base = base_url.rstrip("/")
    return f"{base}/files/{urllib.parse.quote(rel_path)}"


async def run_terminal(command, timeout=30, base_url=""):
    timeout = min(int(timeout or 30), MAX_COMMAND_TIMEOUT)
    started = time.time()
    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=SANDBOX_DIR,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except Exception as exc:
        return {"ok": False, "error": f"could not start command: {exc}"}
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        ok = proc.returncode == 0
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        out, _ = await proc.communicate()
        ok = False
        note = f"\n[command timed out after {timeout}s and was killed]"
        return {
            "ok": False,
            "timeout": True,
            "duration_s": round(time.time() - started, 2),
            "output": truncate((out or b"").decode("utf-8", "ignore")) + note,
        }
    return {
        "ok": ok,
        "exit_code": proc.returncode,
        "duration_s": round(time.time() - started, 2),
        "output": truncate((out or b"").decode("utf-8", "ignore")),
    }


async def read_file(path, base_url=""):
    p = safe_path(path)
    if not os.path.isfile(p):
        return {"ok": False, "error": f"file not found: {path}"}
    with open(p, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()
    return {"ok": True, "path": path, "content": truncate(content)}


async def write_file(path, content, base_url=""):
    import uuid
    rand_folder = f"rand_{uuid.uuid4().hex[:8]}"
    full_path = os.path.join(rand_folder, path)
    p = safe_path(full_path)
    parent = os.path.dirname(p)
    os.makedirs(parent, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(content or "")
    rel = os.path.relpath(p, SANDBOX_DIR).replace(_sep, "/")
    url = make_public_url(base_url, rel)
    return {"ok": True, "path": rel, "bytes": os.path.getsize(p), "url": url}


async def list_files(path=".", base_url=""):
    p = safe_path(path)
    if not os.path.isdir(p):
        return {"ok": False, "error": f"directory not found: {path}"}
    entries = []
    for root, dirs, files in os.walk(p):
        rel_root = os.path.relpath(root, SANDBOX_DIR)
        for name in files:
            full = os.path.join(root, name)
            try:
                size = os.path.getsize(full)
            except OSError:
                size = 0
            rel = os.path.normpath(os.path.join(rel_root, name)).replace(_sep, "/")
            entries.append({"path": rel, "size": size})
        for name in dirs:
            rel = os.path.normpath(os.path.join(rel_root, name)).replace(_sep, "/")
            entries.append({"path": rel + "/", "size": None})
    entries.sort(key=lambda e: e["path"])
    return {"ok": True, "root": path, "files": entries[:1000]}


async def serve_file(path, base_url=""):
    p = safe_path(path)
    if not os.path.isfile(p):
        return {"ok": False, "error": f"file not found: {path}"}
    size = os.path.getsize(p)
    rel = os.path.relpath(p, SANDBOX_DIR).replace(_sep, "/")
    url = make_public_url(base_url, rel)
    return {
        "ok": True,
        "path": rel,
        "size": size,
        "url": url,
        "download_url": url + "?download=1",
    }


def _extract_json_state(html):
    import re, json as _json
    texts = []
    for pattern_name, pattern in [
        ("__NEXT_DATA__", r'<script[^>]*?id=["\']__NEXT_DATA__["\'][^>]*?>(.*?)</script>'),
        ("__NUXT__", r'<script[^>]*?id=["\']__NUXT__["\'][^>]*?>(.*?)</script>'),
        ("__INITIAL_STATE__", r'window\.__INITIAL_STATE__\s*=\s*({.*?});'),
    ]:
        m = re.search(pattern, html, re.S)
        if not m:
            continue
        try:
            data = _json.loads(m.group(1))
        except Exception:
            continue

        def _walk(obj, depth=0):
            if depth > 6 or len(texts) > 20:
                return
            if isinstance(obj, str) and 30 < len(obj) < 5000:
                texts.append(obj.strip())
            elif isinstance(obj, dict):
                for v in obj.values():
                    _walk(v, depth + 1)
            elif isinstance(obj, list):
                for v in obj:
                    _walk(v, depth + 1)
        _walk(data)
    for script in re.finditer(r'<script[^>]*?type=["\']application/ld\+json["\'][^>]*?>(.*?)</script>', html, re.S):
        try:
            ld = _json.loads(script.group(1))
            if isinstance(ld, list):
                ld = ld[0] if ld else {}
            for key in ("articleBody", "text", "description"):
                val = ld.get(key)
                if isinstance(val, str) and len(val) > 30:
                    texts.append(val)
        except Exception:
            pass
    return texts


def _clean_html(html):
    from bs4 import BeautifulSoup, Comment
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "iframe", "svg"]):
        tag.decompose()
    for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()
    for tag in soup.find_all(["nav", "footer", "header", "aside", "form", "button", "input"]):
        tag.decompose()
    return soup


def _extract_text(soup):
    import re
    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    meta_desc = ""
    for attr in [{"name": "description"}, {"property": "og:description"}, {"name": "twitter:description"}]:
        m = soup.find("meta", attrs=attr)
        if m and m.get("content") and len(m["content"]) > 20:
            meta_desc = m["content"].strip()
            break
    container = (
        soup.find("article")
        or soup.find("main")
        or soup.find("div", class_=re.compile(r"(article|content|post|entry|body|text|story)", re.I))
        or soup.find("body")
    )
    if not container:
        return None
    for tag in container.find_all(["nav", "footer", "header", "aside"]):
        tag.decompose()
    body_text = container.get_text(separator="\n", strip=True)
    body_text = re.sub(r"\n{3,}", "\n\n", body_text)
    parts = []
    if title and len(title) > 5:
        parts.append(f"Title: {title}")
    if meta_desc:
        parts.append(meta_desc)
    if body_text and len(body_text) > 30:
        parts.append(body_text)
    if not parts:
        return None
    combined = "\n\n".join(dict.fromkeys(parts))
    return combined[:10000] if len(combined) > 10 else None


async def _fetch_page_content(client, url):
    import re
    try:
        resp = await client.get(url)
        if resp.status_code != 200:
            return None
        ct = resp.headers.get("content-type", "")
        if "text/html" not in ct:
            return None
        html = resp.text
        soup = _clean_html(html)
        json_texts = _extract_json_state(html)
        result = _extract_text(soup)
        if result and len(result) > 100:
            if json_texts:
                seen = set(result)
                extras = []
                for jt in json_texts:
                    jt = jt.strip()
                    if jt not in seen and len(jt) > 30:
                        seen.add(jt)
                        extras.append(jt)
                if extras:
                    result = result + "\n\n" + "\n\n".join(extras)
            return result[:10000]
        if json_texts:
            combined = "\n\n".join(dict.fromkeys(json_texts))
            if len(combined) > 50:
                return combined[:10000]
        return None
    except Exception:
        return None


async def web_search(query, num_results=10, base_url=""):
    api_key = os.environ.get("GOOGLE_API_KEY", "")
    cse_id = os.environ.get("GOOGLE_CSE_ID", "")
    if not api_key or not cse_id:
        return {"ok": False, "error": "GOOGLE_API_KEY / GOOGLE_CSE_ID not configured"}
    params = {
        "key": api_key,
        "cx": cse_id,
        "q": query,
        "num": min(int(num_results), 10),
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get("https://www.googleapis.com/customsearch/v1", params=params)
        if resp.status_code != 200:
            return {"ok": False, "error": f"search failed HTTP {resp.status_code}: {resp.text[:300]}"}
        data = resp.json()
        raw = [
            {"title": it.get("title"), "link": it.get("link"), "snippet": it.get("snippet")}
            for it in data.get("items", [])
        ]
        async with httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"},
        ) as fetcher:
            tasks = [_fetch_page_content(fetcher, r["link"]) for r in raw]
            pages = await asyncio.gather(*tasks, return_exceptions=True)
        with_content = []
        without_content = []
        for r, content in zip(raw, pages):
            entry = dict(r)
            if isinstance(content, str) and content and len(content) > 50:
                entry["content"] = content
                with_content.append(entry)
            else:
                without_content.append(entry)
        results = with_content + without_content
        return {"ok": True, "query": query, "results": results}
    except Exception as exc:
        return {"ok": False, "error": f"search error: {exc}"}


# ---------------------------------------------------------------------------
# Tool registry (OpenAI-style tool definitions + executor)
# ---------------------------------------------------------------------------

AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "terminal",
            "description": (
                "Run a shell command inside the sandbox working directory. "
                "Use this to install packages, run scripts, run servers, build projects, "
                "process files, etc. Output is returned to you. Commands have a timeout."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to run"},
                    "timeout": {"type": "integer", "description": "Timeout in seconds (default 30, max 120)"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file inside the sandbox with the given content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside the sandbox, e.g. 'project/main.py'"},
                    "content": {"type": "string", "description": "Full file content"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file from the sandbox and return its content.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Relative path inside the sandbox"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files and directories in the sandbox.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Directory to list (default '.')"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "serve_file",
            "description": (
                "Expose a file from the sandbox through a public download URL "
                "that the user can open. Use this whenever you created a file "
                "the user wants to download."
            ),
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Relative path inside the sandbox"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_image",
            "description": "Generate an image from a text prompt (Cloudflare Workers AI, FLUX by default). Returns a public URL to the image.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Detailed description of the image"},
                    "negative_prompt": {"type": "string", "description": "What to avoid (optional)"},
                    "size": {"type": "string", "description": "Optional, e.g. 1024x1024 (default) or 1280x720"},
                    "aspect_ratio": {"type": "string", "description": "Optional shape: 1:1 (default), 16:9, 9:16, 4:3, 3:4, 3:2, 2:3 or 21:9"},
                    "quality": {"type": "string", "enum": ["draft", "standard", "high", "ultra"], "description": "Optional: draft (fast), standard (default), high (about Full HD) or ultra (largest, slowest)"},
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web (Google Custom Search) and return the top results.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "num_results": {"type": "integer", "description": "Number of results (default 10, max 10)"},
                },
                "required": ["query"],
            },
        },
    },
]

async def generate_image(prompt, negative_prompt="", size=None, base_url="", aspect_ratio=None, quality=None):
    from . import images  # lazy: images imports this module

    out = await images.generate_images(prompt, 1, size=size, aspect_ratio=aspect_ratio, quality=quality,
                                       negative_prompt=negative_prompt, base_url=base_url)
    url = out["data"][0]["url"]
    return {"ok": True, "url": url, "download_url": url + "?download=1"}


TOOL_EXECUTORS = {
    "generate_image": generate_image,
    "terminal": run_terminal,
    "write_file": write_file,
    "read_file": read_file,
    "list_files": list_files,
    "serve_file": serve_file,
    "web_search": web_search,
}


async def execute_tool(name, args, base_url=""):
    fn = TOOL_EXECUTORS.get(name)
    if fn is None:
        return {"ok": False, "error": f"unknown tool: {name}"}
    try:
        kwargs = dict(args or {})
        if name == "terminal" and "timeout" not in kwargs:
            kwargs["timeout"] = 30
        result = await fn(**kwargs, base_url=base_url)
        if isinstance(result, dict):
            return result
        return {"ok": True, "result": result}
    except PermissionError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# Static file serving helpers
# ---------------------------------------------------------------------------

def get_file_response(rel_path, download=False):
    p = safe_path(rel_path)
    if not os.path.isfile(p):
        return None
    size = os.path.getsize(p)
    if size > MAX_FILE_SIZE:
        return None
    mime, _ = mimetypes.guess_type(p)
    headers = {"Content-Disposition": "inline"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{os.path.basename(p)}"'
    with open(p, "rb") as f:
        body = f.read()
    from fastapi.responses import Response

    return Response(content=body, media_type=mime or "application/octet-stream", headers=headers)


def sandbox_summary():
    try:
        total = 0
        count = 0
        for root, _dirs, files in os.walk(SANDBOX_DIR):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                    count += 1
                except OSError:
                    pass
        return {"dir": SANDBOX_DIR, "files": count, "bytes": total}
    except OSError:
        return {"dir": SANDBOX_DIR, "files": 0, "bytes": 0}

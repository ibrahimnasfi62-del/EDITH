"""Claude as the bar's AI brain (Anthropic Messages API, streamed). Used only when data\\anthropic_key.txt (or ANTHROPIC_API_KEY) holds a key
and local-only mode is off; any failure falls back to the local model. The key is never printed or logged."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MODEL = "claude-haiku-5-5"
VERSION = "2023-06-01"
LAST_ERROR = [""]


def _read(name):
    try:
        with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def key():
    k = os.environ.get("ANTHROPIC_API_KEY", "").strip() or _read("anthropic_key.txt")
    return k if k.startswith("sk-ant-") else ""


def model():
    return os.environ.get("VOICENOTCH_CLAUDE_MODEL", "").strip() or _read("claude_model.txt") or DEFAULT_MODEL


def _base():
    return os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")


def cli_path():
    """Claude Code's command line tool, which answers on your Claude subscription (no API key needed)."""
    p = shutil.which("claude")
    if not p:
        guess = os.path.join(os.path.expanduser("~"), ".local", "bin", "claude.exe")
        links = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "claude.exe")
        p = next((g for g in (guess, links) if os.path.isfile(g)), "")
    return p


def mode():
    """'api' (a key is in data\\anthropic_key.txt), 'cli' (your Claude subscription through Claude Code) or 'local'. data\\brain.txt = local turns Claude off."""
    if _read("brain.txt").lower() == "local":
        return "local"
    if key():
        return "api"
    return "cli" if cli_path() else "local"


def set_brain(value):
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    with open(os.path.join(HERE, "data", "brain.txt"), "w", encoding="utf-8") as f:
        f.write(value)


def available():
    if mode() == "local":
        return False
    try:
        import vo_web
        return not vo_web.local_only()
    except Exception:
        return True


def to_anthropic_tools(openai_tools):
    out = []
    for t in openai_tools:
        f = t["function"]
        out.append({"name": f["name"], "description": f["description"], "input_schema": f["parameters"]})
    return out


def _explain(exc):
    if isinstance(exc, urllib.error.HTTPError):
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            detail = ""
        if exc.code == 401:
            return "the API key was rejected (check data\\anthropic_key.txt)"
        if exc.code in (400, 402) and "credit" in detail.lower():
            return "the Anthropic account has no credit left"
        if exc.code == 404:
            return "the model name was not found (data\\claude_model.txt)"
        if exc.code == 429:
            return "rate limit reached, try again in a moment"
        return "HTTP %d %s" % (exc.code, detail[:80])
    return type(exc).__name__


def _cli_model():
    m = _read("claude_model.txt")
    return m if m and not m.startswith("claude-") else (m or "haiku")


def _media_type(b64):
    return "image/jpeg" if b64.startswith("/9j/") else "image/webp" if b64.startswith("UklGR") else "image/png"


def _cli_stream(system, messages, on_text=None, timeout=60, image=None):
    """Runs one lean, tool-less Claude Code call on your subscription and streams its text. No files, no commands, no plugins."""
    convo = ""
    for m in messages[:-1]:
        convo += ("User: " if m["role"] == "user" else "Assistant: ") + m["content"] + "\n"
    prompt = (("Conversation so far:\n" + convo + "\nNow the user says:\n") if convo else "") + messages[-1]["content"]
    if len(prompt) > 40000:
        timeout = max(timeout, 180)                     # a long file takes longer to read
    via_stdin = bool(image) or len(prompt) > 5000       # a picture, or a long conversation (Windows limits the command line to about 32,000 characters), goes in as a message on stdin
    long_system = ""
    if len(system) > 15000:                             # long instructions, such as web results or a whole recording, go in through a file for the same reason
        fd, long_system = tempfile.mkstemp(prefix="edith-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(system)
    cmd = [cli_path(), "-p"] + (["--input-format", "stream-json"] if via_stdin else [prompt]) + ["--model", _cli_model()] \
        + (["--system-prompt-file", long_system] if long_system else ["--system-prompt", system]) \
        + ["--effort", _read("claude_effort.txt") or "low", "--tools", "", "--no-session-persistence", "--output-format", "stream-json",
           "--include-partial-messages", "--verbose", "--disable-slash-commands", "--setting-sources", "", "--strict-mcp-config"]
    try:
        return _cli_run(cmd, prompt, on_text, timeout, image, via_stdin)
    finally:
        if long_system:
            os.remove(long_system)


def _cli_run(cmd, prompt, on_text, timeout, image, via_stdin):
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"       # no update checks and the like around every question: it starts and ends sooner
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE if via_stdin else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         cwd=tempfile.gettempdir(), env=env, creationflags=0x08000000)
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    if via_stdin:
        parts = ([{"type": "image", "source": {"type": "base64", "media_type": _media_type(image), "data": image}}] if image else []) + [{"type": "text", "text": prompt}]
        msg = {"type": "user", "message": {"role": "user", "content": parts}}
        try:
            p.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
            p.stdin.close()
        except OSError:
            pass
    text, err = "", ""
    try:
        for raw in p.stdout:
            try:
                d = json.loads(raw.decode("utf-8"))
            except ValueError:
                continue
            if d.get("type") == "stream_event":
                ev = d.get("event", {})
                if ev.get("type") == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                    piece = ev["delta"].get("text", "")
                    text += piece
                    if on_text:
                        on_text(piece)
            elif d.get("type") == "result" and d.get("is_error"):
                err = str(d.get("result") or "")
        p.wait(timeout=5)
    finally:
        timer.cancel()
        if p.poll() is None:
            p.kill()
    if err or not text.strip():
        low = err.lower()
        if "limit" in low or "usage" in low:
            why = "your Claude usage limit is reached"
        elif "login" in low or "auth" in low or "sign in" in low:
            why = "Claude Code isn't signed in (run claude once and log in)"
        else:
            why = (err or "no answer from Claude Code")[:80]
        LAST_ERROR[0] = why
        raise RuntimeError(why)
    LAST_ERROR[0] = ""
    return text.strip(), None


def see(system, question, image_b64, max_tokens=500, timeout=60):
    """Ask Claude about a picture (base64 PNG/JPEG). Returns the text; raises if Claude can't be used."""
    if mode() == "cli":
        return _cli_stream(system, [{"role": "user", "content": question}], None, timeout=max(timeout, 60), image=image_b64)[0]
    body = {"model": model(), "max_tokens": int(max_tokens), "system": system, "messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": _media_type(image_b64), "data": image_b64}},
        {"type": "text", "text": question}]}]}
    req = urllib.request.Request(_base() + "/v1/messages", data=json.dumps(body).encode("utf-8"),
                                 headers={"content-type": "application/json", "x-api-key": key(), "anthropic-version": VERSION})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as exc:
        LAST_ERROR[0] = _explain(exc)
        raise
    LAST_ERROR[0] = ""
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()


def stream(system, messages, max_tokens=700, on_text=None, tools=None, timeout=40):
    """Returns (text, tool_call or None). tool_call = {"name": ..., "input": {...}}. Raises on failure (LAST_ERROR says why).
    With an API key it calls the API; otherwise it uses Claude Code on your subscription (text only: tools go through a text protocol)."""
    if mode() == "cli":
        return _cli_stream(system, messages, on_text, timeout=max(timeout, 60))
    return _api_stream(system, messages, max_tokens, on_text, tools, timeout)


def _api_stream(system, messages, max_tokens=700, on_text=None, tools=None, timeout=40):
    body = {"model": model(), "max_tokens": int(max_tokens), "stream": True, "system": system, "messages": messages}
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(_base() + "/v1/messages", data=json.dumps(body).encode("utf-8"),
                                 headers={"content-type": "application/json", "x-api-key": key(), "anthropic-version": VERSION})
    text, tool, buf = "", None, ""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for raw in r:
                line = raw.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:].strip())
                except ValueError:
                    continue
                t = ev.get("type")
                if t == "content_block_start" and ev.get("content_block", {}).get("type") == "tool_use":
                    tool = {"name": ev["content_block"].get("name"), "input": {}}
                    buf = ""
                elif t == "content_block_delta":
                    d = ev.get("delta", {})
                    if d.get("type") == "text_delta":
                        piece = d.get("text", "")
                        text += piece
                        if on_text:
                            on_text(piece)
                    elif d.get("type") == "input_json_delta":
                        buf += d.get("partial_json", "")
                elif t == "content_block_stop" and tool is not None and buf:
                    try:
                        tool["input"] = json.loads(buf)
                    except ValueError:
                        pass
                    buf = ""
                elif t == "error":
                    raise RuntimeError(ev.get("error", {}).get("message", "stream error"))
    except Exception as exc:
        LAST_ERROR[0] = _explain(exc)
        raise
    LAST_ERROR[0] = ""
    return text.strip(), tool


def complete(system, user, max_tokens=300):
    """One short non-streamed-looking call: returns the text."""
    return stream(system, [{"role": "user", "content": user}], max_tokens=max_tokens)[0]

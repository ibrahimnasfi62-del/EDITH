"""Free mode: an AI that runs on this PC (Ollama), for people without a Claude plan. Used by EDITH and by its setup window."""
import ctypes
import json
import os
import shutil
import subprocess
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "http://127.0.0.1:11434"
SIZES = {"qwen3:4b-instruct": "2.5 GB", "qwen3:1.7b": "1.4 GB"}


def ram_gb():
    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in "abcdefg"]
    m = Memory(length=ctypes.sizeof(Memory))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.a / 2.0 ** 30


def pick():
    """The bigger model needs a PC with 12 GB of memory or more (Windows reports a little under what is fitted)."""
    return "qwen3:4b-instruct" if ram_gb() >= 11 else "qwen3:1.7b"


def thinks(name):
    """Ollama's plain qwen3:4b reasons before every answer and can't be told not to (the -instruct one answers straight away)."""
    return name in ("qwen3:4b", "qwen3:latest") or "thinking" in name


def model():
    """The model chosen at setup (data\\local_model.txt)."""
    try:
        with open(os.path.join(HERE, "data", "local_model.txt"), encoding="utf-8") as f:
            return f.read().strip() or "qwen3:4b"
    except OSError:
        return "qwen3:4b"


def exe():
    p = shutil.which("ollama")
    if not p:
        guess = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
        p = guess if os.path.isfile(guess) else ""
    return p


def models(timeout=3):
    """The models Ollama has, or None if it isn't running."""
    try:
        with urllib.request.urlopen(URL + "/api/tags", timeout=timeout) as r:
            return [m.get("name", "") for m in json.loads(r.read().decode("utf-8")).get("models", [])]
    except (OSError, ValueError):
        return None


def have(name):
    found = models()
    return bool(found) and (name in found or name + ":latest" in found)


def start(wait=12):
    """Start Ollama quietly if it is installed but not running. -> True when it answers."""
    if models(2) is not None:
        return True
    program = exe()
    if not program:
        return False
    try:
        subprocess.Popen([program, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
    except OSError:
        return False
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.5)
        if models(1) is not None:
            return True
    return False


def _post(path, body, timeout):
    return urllib.request.urlopen(urllib.request.Request(URL + path, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}), timeout=timeout)


def warm(name):
    """Load the model now, so the first question isn't the slow one."""
    try:
        with _post("/api/generate", {"model": name, "keep_alive": "30m"}, 180) as r:
            r.read()
        return True
    except OSError:
        return False


def pull(name, tell):
    """Download a model. `tell` gets 0..1 for the big file. Raises OSError if it did not finish."""
    with _post("/api/pull", {"model": name, "stream": True}, 120) as r:
        for line in r:
            try:
                step = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            if step.get("error"):
                raise OSError(step["error"])
            if step.get("total", 0) > 5e7:
                tell(step.get("completed", 0) / step["total"])
            if step.get("status") == "success":
                return
    raise OSError("the download stopped early")

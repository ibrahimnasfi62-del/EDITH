"""EDITH's setup window: your name, your language, your AI (Claude, or a free one on this PC). While you answer, it copies EDITH to your PC and gets its voice.
Only Python's own modules are used, because nothing else is installed yet.   pythonw welcome.py"""
import ctypes
import hashlib
import hmac
import http.server
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.abspath(os.environ.get("EDITH_SETUP_TARGET") or os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Programs", "EDITH"))
TEST = os.environ.get("EDITH_SETUP_TEST") == "1"          # a try-out: no shortcuts, no Windows settings
HIDE, OWN_WINDOW = 0x08000000, 0x00000010
PACKAGES = ["numpy==2.5.5", "faster-whisper==1.2.1", "ctranslate2==4.9.4", "onnxruntime==1.32.0", "kokoro-onnx==0.6.1", "av==19.1.0",
            "pillow==13.0.0", "pypdf==7.4.2", "tzdata==2026.6"]
CLAUDE_HELP = "https://code.claude.com/docs/en/setup"
OLLAMA_HELP = "https://ollama.com/download"
EDGE = [os.path.join(os.environ.get(v, ""), "Microsoft", "Edge", "Application", "msedge.exe") for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]


class Stop(Exception):
    """A problem with words the person can act on."""


class Job:
    """Copies EDITH and fetches its voice in the background."""
    def __init__(self):
        self.lock = threading.Lock()
        self.now = {"phase": "waiting", "percent": 0, "error": ""}
        self.busy = False

    def show(self, phase, percent, error=""):
        with self.lock:
            self.now = {"phase": phase, "percent": max(0, min(100, int(percent))), "error": error}

    def start(self):
        with self.lock:
            if self.busy or self.now["phase"] == "done":
                return
            self.busy = True
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            self.show("files", 0)
            copy_app(lambda p: self.show("files", p * .04))
            self.show("parts", 4)
            get_packages(lambda p: self.show("parts", 4 + p * .20))
            get_models(lambda p: self.show("voice", 24 + p * .75))
            self.show("done", 100)
        except Stop as exc:
            self.show("stopped", self.now["percent"], str(exc))
        except Exception as exc:
            note("setup failed: %r" % (exc,))
            self.show("stopped", self.now["percent"], "Something went wrong. Press Try again.")
        finally:
            self.busy = False


def note(text):
    try:
        os.makedirs(os.path.join(TARGET, "data"), exist_ok=True)
        with open(os.path.join(TARGET, "data", "setup.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + text + "\n")
    except OSError:
        pass


def copy_app(tell):
    os.makedirs(TARGET, exist_ok=True)
    with open(os.path.join(TARGET, "edith-install.json"), "w", encoding="utf-8") as f:      # uninstall.py only ever deletes a folder that has this
        json.dump({"app": "EDITH"}, f)
    if os.path.normcase(HERE) == os.path.normcase(TARGET):
        return
    todo = []
    for base, dirs, names in os.walk(HERE):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not (base == HERE and d in ("data", "libs", "models"))]
        todo += [os.path.join(base, n) for n in names]
    need = 1.6e9
    if shutil.disk_usage(TARGET).free < need:
        raise Stop("EDITH needs about 1.6 GB of free space. Free some up, then press Try again.")
    for i, path in enumerate(todo):
        out = os.path.join(TARGET, os.path.relpath(path, HERE))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        try:
            shutil.copy2(path, out)
        except PermissionError:
            raise Stop("EDITH is open. Quit it, then press Try again.")
        if i % 20 == 0:
            tell(100 * i / len(todo))


def get_packages(tell):
    libs = os.path.join(TARGET, "libs")
    mark = os.path.join(libs, "ready.txt")
    want = "\n".join(PACKAGES)
    try:
        if open(mark, encoding="utf-8").read() == want:
            return
    except OSError:
        pass
    wheel = next((os.path.join(TARGET, "python", n) for n in os.listdir(os.path.join(TARGET, "python")) if n.startswith("pip-")), None)
    if not wheel:
        raise Stop("A part of EDITH is missing. Download it again.")
    env = dict(os.environ, PYTHONPATH=wheel, PYTHONNOUSERSITE="1", PIP_CONFIG_FILE="nul", PYTHONUTF8="1")
    run = subprocess.Popen([os.path.join(TARGET, "python", "python.exe"), "-u", "-m", "pip", "install", "--target", libs, "--upgrade", "--only-binary=:all:",
                            "--disable-pip-version-check", "--no-input", "--progress-bar", "raw"] + PACKAGES,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=HIDE, env=env)
    KIDS.append(run)
    done, last, tail, lines = 0, 0, [], 0
    for line in run.stdout:
        m = re.match(r"Progress (\d+) of (\d+)", line)
        if m:
            got, size = int(m[1]), int(m[2])
            if got < last:
                done += last
            last = got
            tell(max(min(20, lines / 5), min(92, 100 * (done + got) / 125e6)))
        else:
            tail, lines = (tail + [line.strip()])[-12:], lines + 1
            tell(max(min(20, lines / 5), min(92, 100 * (done + last) / 125e6)))
            if line.startswith("Installing collected"):
                tell(94)
    if run.wait():
        note("pip: " + " | ".join(tail))
        raise Stop("The download stopped. Check your internet, then press Try again.")
    with open(mark, "w", encoding="utf-8") as f:
        f.write(want)


def get_models(tell):
    with open(os.path.join(HERE, "models.json"), encoding="utf-8") as f:
        models = json.load(f)
    total, before = sum(m["size"] for m in models), 0
    for m in models:
        path = os.path.join(TARGET, *m["path"].split("/"))
        if not (os.path.isfile(path) and os.path.getsize(path) == m["size"]):
            fetch(m, path, lambda got: tell(100 * (before + got) / total))
        before += m["size"]
        tell(100 * before / total)


def fetch(m, path, tell):
    """Carries on where a stopped download left off, and only keeps a file that is exactly the one expected."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = path + ".part"
    have = os.path.getsize(part) if os.path.isfile(part) else 0
    if have >= m["size"]:
        have = 0
    try:
        ask = urllib.request.Request(m["url"], headers={"User-Agent": "EDITH-setup", **({"Range": "bytes=%d-" % have} if have else {})})
        with urllib.request.urlopen(ask, timeout=45) as r:
            if have and r.status != 206:
                have = 0
            with open(part, "ab" if have else "wb") as f:
                while True:
                    block = r.read(1 << 19)
                    if not block:
                        break
                    f.write(block)
                    have += len(block)
                    tell(have)
    except OSError as exc:
        note("%s: %r" % (m["path"], exc))
        raise Stop("The download stopped. Check your internet, then press Try again.")
    if have < m["size"]:
        raise Stop("The download stopped early. Press Try again to carry on.")
    h = hashlib.sha256()
    with open(part, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != m["sha256"]:
        os.remove(part)
        raise Stop("A file arrived damaged. Press Try again.")
    os.replace(part, path)


# ---------------------------------------------------------------- Claude ---
def claude_exe():
    home = os.path.expanduser("~")
    for p in (shutil.which("claude"), os.path.join(home, ".local", "bin", "claude.exe"),
              os.path.join(os.environ.get("LOCALAPPDATA", home), "Microsoft", "WinGet", "Links", "claude.exe")):
        if p and os.path.isfile(p):
            return p
    return ""


def claude_state():
    """missing | out | in | unknown. The email and account details Claude Code reports are never kept or shown."""
    exe = claude_exe()
    if not exe:
        return "missing"
    try:
        r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, encoding="utf-8", timeout=20, creationflags=HIDE, stdin=subprocess.DEVNULL)
        return "in" if json.loads(r.stdout).get("loggedIn") is True else "out"
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return "unknown"


class Claude:
    def __init__(self):
        self.state, self.doing, self.proc = "checking", "", None
        threading.Thread(target=self.watch, daemon=True).start()

    def watch(self):
        while True:
            self.state = claude_state()
            if self.proc is not None and self.proc.poll() is not None:
                self.proc, self.doing = None, ""
            if self.state == "in":
                self.doing = ""
            time.sleep(2 if self.doing else 6)

    def install(self):
        """Claude Code's own winget package, in its own window so you can see it. No winget: its help page."""
        winget = shutil.which("winget")
        if not winget:
            os.startfile(CLAUDE_HELP)
        elif not self.doing:
            self.proc = subprocess.Popen([winget, "install", "--id", "Anthropic.ClaudeCode", "--exact", "--source", "winget"], creationflags=OWN_WINDOW)
            self.doing = "installing"

    def sign_in(self):
        """Claude Code opens Anthropic's own page in your browser. EDITH never sees the password."""
        exe = claude_exe()
        if exe and not self.doing:
            self.proc = subprocess.Popen([exe, "auth", "login"], creationflags=OWN_WINDOW)
            self.doing = "signing"


# ---------------------------------------------------------------- free mode ---
def local_helper():
    sys.path.insert(0, HERE)
    import vo_local
    return vo_local


class Free:
    """The free AI: Ollama runs it on this PC. Nothing is installed or downloaded until you press the button."""
    def __init__(self):
        self.model = local_helper().pick()
        self.have_ollama = self.ready = self.wanted = False
        self.doing, self.percent, self.error, self.proc = "", 0, "", None
        threading.Thread(target=self.watch, daemon=True).start()

    def watch(self):
        ai = local_helper()
        while True:
            try:
                self.have_ollama = bool(ai.exe()) or ai.models(1) is not None
                if self.proc is not None and self.proc.poll() is not None:
                    self.proc, self.doing = None, ""
                if self.have_ollama and self.doing != "downloading":
                    if self.wanted:                                  # only start it for someone who picked the free AI
                        ai.start()
                    self.ready = ai.have(self.model)
            except Exception as exc:
                note("free mode: %r" % (exc,))
            time.sleep(2 if self.doing else 5)

    def install(self):
        """Ollama's own winget package, in its own window. No winget: its download page."""
        winget = shutil.which("winget")
        if not winget:
            os.startfile(OLLAMA_HELP)
        elif not self.doing:
            self.proc = subprocess.Popen([winget, "install", "--id", "Ollama.Ollama", "--exact", "--source", "winget"], creationflags=OWN_WINDOW)
            self.doing = "installing"

    def download(self):
        if not self.doing and self.have_ollama:
            self.doing, self.error, self.percent = "downloading", "", 0
            threading.Thread(target=self._download, daemon=True).start()

    def _download(self):
        ai = local_helper()
        try:
            if shutil.disk_usage(os.path.expanduser("~")).free < 5e9:
                raise Stop("The AI needs about 5 GB of free space. Free some up, then press Download.")
            if not ai.start():
                raise Stop("Ollama isn't running. Open it, then press Download.")
            ai.pull(self.model, lambda part: setattr(self, "percent", int(part * 100)))
            self.ready = True
        except Stop as exc:
            self.error = str(exc)
        except Exception as exc:
            note("free model: %r" % (exc,))
            self.error = "The download stopped. Check your internet, then press Download to carry on."
        finally:
            self.doing = ""

    def state(self):
        return {"ollama": self.have_ollama, "ready": self.ready, "doing": self.doing, "percent": self.percent, "error": self.error,
                "size": local_helper().SIZES.get(self.model, "")}


# ---------------------------------------------------------------- finish ---
def save_choices(name, language, brain="claude"):
    sys.path.insert(0, HERE)
    os.makedirs(os.path.join(TARGET, "data"), exist_ok=True)
    with open(os.path.join(TARGET, "data", "brain.txt"), "w", encoding="utf-8") as f:
        f.write("local" if brain == "free" else "auto")
    if brain == "free":
        with open(os.path.join(TARGET, "data", "local_model.txt"), "w", encoding="utf-8") as f:
            f.write(FREE.model)
    import vo_store
    import vo_user
    vo_user.PATH = os.path.join(TARGET, "data", "user.json")
    vo_user.update_profile({"name": name})
    vo_store.Store(os.path.join(TARGET, "data")).update_settings({"speechLanguage": language})


def languages():
    sys.path.insert(0, HERE)
    import vo_lang
    return vo_lang.options()


def add_to_windows(at_start):
    """Start menu, start with Windows (if ticked), and an entry under Settings > Apps so it can be removed."""
    import winreg
    pyw, icon = os.path.join(TARGET, "python", "pythonw.exe"), os.path.join(TARGET, "orb", "tray.ico")
    script = ("$s=(New-Object -ComObject WScript.Shell);"
              "function Add-Link($f){$l=$s.CreateShortcut((Join-Path ([Environment]::GetFolderPath($f)) 'EDITH.lnk'));$l.TargetPath=$env:E_PY;"
              "$l.Arguments='\"'+$env:E_MAIN+'\"';$l.WorkingDirectory=$env:E_DIR;$l.IconLocation=$env:E_ICON;$l.Description='EDITH';$l.Save()};"
              "Add-Link 'Programs'; $u=Join-Path ([Environment]::GetFolderPath('Startup')) 'EDITH.lnk';"
              "if($env:E_BOOT -eq '1'){Add-Link 'Startup'}elseif(Test-Path $u){Remove-Item $u}")
    env = dict(os.environ, E_PY=pyw, E_MAIN=os.path.join(TARGET, "main.py"), E_DIR=TARGET, E_ICON=icon, E_BOOT="1" if at_start else "0")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env, creationflags=HIDE, timeout=40, check=True)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\EDITH") as k:
        for name, value in (("DisplayName", "EDITH"), ("DisplayIcon", icon), ("InstallLocation", TARGET),
                            ("UninstallString", '"%s" "%s"' % (pyw, os.path.join(TARGET, "uninstall.py")))):
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        for name in ("NoModify", "NoRepair"):
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, 1)


def finish(at_start):
    if TEST:
        note("would add to Windows, start with Windows: %s" % at_start)
        return
    add_to_windows(at_start)
    subprocess.Popen([os.path.join(TARGET, "python", "pythonw.exe"), os.path.join(TARGET, "main.py")], cwd=TARGET, creationflags=0x00000008)


# ---------------------------------------------------------------- window ---
KIDS, JOB, KEY, PAGES = [], Job(), secrets.token_urlsafe(24), {"/": ("setup.html", "text/html"), "/setup.css": ("setup.css", "text/css"), "/setup.js": ("setup.js", "text/javascript")}
CLAUDE, FREE, WINDOW = None, None, [None]


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, data, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def mine(self):
        """Only this window may talk to setup: right address, and the key it was opened with."""
        return self.headers.get("Host") == "127.0.0.1:%d" % self.server.server_port and hmac.compare_digest(self.headers.get("X-Key", ""), KEY)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in PAGES:
            name, kind = PAGES[path]
            with open(os.path.join(HERE, "setup", name), "rb") as f:
                return self.reply(200, f.read(), kind)
        if not self.mine():
            return self.reply(403, b"{}")
        if path == "/api/state":
            return self.send({"job": JOB.now, "claude": CLAUDE.state, "doing": CLAUDE.doing, "free": FREE.state()})
        if path == "/api/languages":
            return self.send(languages())
        self.reply(404, b"{}")

    def send(self, value):
        self.reply(200, json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if not self.mine() or size > 4096:
            return self.reply(403, b"{}")
        try:
            body = json.loads(self.rfile.read(size) or b"{}")
            if self.path == "/api/begin":
                JOB.start()
            elif self.path == "/api/claude/install":
                CLAUDE.install()
            elif self.path == "/api/claude/signin":
                CLAUDE.sign_in()
            elif self.path == "/api/free/want":
                FREE.wanted = True
            elif self.path == "/api/free/install":
                FREE.install()
            elif self.path == "/api/free/model":
                FREE.download()
            elif self.path == "/api/finish":
                brain = "free" if body.get("brain") == "free" else "claude"
                if JOB.now["phase"] != "done" or (brain == "free" and not FREE.ready):
                    return self.reply(409, b"{}")
                save_choices(str(body.get("name", "")), str(body.get("language", "en")), brain)
                finish(bool(body.get("startWithWindows")))
                threading.Timer(.8, close_window).start()
            else:
                return self.reply(404, b"{}")
            self.send({"ok": True})
        except Exception as exc:
            note("%s: %r" % (self.path, exc))
            self.reply(500, b"{}")


def close_window():
    if WINDOW[0]:
        WINDOW[0].terminate()


def main():
    global CLAUDE, FREE
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\EDITHSetup")
    if ctypes.windll.kernel32.GetLastError() == 183:
        return 0
    CLAUDE, FREE = Claude(), Free()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("EDITH_SETUP_PORT", "0")) if TEST else 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/#%s" % (server.server_port, KEY)
    if TEST:                                             # the test drives its own window
        print(url, flush=True)
        sys.stdin.read()
        return 0
    edge = next((p for p in EDGE if os.path.isfile(p)), None)
    if not edge:
        ctypes.windll.user32.MessageBoxW(None, "EDITH needs Microsoft Edge for its windows. Install Edge, then try again.", "EDITH", 0x40)
        return 1
    profile = os.path.join(os.environ.get("TEMP", TARGET), "edith-setup-window")
    WINDOW[0] = subprocess.Popen([edge, "--app=" + url, "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check",
                                  "--window-size=920,700", "--disable-sync", "--disable-features=Translate,msEdgeSidebar"])
    WINDOW[0].wait()                                     # closing the window stops setup; opening it again carries on
    for p in KIDS:
        if p.poll() is None:
            p.terminate()
    shutil.rmtree(profile, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

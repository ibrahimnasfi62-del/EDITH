"""The 3D viewer: a small page on this PC only, opened in the stretched-out bar. Turn the model with the mouse or with your hand."""
import atexit
import ctypes
import glob
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import numpy as np

import vo_status
import vo_stepsplit
import vo_win as w

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "viewer")
EXTS = (".step", ".stp", ".iges", ".igs", ".stl", ".obj", ".3mf", ".blend")
_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".wasm": "application/wasm", ".task": "application/octet-stream"}
_CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "media-src 'self' blob:; worker-src 'self' blob:; connect-src 'self'")          # nothing can be sent anywhere else
_EDGE = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")

_SERVER = [None]                                             # (server, secret)
_JOBS = {}                                                   # id -> model being built or already built, newest last
_SHOWN = [0, False, 0]                                       # the model on show, whether the view is open, how often that has changed
_NEWS = threading.Condition()
_LOCK = threading.RLock()


# The STEP reader builds its functions from text, so its own background script (and nothing else) may do that.
_WORKER_CSP = "default-src 'none'; script-src 'self' 'wasm-unsafe-eval' 'unsafe-eval'; connect-src 'self'"


def can_show(path):
    return os.path.splitext(path or "")[1].lower() in EXTS


# -- turning other formats into triangles -------------------------------------------
def _write_stl(tri, path):
    rows = np.zeros(len(tri), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rows["v"] = tri
    with open(path, "wb") as f:
        f.write(bytes(80) + struct.pack("<I", len(tri)) + rows.tobytes())


def _matrix(text):
    """A 3MF transform: 12 numbers, rows of a 4x3 matrix."""
    m = np.identity(4)
    if text:
        m[:, :3] = np.array(text.split(), float).reshape(4, 3)
    return m


def threemf_triangles(path):
    """Every part of a 3MF, placed where the file says."""
    local = lambda el: el.tag.rsplit("}", 1)[-1]
    objects, items = {}, []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.lower().endswith(".model"):
                continue
            key = "/" + name.lstrip("/")
            for el in ET.fromstring(z.read(name)).iter():
                if local(el) == "object":
                    pts = np.array([[v.get("x"), v.get("y"), v.get("z")] for v in el.iter() if local(v) == "vertex"], float)
                    idx = np.array([[t.get("v1"), t.get("v2"), t.get("v3")] for t in el.iter() if local(t) == "triangle"], int)
                    parts = [(c.get("objectid"), _matrix(c.get("transform")), next((v for k, v in c.attrib.items() if k.endswith("}path")), None))
                             for c in el.iter() if local(c) == "component"]
                    objects[(key, el.get("id"))] = (pts, idx, parts)
                elif local(el) == "item":
                    items.append((key, el.get("objectid"), _matrix(el.get("transform"))))
    out = []

    def place(key, oid, m, depth=0):
        if (key, oid) not in objects or depth > 8:
            return
        pts, idx, parts = objects[(key, oid)]
        if len(idx):
            moved = pts @ m[:3, :3] + m[3, :3]
            out.append(moved[idx])
        for child, cm, other in parts:
            place(other or key, child, cm @ m, depth + 1)

    for key, oid, m in items:
        place(key, oid, m)
    if not out:                                              # no build list: show every mesh as it is
        out = [pts[idx] for pts, idx, _ in objects.values() if len(idx)]
    if not out:
        raise ValueError("That 3MF file has no model in it.")
    return np.concatenate(out)


def _blender():
    found = sorted(glob.glob(r"C:\Program Files\Blender Foundation\*\blender.exe"))
    return found[-1] if found else None


def _from_blend(path, out):
    exe = _blender()
    if not exe:
        raise ValueError("Blender files need Blender installed. Export it as STL or STEP instead.")
    # --disable-autoexec: scripts stored inside the file are not run
    subprocess.run([exe, "--background", "--disable-autoexec", path, "--python-expr",
                    "import bpy; bpy.ops.wm.stl_export(filepath=%r)" % out], capture_output=True, timeout=240, creationflags=0x08000000)
    if not os.path.isfile(out) or os.path.getsize(out) <= 84:
        raise ValueError("Blender couldn't export a mesh from that file.")


def _check(path):
    ext = os.path.splitext(path)[1].lower()
    if not os.path.isfile(path):
        raise ValueError("I can't find that file any more.")
    if ext not in EXTS:
        raise ValueError("I can show STEP, IGES, STL, OBJ, 3MF and Blender files in 3D.")
    if os.path.getsize(path) > 600_000_000:
        raise ValueError("That model is too big to show (over 600 MB).")
    if ext == ".blend" and not _blender():
        raise ValueError("Blender files need Blender installed. Export it as STL or STEP instead.")
    return ext


@vo_status.doing("Preparing 3D")
def prepare(path, folder):
    """(files to build the shape from, their kind). A big STEP file comes back as several smaller ones, written into folder."""
    ext = _check(path)
    if ext in (".3mf", ".blend"):
        out = os.path.join(folder, "model.stl")
        if ext == ".3mf":
            _write_stl(threemf_triangles(path), out)
        else:
            _from_blend(path, out)
        return [out], "stl"
    if ext in (".step", ".stp") and os.path.getsize(path) > 12_000_000:
        try:
            return vo_stepsplit.split(path, folder), "step"
        except (ValueError, IndexError, MemoryError):
            pass                                             # an unusual file: let the page try it whole
    return [path], {".stp": "step", ".igs": "iges"}.get(ext, ext[1:])


def _weather_icon(label):
    """The weather card's own icon for "Partly cloudy", as a picture file."""
    import vo_gfx
    import vo_wicons
    kind = vo_wicons.kind_for(unquote(label)[:40])
    path = os.path.join(tempfile.gettempdir(), "edith-icon-%s-%d.png" % (kind, os.getpid()))
    with _LOCK:
        if not os.path.exists(path):
            c = vo_gfx.Canvas(256, 256, 1.0)
            c.clear()
            vo_wicons.draw(c, 128, 128, 200, kind)
            c.save_png(path)
            c.close()
            atexit.register(lambda: os.path.exists(path) and os.remove(path))
    return path


# -- the page --------------------------------------------------------------------------
class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="text/plain", length=None, csp=_CSP):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body) if length is None else length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, d):
        self._send(200, json.dumps(d).encode(), "application/json")

    def _file(self, path):
        try:
            with open(path or "", "rb") as f:
                self._send(200, ctype="application/octet-stream", length=os.fstat(f.fileno()).st_size)
                shutil.copyfileobj(f, self.wfile, 1 << 20)
        except OSError:
            self._send(404)

    def _name(self):
        """What is asked for, or None for anyone who isn't our own window."""
        secret = _SERVER[0][1]
        host = (self.headers.get("Host") or "").split(":")[0]
        parts = urlparse(self.path).path.lstrip("/").split("/", 1)
        if host != "127.0.0.1" or len(parts) != 2 or not secrets.compare_digest(parts[0].encode(), secret.encode()):
            return None
        return parts[1] or "index.html"

    def do_POST(self):
        """A finished piece of the shape. An empty one means that piece couldn't be built."""
        name = self._name() or ""
        if name == "close":
            self._send(200)
            return close()
        m = re.fullmatch(r"board/(pause|play|go|all)(?:/(\d{1,2}))?", name)
        if m and BOARD[0]:                                   # the buttons under the drawing
            self._send(200)
            return BOARD[0].order(m.group(1), int(m.group(2) or 0))
        m = re.fullmatch(r"motion/(\d{1,9})", name)
        if m:
            return self._motion(int(m.group(1)))
        m = re.fullmatch(r"stress/(\d{1,9})/(\d{1,4})/(\d{1,5})", name)
        if m:
            return self._stress(*map(int, m.groups()))
        if name in ("board/save", "board/picture") or name.startswith("screen/"):
            return self._pressed(name)
        m = re.fullmatch(r"mesh/(\d{1,9})/(\d{1,4})", name)
        job = _JOBS.get(int(m.group(1))) if m else None
        left = int(self.headers.get("Content-Length") or 0)
        if not job or int(m.group(2)) >= len(job.files) or left > 2_000_000_000:
            self.close_connection = True
            return self._send(403)
        i, out = int(m.group(2)), None
        try:
            if left:
                out = os.path.join(job.folder, "%d.mesh" % i)
                with open(out + ".new%d" % threading.get_ident(), "wb") as f:
                    while left:
                        chunk = self.rfile.read(min(left, 1 << 20))
                        if not chunk:
                            raise OSError("cut off")
                        f.write(chunk)
                        left -= len(chunk)
                os.replace(f.name, out)
        except OSError:
            self.close_connection = True
            return self._send(404)
        self._send(200)
        job.finish(i, out)

    def _motion(self, jid):
        job, size = _JOBS.get(jid), int(self.headers.get("Content-Length") or 0)
        if not job or size > 500_000:
            self.close_connection = True
            return self._send(403)
        try:
            keep_motions(job.path, json.loads(self.rfile.read(size)))
        except (ValueError, KeyError, TypeError, OverflowError, OSError):
            return self._send(404)
        self._send(200)

    def _stress(self, jid, piece, k):
        """The stress test of one part: the page says which faces are held and pushed."""
        job, size = _JOBS.get(jid), int(self.headers.get("Content-Length") or 0)
        if not job or not job.built.get(piece) or size > 30_000_000:
            self.close_connection = True
            return self._send(403)
        try:
            d = json.loads(self.rfile.read(size))
            body = stress_test(job.folder, job.built[piece], k, d["held"], d["pushed"], d["way"], d["infill"], d["walls"])
        except (ValueError, KeyError, TypeError, IndexError, OSError, subprocess.SubprocessError) as exc:
            (HOST[0] or (None, print))[1]("stress test didn't work: %s" % type(exc).__name__)
            return self._send(404)
        self._send(200, body, "application/octet-stream")

    def _pressed(self, name):
        """A button on the whiteboard's frame or on one of the everyday screens (vo_screens.py)."""
        import vo_screens
        board, size = BOARD[0], int(self.headers.get("Content-Length") or 0)
        if not board or size > {"board/picture": 20_000_000, "screen/hold": 8_000_000}.get(name, 20_000):
            self.close_connection = True
            return self._send(403)
        body = self.rfile.read(size)
        try:
            if name == "board/save":
                vo_screens.keep(board)
            elif name == "board/picture":
                vo_screens.picture(board, body)
            elif hasattr(board, "act"):
                d = json.loads(body or b"{}")
                board.act(name[7:], d if isinstance(d, dict) else {})
        except (ValueError, OSError) as exc:
            (HOST[0] or (None, print))[1]("%s didn't work: %s" % (name, exc))
            return self._send(404)
        self._send(200)

    def _picture(self, name):
        """A picture on the screen: one of the board's own, or a weather icon."""
        m = re.fullmatch(r"pic/(\d{1,9})/(\d{1,3})", name)
        if m:
            pics = getattr(BOARD[0], "pics", []) if BOARD[0] and BOARD[0].id == int(m.group(1)) else []
            path = pics[int(m.group(2))] if int(m.group(2)) < len(pics) else ""
        else:
            path = _weather_icon(name[5:])
        try:
            with open(path, "rb") as f:
                body = f.read()
            self._send(200, body, "image/png" if body.startswith(b"\x89PNG") else "image/jpeg")
        except OSError:
            self._send(404)

    def _events(self):
        """Tells the page at once when there is another model to show, or the view opens or closes."""
        self.send_response(200)
        for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")):
            self.send_header(k, v)
        self.end_headers()
        seen = -1
        try:
            while True:
                with _NEWS:
                    if seen == _SHOWN[2]:
                        _NEWS.wait(15)
                    seen, line = _SHOWN[2], json.dumps({"id": _SHOWN[0], "open": _SHOWN[1], "board": BOARD[0] and BOARD[0].brief()})
                self.wfile.write(("data: %s\n\n" % line).encode())
        except OSError:
            pass                                             # the page has gone

    def do_GET(self):
        name = self._name()
        if name is None:
            return self._send(403)
        if name == "current":
            return self._json({"id": _SHOWN[0], "open": _SHOWN[1]})
        if name == "events":
            return self._events()
        if name.startswith("board/"):
            return self._json(BOARD[0].info()) if BOARD[0] and name == "board/%d" % BOARD[0].id else self._send(404)
        m = re.fullmatch(r"(pmesh|thin)/(\d{1,9})/(\d{1,6})", name)
        if m:                                                # the part itself, as it lies on the plate, and its thin places (vo_print.py)
            body = getattr(BOARD[0], m.group(1))(int(m.group(3))) if BOARD[0] and BOARD[0].id == int(m.group(2)) and hasattr(BOARD[0], m.group(1)) else None
            return self._send(200, body, "application/octet-stream") if body else self._send(404)
        m = re.fullmatch(r"layers/(\d{1,9})/(\d{1,6})", name)
        if m:                                                # a sliced print, to look at (vo_print.py)
            body = BOARD[0].layers(int(m.group(2))) if BOARD[0] and BOARD[0].id == int(m.group(1)) and hasattr(BOARD[0], "layers") else None
            return self._send(200, body, "application/octet-stream") if body else self._send(404)
        if name.startswith(("pic/", "icon/")):
            return self._picture(name)
        m = re.fullmatch(r"motion/(\d{1,9})", name)
        if m:
            job = _JOBS.get(int(m.group(1)))
            return self._json(motions(job.path)) if job else self._send(404)
        m = re.fullmatch(r"(job|model|mesh)/(\d{1,9})(?:/(\d{1,4}))?", name)
        if m:
            job = _JOBS.get(int(m.group(2)))
            if not job:
                return self._send(404)
            if m.group(1) == "job":
                return self._json(job.info())
            i = int(m.group(3) or 0)
            return self._file(job.files[i] if m.group(1) == "model" and i < len(job.files) else job.built.get(i))
        full = os.path.realpath(os.path.join(ROOT, name))
        if full.startswith(os.path.realpath(ROOT) + os.sep) and os.path.isfile(full) and os.path.splitext(full)[1] in _TYPES:
            with open(full, "rb") as f:
                return self._send(200, f.read(), _TYPES[os.path.splitext(full)[1]], csp=_WORKER_CSP if name == "step-worker.js" else _CSP)
        self._send(404)


MOTIONS = os.path.join(HERE, "data", "motions.json")         # which parts of a model move, as set in the 3D view


def _all_motions():
    try:
        with open(MOTIONS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def motions(path):
    return _all_motions().get(os.path.normcase(path), [])


def keep_motions(path, moves):
    """Remember the moves for this file; only what the page is meant to send is kept."""
    clean = [{"parts": [int(i) for i in m["parts"]][:2000], "names": [str(n)[:120] for n in m["names"]][:2000], "kind": "turn" if m["kind"] == "turn" else "slide",
              "axis": int(m["axis"]) % 3, "amount": max(0.0, min(float(m["amount"]), 100000.0)), "sign": -1 if m["sign"] < 0 else 1,
              "opposite": bool(m["opposite"]), "pin": None if m["pin"] is None else int(m["pin"])} for m in moves[:20]]
    every = _all_motions()
    every.pop(os.path.normcase(path), None)
    if clean:
        every[os.path.normcase(path)] = clean
    os.makedirs(os.path.dirname(MOTIONS), exist_ok=True)
    with open(MOTIONS + ".new", "w", encoding="utf-8") as f:
        json.dump(every, f)
    os.replace(MOTIONS + ".new", MOTIONS)


_TESTING = [None]                                            # the stress test running now


def stress_run(folder, **job_data):
    """Hand one question to vo_stress.py and wait for its answer."""
    import numpy as np
    job, answer = os.path.join(folder, "stress-job.npz"), os.path.join(folder, "stress-%d.npz" % threading.get_ident())
    with _LOCK:
        if _TESTING[0]:
            _TESTING[0].kill()                               # only the newest question matters
        np.savez(job, **job_data)
        exe = sys.executable.replace("pythonw.exe", "python.exe")
        p = _TESTING[0] = subprocess.Popen([exe, os.path.join(HERE, "vo_stress.py"), job, answer], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           creationflags=0x08000000 | 0x4000)          # no window, and behind what you are doing
        _tie(p)
    try:
        p.wait(150)
    finally:
        p.kill()
    with np.load(answer) as got:
        out = {key: got[key] for key in got.files}
    os.remove(answer)
    return out


def stress_test(folder, mesh, k, held, pushed, way, infill=100, walls=2):
    """Run vo_stress.py on part k of a built piece. Returns [length of the note][note][positions][normals][movement][stress] for the page."""
    import numpy as np
    with open(mesh, "rb") as f:
        data = f.read()
    n = struct.unpack_from("<I", data)[0]
    note = json.loads(data[4:4 + n])
    total, parts = note["corners"], note["list"]
    if not 0 <= k < len(parts):
        raise ValueError("no such part")
    first, count = sum(p["corners"] for p in parts[:k]), parts[k]["corners"]
    take = lambda block: np.frombuffer(data, "<f4", count * 3, 4 + n + (block * total + first) * 12).reshape(-1, 3, 3).astype(float)
    faces = [np.unique(np.array(x, np.int64)) for x in (held, pushed)]
    way = np.array(way, float)
    infill, walls = min(100.0, max(0.0, float(infill))), min(12, max(1, int(walls)))
    if way.shape != (3,) or not np.isfinite(way).all() or not np.linalg.norm(way) or any(not len(x) or x[0] < 0 or x[-1] >= count // 3 for x in faces):
        raise ValueError("bad request")
    out = stress_run(folder, tri=take(0), normals=take(1), held=faces[0], pushed=faces[1], way=way, infill=infill, wall=walls * 0.42)       # 0.42 mm: one line of a 0.4 nozzle
    if "error" in out:
        head, blocks = {"error": str(out["error"])}, []
    else:
        head = {"corners": out["stress"].size, "peak": float(out["peak"]), "most": float(out["most"]), "where": out["where"].tolist(), "layers": out["layers"].tolist(), "mm": mesh_is_mm(folder)}
        blocks = [out[key].astype("<f4").tobytes() for key in ("pos", "nor", "move", "stress")]
    text = json.dumps(head).encode()
    text += b" " * (-len(text) % 4)
    return b"".join([struct.pack("<I", len(text)), text] + blocks)


def mesh_is_mm(folder):
    """STEP and IGES files say their units; STL and OBJ don't, and are taken as millimetres."""
    return any(j.folder == folder and j.kind in ("step", "iges") for j in list(_JOBS.values()))


class _Web(ThreadingHTTPServer):
    allow_reuse_address = False                              # on Windows, reuse would let two programs share one address
    request_queue_size = 32                                  # the page asks for a dozen files at once


def _forget_old(path):
    """Only when it's over a day old: anything newer may still be on show in another window."""
    try:
        if time.time() - os.path.getmtime(path) > 86400:
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    except OSError:
        pass


def url():
    if not _SERVER[0]:
        for old in glob.glob(os.path.join(tempfile.gettempdir(), "edith3d_*")):      # pieces left behind by an earlier run
            _forget_old(old)
        try:                                                 # the same address every time, so Edge remembers that the camera is allowed
            httpd = _Web(("127.0.0.1", 47811), _Handler)
        except OSError:
            httpd = _Web(("127.0.0.1", 0), _Handler)
        httpd.daemon_threads = True
        _SERVER[0] = (httpd, secrets.token_urlsafe(18))
        threading.Thread(target=httpd.serve_forever, name="viewer", daemon=True).start()
    httpd, secret = _SERVER[0]
    return "http://127.0.0.1:%d/%s/" % (httpd.server_address[1], secret)


def _edge():
    return next((e for e in _EDGE if os.path.isfile(e)), None)


def _workers():
    """How many pieces to build at once: about one for each free 700 MB, four at most."""
    class Mem(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e")]
    m = Mem(size=ctypes.sizeof(Mem))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return max(1, min(4, int(m.free / 700e6)))


_TIED = [None]


def _tie(process):
    """Windows ends this process when EDITH ends, however that happens (a job object that kills what is in it when its owner is gone)."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = ctypes.c_void_p
    if not _TIED[0]:
        _TIED[0] = k.CreateJobObjectW(None, None)
        limits = bytearray(144)                              # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on 64-bit Windows
        struct.pack_into("<I", limits, 16, 0x2000)           # LimitFlags = KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(ctypes.c_void_p(_TIED[0]), 9, (ctypes.c_char * 144).from_buffer(limits), 144)
    return bool(k.AssignProcessToJobObject(ctypes.c_void_p(_TIED[0]), ctypes.c_void_p(int(process._handle))))


class _Job:
    """One model. Its shape is built by a hidden browser page, so it can start before anyone presses View in 3D."""

    def __init__(self, jid, key, path):
        self.id, self.key, self.path, self.name = jid, key, path, os.path.basename(path)
        self.folder = tempfile.mkdtemp(prefix="edith3d_")
        self.files, self.kind, self.error, self.built, self.builder = [], "", "", {}, None
        self.started = time.monotonic()
        threading.Thread(target=self._work, name="viewer-build", daemon=True).start()

    def _work(self):
        try:
            files, self.kind = prepare(self.path, self.folder)
            with _LOCK:
                if self.id not in _JOBS:
                    return
                self.files = files
                if _edge():
                    self.builder = subprocess.Popen(
                        [_edge(), "--headless=new", "--edge-skip-compat-layer-relaunch", "--disable-gpu", "--no-first-run", "--disable-sync", "--disable-extensions", "--disable-features=Translate",
                         "--user-data-dir=" + os.path.join(self.folder, "browser"), url() + "builder.html#%d-%d" % (self.id, _workers())],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
                    _tie(self.builder)
        except ValueError as exc:
            self.error = str(exc)
        except Exception as exc:
            self.error = "I couldn't open that model (%s)." % type(exc).__name__

    def finish(self, i, out):
        self.built[i] = out
        if len(self.built) >= len(self.files):
            self.stop()

    def stop(self):
        with _LOCK:
            p, self.builder = self.builder, None
        if p:
            p.kill()

    def info(self):
        alive = bool(self.builder and self.builder.poll() is None and time.monotonic() - self.started < 600)
        return {"id": self.id, "name": self.name, "kind": self.kind, "pieces": len(self.files), "error": self.error, "building": alive,
                "built": sorted(i for i, p in self.built.items() if p), "failed": sorted(i for i, p in self.built.items() if not p)}

    def drop(self):
        self.stop()
        for _ in range(5):                                   # the hidden browser takes a moment to let go of its files
            shutil.rmtree(self.folder, ignore_errors=True)
            if not os.path.isdir(self.folder):
                break
            time.sleep(0.5)


def start(path):
    """Begin building this model now, without showing it. The last three are kept, so opening one again is instant."""
    _check(path)
    st = os.stat(path)
    key = (os.path.normcase(os.path.abspath(path)), st.st_mtime_ns, st.st_size)
    with _LOCK:
        job = next((j for j in _JOBS.values() if j.key == key and not j.error), None)
        if job:
            _JOBS[job.id] = _JOBS.pop(job.id)                # newest last
        else:
            jid = int(time.time() * 10) % 10 ** 9            # a new number after every restart, so an open window notices
            while jid in _JOBS:
                jid += 1
            job = _JOBS[jid] = _Job(jid, key, path)
        for old in [j for j in list(_JOBS)[:-3] if j != _SHOWN[0]]:
            threading.Thread(target=_JOBS.pop(old).drop, daemon=True).start()
    return job


def prebuild(path):
    """start(), and get the page ready out of sight, for when it is only a head start: never raises."""
    try:
        start(path)
        if HOST[0] and _edge():
            stage().ready()
    except (ValueError, OSError):
        pass


@atexit.register
def _clean():
    for job in _JOBS.values():
        job.stop()
        shutil.rmtree(job.folder, ignore_errors=True)


def _launch(x, y, wide, high):
    """The page's window, for vo_stage to put inside the bar."""
    for hwnd in w.find_windows("3D View", "Chrome_WidgetWin_1"):         # one left from an EDITH that was stopped would swallow the new one
        w.user32.PostMessageW(hwnd, w.WM_CLOSE, 0, 0)
        time.sleep(0.4)
    p = subprocess.Popen([_edge(), "--app=" + url(), "--user-data-dir=" + os.path.join(HERE, "data", "viewer-profile"), "--no-first-run",
                          "--edge-skip-compat-layer-relaunch", "--no-default-browser-check", "--window-position=%d,%d" % (x, y),
                          "--window-size=%d,%d" % (wide, high), "--disable-features=Translate,msEdgeSidebar,CalculateNativeWinOcclusion", "--disable-sync"])
    _tie(p)
    return p


def _tell(open_=None):
    """Pass on to the page which model to show and whether it is on screen."""
    with _NEWS:
        if open_ is not None:
            _SHOWN[1] = open_
        _SHOWN[2] += 1
        _NEWS.notify_all()


_STAGE = [None]
BOARD = [None]                                               # the whiteboard on show in place of a model (vo_board.py)
HOST = [None]                                                # the bar and the log, once EDITH is running


def stage():
    if not _STAGE[0]:
        import vo_stage
        bar, log = HOST[0] or (None, lambda t: None)
        _STAGE[0] = vo_stage.Stage(_launch, _tell, log, bar)
    return _STAGE[0]


def owns(pid):
    """Is this the program showing the page? It counts as part of EDITH, not as another window."""
    p = _STAGE[0] and _STAGE[0].proc
    return bool(p and p.pid == pid)


def is_open():
    return bool(_STAGE[0] and _STAGE[0].wanted)


def close():
    if _STAGE[0]:
        _STAGE[0].close()


tell = _tell                                                 # for the whiteboard: it has something new to show


def show_board(board):
    """Stretch the bar out with the whiteboard in it. If it is open already, the new drawing takes over."""
    if not _edge():
        raise ValueError("I need Microsoft Edge to show the whiteboard.")
    url()
    BOARD[0] = board
    _tell()
    stage().open()


def show(path):
    """Stretch the bar out with this model in it. Raises ValueError with a sentence to say if it can't."""
    try:
        if not _edge():
            raise ValueError("I need Microsoft Edge to show the 3D view.")
        _SHOWN[0] = start(path).id
        BOARD[0] = None
        _tell()
        stage().open()
    except OSError as exc:
        raise ValueError("I couldn't open that model (%s)." % type(exc).__name__)


_ASK = re.compile(r"\b(?:in|as)\s+(?:a\s+)?3[\s-]?d\b|\b3[\s-]?d\s+(?:view|viewer|model|preview)\b|\bview\s+(?:the\s+|my\s+)?model\b", re.I)


def wants_3d(q):
    return bool(_ASK.search(q or ""))


def spoken_name(q):
    """The file name part of 'show me my bracket step file in 3D'."""
    t = re.sub(r"^\W*(?:(?:hey|ok|okay)[,\s]+)?(?:(?:can|could|will) you\s+|please\s+)?", "", (q or "").strip(), flags=re.I)
    t = re.sub(r"^(?:(?:open|show|view|see|display|preview|pull up|bring up|load)\s+(?:me\s+)?)", "", t, flags=re.I)
    t = _ASK.sub(" ", t)
    t = re.sub(r"\b(?:a|the)\s+3[\s-]?d\b|\b3[\s-]?d\b|^\s*(?:of|for)\s+|\b(?:please|for me|viewer|view)\b", " ", t, flags=re.I)
    return " ".join(t.split()).strip(" ?.!,")

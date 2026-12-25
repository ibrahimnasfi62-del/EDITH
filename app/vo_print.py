"""Getting a 3D file ready for the Bambu Lab printer: the best way to lay it, the settings for the material, and the finished layers to look at.
Bambu Studio does the slicing, out of sight, with Bambu's own profiles for the printer that is chosen in it. Printing itself is started by you, in Bambu Studio."""
import atexit
import glob
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import vo_screens
import vo_status

HERE = os.path.dirname(os.path.abspath(__file__))
READY = os.path.join(HERE, "data", "prints")                 # the finished jobs, for Bambu Studio to open
CONF = os.path.join(os.environ.get("APPDATA", ""), "BambuStudio", "BambuStudio.conf")
LAST = [None]                                                # the 3D file dropped on the bar or shown last
PLATES = {"1": "Cool Plate", "2": "Engineering Plate", "3": "High Temp Plate", "4": "Textured PEI Plate", "5": "Supertack Plate"}
PLATE_TEMP = {"Cool Plate": "cool_plate_temp", "Engineering Plate": "eng_plate_temp", "High Temp Plate": "hot_plate_temp", "Textured PEI Plate": "textured_plate_temp", "Supertack Plate": "supertack_plate_temp"}


def studio():
    p = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Bambu Studio", "bambu-studio.exe")
    return p if os.path.isfile(p) else None


def printable(path):
    import vo_viewer
    return vo_viewer.can_show(path) and not path.lower().endswith(".blend")


def button(path):
    """For the card about a 3D file."""
    return [("Print it", "print3d:" + path)] if studio() and printable(path) else []


def _profiles():
    return os.path.join(os.path.dirname(studio()), "resources", "profiles", "BBL")


# ================================================================== the printer and its settings ==
_FLAT = {}


def flat(kind, name):
    """One of Bambu's profiles with everything it builds on filled in."""
    if (kind, name) not in _FLAT:
        with open(os.path.join(_profiles(), kind, name + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        base = dict(flat(kind, d["inherits"])) if d.get("inherits") else {}
        for part in d.get("include", []):
            base.update({k: v for k, v in flat(kind, part).items() if k not in ("name", "type", "from", "setting_id", "instantiation")})
        base.update({k: v for k, v in d.items() if k not in ("include", "inherits")})
        _FLAT[(kind, name)] = base
    return dict(_FLAT[(kind, name)])


def chosen():
    """The printer, plate and material picked in Bambu Studio. Only these are read: the same file also holds the printer's access code."""
    try:
        with open(CONF, encoding="utf-8", errors="replace") as f:
            t = f.read()
        d = json.loads(t[:t.rfind("}") + 1])
        p = d.get("presets") or {}
        return {"machine": p.get("machine") or "", "filament": (p.get("filaments") or [""])[0], "plate": PLATES.get(str((d.get("app") or {}).get("curr_bed_type")), "Textured PEI Plate")}
    except (OSError, ValueError, AttributeError, IndexError):
        return {"machine": "", "filament": "", "plate": "Textured PEI Plate"}


class Printer:
    def __init__(self):
        c = chosen()
        if not os.path.isfile(os.path.join(_profiles(), "machine", c["machine"] + ".json")):
            raise ValueError("Pick your printer in Bambu Studio first.")
        self.name, self.plate, self.now = c["machine"], c["plate"], c["filament"]
        self.machine = flat("machine", self.name)
        self.model = self.machine.get("printer_model", self.name)
        area = [[float(v) for v in p.strip().split("x")] for p in self.machine["printable_area"]]
        self.size = [max(p[i] for p in area) for i in (0, 1)] + [float(self.machine["printable_height"])]
        self.tag = re.search(r"@BBL \S+", self.machine["default_print_profile"]).group(0)

    def _fits(self, kind):
        out = []
        for p in glob.glob(os.path.join(glob.escape(os.path.join(_profiles(), kind)), "*" + glob.escape(self.tag) + "*.json")):
            name = os.path.basename(p)[:-5]
            try:
                d = flat(kind, name)
            except (OSError, ValueError):                    # one that builds on a profile that isn't there
                continue
            if d.get("instantiation") == "true" and self.name in d.get("compatible_printers", []):
                out.append(name)
        return sorted(out)

    def materials(self):
        return self._fits("filament")

    def material(self, said):
        """The profile for "PLA", "petg hf" or "Bambu PLA matte"; None when the printer has none like it."""
        want = re.findall(r"[a-z0-9+]+", said.lower().replace("-", " "))
        best = None
        for name in self.materials():
            short = short_name(name)
            has = re.findall(r"[a-z0-9+]+", short.lower().replace("-", " "))
            if all(w in has for w in want):
                rank = (len(has) - len(want) - ("generic" in has), "generic" not in has, name)
                best = min(best, rank) if best else rank
        return best and best[2]

    def process(self, quality, height=None):
        """Bambu's own profile: the finest usual one, the standard one, or the one with the thickest layers."""
        usual = self.machine["default_print_profile"]
        layer = lambda n: float(re.match(r"[\d.]+", n).group(0))
        have = [n for n in self._fits("process") if re.match(r"[\d.]+mm", n)]
        if height and have:                                  # they named a layer height: the profile nearest to it
            return min(have, key=lambda n: (abs(layer(n) - height), n != usual, "Standard" not in n))
        if quality == "fine":
            finer = [n for n in have if layer(n) < layer(usual) * .75 and "High Quality" in n] or [n for n in have if layer(n) < layer(usual)]
            return max(finer, key=layer) if finer else usual
        if quality == "fast":
            thicker = [n for n in have if layer(n) > layer(usual)]
            return min(thicker, key=layer) if thicker else usual
        return usual


def short_name(profile):
    return profile.split(" @")[0]


# ================================================================== the shape ==
def _stl(path):
    with open(path, "rb") as f:
        data = f.read()
    n = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    if n and len(data) >= 84 + 50 * n:
        return np.frombuffer(data, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), n, 84)["v"].astype(float)
    nums = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
    return np.array(nums[:len(nums) // 3 * 3], float).reshape(-1, 3, 3)


def _obj(path):
    pts, tri = [], []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.split()
            if p[:1] == ["v"]:
                pts.append([float(x) for x in p[1:4]])
            elif p[:1] == ["f"]:
                ids = [int(x.split("/")[0]) for x in p[1:]]
                ids = [i - 1 if i > 0 else len(pts) + i for i in ids]
                tri += [(ids[0], ids[k], ids[k + 1]) for k in range(1, len(ids) - 1)]
    return np.array(pts)[np.array(tri, int)] if tri else np.zeros((0, 3, 3))


def mesh_triangles(path):
    """Triangles out of a shape built for the 3D view (see pack in viewer/geometry.js), stood back up with Z up."""
    with open(path, "rb") as f:
        data = f.read()
    n = struct.unpack_from("<I", data)[0]
    corners = json.loads(data[4:4 + n])["corners"]
    p = np.frombuffer(data, "<f4", corners * 3, 4 + n).reshape(-1, 3).astype(float)
    return np.stack([p[:, 0], -p[:, 2], p[:, 1]], axis=1).reshape(-1, 3, 3)


def _from_view(path):
    """STEP and the like: the shape that the 3D view builds."""
    import vo_viewer
    job, end = vo_viewer.start(path), time.monotonic() + 180
    while time.monotonic() < end:
        info = job.info()
        if job.error:
            raise ValueError(job.error)
        if job.files and len(job.built) >= len(job.files):
            break
        if job.files and not info["building"]:
            raise ValueError("I couldn't build a shape from that file.")
        time.sleep(0.1)
    out = []
    for p in job.built.values():
        if p:
            out.append(mesh_triangles(p))
    if not out:
        raise ValueError("I couldn't build a shape from that file.")
    return np.concatenate(out)


def load(path):
    """The triangles of a 3D file, in millimetres, each as three corners."""
    import vo_viewer
    ext = vo_viewer._check(path)
    try:
        t = _stl(path) if ext == ".stl" else _obj(path) if ext == ".obj" else vo_viewer.threemf_triangles(path) if ext == ".3mf" else _from_view(path)
    except (OSError, IndexError, struct.error, zipfile.BadZipFile, ET.ParseError):
        raise ValueError("I couldn't read that file.")
    t = t[np.isfinite(t).all(axis=(1, 2))] if len(t) else t
    if len(t) < 4:
        raise ValueError("There is no solid shape in that file.")
    return t


# ================================================================== the best way to lay it ==
def _turn(down):
    """The rotation that puts this direction of the model onto the plate."""
    a, b = down / np.linalg.norm(down), np.array([0, 0, -1.0])
    c = float(a @ b)
    if c > 1 - 1e-9:
        return np.identity(3)
    if c < -1 + 1e-9:
        return np.diag([1.0, -1.0, -1.0])
    v = np.cross(a, b)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.identity(3) + k + k @ k / (1 + c)


def ways(tri, most=4):
    """The most promising ways to lay the model, best first: [{"m": rotation, "size", "over", "touch"}]. The first few are then really sliced and compared.
    over: how much would hang in the air (mm3 of support, about); touch: how much of it sits on the plate (mm2)."""
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    size2 = np.linalg.norm(cross, axis=1)
    ok = size2 > 1e-9
    tri, cross, size2 = tri[ok], cross[ok], size2[ok]
    normal, area = cross / size2[:, None], size2 / 2
    # flat sides worth standing on: directions that much of the surface faces, and the six ways a box can lie
    keys, first = np.unique(np.round(normal * 40).astype(int), axis=0, return_inverse=True)
    facing = np.bincount(first.ravel(), area)
    downs = [np.array(v, float) for v in ((0, 0, -1), (0, 0, 1), (0, -1, 0), (0, 1, 0), (-1, 0, 0), (1, 0, 0))]
    for i in np.argsort(-facing)[:16]:
        d = (normal[first.ravel() == i] * area[first.ravel() == i, None]).sum(axis=0)
        d /= np.linalg.norm(d)
        if all(d @ e < 0.999 for e in downs):
            downs.append(d)
    out = []
    pts = tri.reshape(-1, 3)
    volume_like = max(1.0, float(np.prod(pts.max(axis=0) - pts.min(axis=0))))
    for d in downs:
        m = _turn(d)
        p = pts @ m.T
        lo, hi = p.min(axis=0), p.max(axis=0)
        z = p[:, 2].reshape(-1, 3) - lo[2]
        nz = normal @ m.T[:, 2]
        flat_down = nz < -0.866                              # flatter than 30 degrees from level: Bambu's own limit for needing support
        on_plate = flat_down & (z.max(axis=1) < 0.12)
        hang = flat_down & ~on_plate
        touch, over = float(area[on_plate].sum()), float((area[hang] * -nz[hang] * z[hang].mean(axis=1)).sum())
        size = hi - lo
        lean = size[2] / max(1.0, math.sqrt(max(touch, 1.0)))                     # tall on a small foot: it can come loose
        cost = 1.6 * over / volume_like + 0.5 * size[2] / size.max() + 0.12 * max(0.0, lean - 1.5) + (0.35 if touch < 12 else 0)
        out.append({"m": m, "size": [float(v) for v in size], "over": over, "touch": touch, "cost": cost, "asis": len(out) == 0})
    out.sort(key=lambda w: w["cost"])
    best, seen = [], []
    for w in out:
        look = tuple(round(v) for v in sorted(w["size"][:2])) + (round(w["size"][2]), round(w["over"] / 200), round(w["touch"] / 20))
        if look not in seen:                                 # the same thing the other way round is no other choice
            seen.append(look)
            best.append(w)
    keep = best[:most]
    asis = next(w for w in out if w["asis"])
    if len(best) > most and any(w is asis for w in best) and not any(w is asis for w in keep):
        keep[-1] = asis                                      # how the file has it is always worth a try: that is often how it was meant
    return keep


# ================================================================== slicing ==
STRENGTH = {"PLA": 45.0, "PETG": 42.0, "ABS": 36.0, "ASA": 38.0, "PA": 42.0, "PC": 55.0}       # MPa, as printed solid, a little under the makers' figures


class Stopped(Exception):
    pass


def _write_stl(tri, path):
    import vo_viewer
    vo_viewer._write_stl(tri, path)


def settings(printer, material, want):
    """The three files Bambu Studio works from: (printer, process, filament)."""
    process = flat("process", printer.process(want.get("quality", "normal"), want.get("layer")))
    if want.get("strong"):
        process["wall_loops"] = str(max(4, int(process.get("wall_loops", 2)) + 2))
        process["sparse_infill_density"] = "30%"
        process["sparse_infill_pattern"] = "gyroid"
    if want.get("infill"):
        process["sparse_infill_pattern"] = INFILL[want["infill"]]
    if want.get("density") is not None:
        process["sparse_infill_density"] = "%d%%" % want["density"]
        if want["density"] >= 100:                           # only straight lines can fill it completely
            process["sparse_infill_pattern"] = "zig-zag"
    if want.get("walls"):
        process["wall_loops"] = str(want["walls"])
    process["enable_support"] = "0" if want.get("support") is False else "1"         # only where something hangs in the air: Bambu Studio works out where
    if want.get("brim") is not None:
        process["brim_type"] = "outer_only" if want["brim"] else "no_brim"
    machine, filament = flat("machine", printer.name), flat("filament", material)
    for d in (machine, process, filament):
        d["from"] = "system"
    return machine, process, filament


def slice_it(tri, way, files, plate, folder, running, wanted):
    """Slice the model lying this way. -> {"mins", "grams", "support", "layers", "gcode", "job", ...}. Raises ValueError with a sentence to say."""
    os.makedirs(folder, exist_ok=True)
    p = tri.reshape(-1, 3) @ way["m"].T
    lo, hi = p.min(axis=0), p.max(axis=0)
    p = p - [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]]
    _write_stl(p.reshape(-1, 3, 3).astype("f4"), os.path.join(folder, "part.stl"))
    names = []
    for kind, d in zip(("machine", "process", "filament"), files):
        names.append(os.path.join(folder, kind + ".json"))
        with open(names[-1], "w", encoding="utf-8") as f:
            json.dump(d, f)
    out = os.path.join(folder, "out")
    os.makedirs(out, exist_ok=True)
    if not wanted():
        raise Stopped()
    proc = subprocess.Popen([studio(), "--orient", "0", "--arrange", "1", "--load-settings", names[0] + ";" + names[1], "--load-filaments", names[2], "--curr-bed-type", plate,
                             "--slice", "0", "--outputdir", out, "--export-3mf", "job.3mf", os.path.join(folder, "part.stl")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000 | 0x00004000)       # no window, below normal priority
    running.append(proc)
    end = time.monotonic() + 420
    while proc.poll() is None:
        if not wanted() or time.monotonic() > end:
            proc.kill()
            if wanted():
                raise ValueError("Slicing took too long, so I stopped it.")
            raise Stopped()
        time.sleep(0.05)
    try:
        with open(os.path.join(out, "result.json"), encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError):
        r = {}
    gcode, job = os.path.join(out, "plate_1.gcode"), os.path.join(out, "job.3mf")
    if r.get("return_code") != 0 or not r.get("sliced_plates") or not os.path.isfile(gcode) or not os.path.isfile(job):
        raise ValueError("Bambu Studio couldn't slice it: %s" % (str(r.get("error_string") or "no reason given").strip().rstrip(".")[:120]))
    one = r["sliced_plates"][0]
    head = open(gcode, encoding="utf-8", errors="replace").read(1500)
    layers = re.search(r"total layer number: (\d+)", head)
    total = re.search(r"total estimated time: ([^\n;]+)", head)
    spent = dict(zip("dhms", (86400, 3600, 60, 1)))
    secs = sum(int(n) * spent[u] for n, u in re.findall(r"(\d+)([dhms])", total.group(1))) if total else sum(one["feature_type_times"].values())
    kinds = one["feature_type_times"]
    return {"mins": secs / 60.0, "grams": sum(x["total_used_g"] for x in one["filaments"]), "support": sum(v for k, v in kinds.items() if "upport" in k) / 60.0,
            "layers": int(layers.group(1)) if layers else 0, "gcode": gcode, "job": job}


def score(way, strong=False):
    """Lower is better: the time it takes, with more counted for support to break off, for standing tall and thin, and for having little on the plate."""
    tall = way["size"][2] / max(way["size"])
    lean = way["size"][2] / max(1.0, math.sqrt(max(way["touch"], 1.0)))
    return (way["mins"] + 1.5 * way["support"]) * (1 + (0.5 if strong else 0.2) * tall + 0.08 * max(0.0, min(lean, 8) - 2) + (0.25 if way["touch"] < 12 else 0))


# ================================================================== the layers, to look at ==
KINDS = ("Outer wall", "Inner wall", "Top surface", "Bottom surface", "Sparse infill", "Internal solid infill", "Support", "Brim", "Other")
_WORD = re.compile(r"([XYZEIJ])(-?\d*\.?\d+)")


def paths(gcode):
    """What the nozzle lays down, for the page to draw. -> bytes: number of lines (uint32), number of layers (uint32), where each layer starts (uint32 each) and its height (float32 each),
    then for each line x0 y0 x1 y1 z width height kind (float32 each)."""
    rows, starts, heights = [], [], []
    x = y = z = 0.0
    wide, high, kind, on = 0.42, 0.2, 8, False
    with open(gcode, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line[0] == ";":
                if line.startswith("; FEATURE:"):
                    name = line[10:].strip()
                    kind = KINDS.index(name) if name in KINDS else 0 if name == "Overhang wall" else 6 if "upport" in name else 7 if name == "Skirt" else 5 if name in ("Bridge", "Gap infill", "Floating vertical shell", "Internal Bridge") else 8
                    on = name != "Custom"
                elif line.startswith("; LINE_WIDTH:"):
                    wide = float(line[13:])
                elif line.startswith("; LAYER_HEIGHT:"):
                    high = float(line[15:])
                elif line.startswith("; CHANGE_LAYER"):
                    starts.append(len(rows))
                    heights.append(z)
                    on = True
                elif line.startswith("; Z_HEIGHT:"):
                    z = float(line[11:])
                    if heights:
                        heights[-1] = z
                continue
            if line[0] != "G" or line[1:3] not in ("1 ", "0 ", "2 ", "3 "):
                continue
            w = dict(_WORD.findall(line.split(";", 1)[0]))
            nx, ny = float(w.get("X", x)), float(w.get("Y", y))
            if on and starts and float(w.get("E", 0)) > 0 and (nx != x or ny != y):
                if line[1] in "23" and ("I" in w or "J" in w):
                    cx, cy = x + float(w.get("I", 0)), y + float(w.get("J", 0))
                    a, b, r = math.atan2(y - cy, x - cx), math.atan2(ny - cy, nx - cx), math.hypot(x - cx, y - cy)
                    sweep = (b - a) % (2 * math.pi) if line[1] == "3" else -((a - b) % (2 * math.pi))
                    n = max(2, min(64, int(abs(sweep) * math.sqrt(r) * 2) + 1))
                    px, py = x, y
                    for i in range(1, n + 1):
                        qx, qy = (nx, ny) if i == n else (cx + r * math.cos(a + sweep * i / n), cy + r * math.sin(a + sweep * i / n))
                        rows.append((px, py, qx, qy, z, wide, high, kind))
                        px, py = qx, qy
                else:
                    rows.append((x, y, nx, ny, z, wide, high, kind))
            x, y = nx, ny
    a = np.array(rows, "<f4").reshape(-1, 8)
    return struct.pack("<II", len(a), len(starts)) + np.array(starts, "<u4").tobytes() + np.array(heights, "<f4").tobytes() + a.tobytes()


# ================================================================== the screen ==
COMMON = ("PLA", "PETG", "TPU", "ABS", "ASA")


def _time(mins):
    m = int(round(mins))
    return "%d min" % m if m < 60 else "%d h %02d min" % (m // 60, m % 60) if m < 1440 else "%d d %d h" % (m // 1440, m % 1440 // 60)


def _said_time(mins):
    m = int(round(mins / 5.0) * 5) if mins >= 20 else max(1, int(round(mins)))
    h, m = divmod(m, 60)
    parts = (["%d hour%s" % (h, "" if h == 1 else "s")] if h else []) + (["%d minute%s" % (m, "" if m == 1 else "s")] if m else [])
    return " and ".join(parts)


def _title(path):
    name = re.sub(r"[_\-.]+", " ", os.path.splitext(os.path.basename(path))[0]).strip()
    name = re.sub(r"^(?:\d+\s+)?(?:print\s+)?(?=\S)", "", name, flags=re.I) or name         # "05_PRINT_Rear_paddle.stl"
    return name[:1].upper() + name[1:60]


def _much(way):
    """0: no support at all, 1: a little, 2: a good deal of the time goes into it."""
    return 0 if way.get("support", 0) < 0.02 else 1 if way["support"] < 0.12 * way["mins"] else 2


_OPEN = []                                                   # the print screens with files lying around
PREP = [None]                                                # a dropped file, already being sliced before you ask
INFILL = {"Grid": "grid", "Honeycomb": "honeycomb", "Gyroid": "gyroid", "Triangles": "triangles", "Cubic": "cubic", "Adaptive": "adaptivecubic", "Lightning": "lightning",
          "3D honeycomb": "3dhoneycomb", "Cross hatch": "crosshatch", "Lines": "zig-zag", "Concentric": "concentric"}

TALK = """You are EDITH, showing someone a 3D print that is sliced and ready, on a big screen. They just said something to you about it. What they said was heard by a speech recogniser, so words can be wrong: think of the printing word that sounds like it ("honeycorn info" is "honeycomb infill").
Now: %s
Reply with one JSON object and nothing else: {"set": {...}, "say": "...", "print": false, "other": false}
set: only what they told you to change. A question changes nothing: leave set empty then, answer it, and say what you would change if they want. Its keys:
 "material": such as "PLA", "PETG HF", "Bambu PLA Matte"
 "quality": "fine", "normal" or "fast"; or "layer": the layer height in mm when they name one
 "infill": one of %s
 "density": how full inside, 0 to 100
 "walls": 1 to 10
 "support": true (where it's needed) or false (none)
 "brim": true (a thin rim that holds it on the plate) or false
 "scale": its size in percent of the original file, counted from what it is now when they say bigger or smaller (the file is %s mm)
 "strong": true or false, for a sturdier part in general
 "way": the number of another way to lay it, from the list above
say: one short spoken sentence. For a change, say what is different now ("Honeycomb inside, then."), without times or grams: those are added. For a question, answer it in one or two sentences, for this part and this printer. If what they want could make the print fail, say so briefly, but still do it. Plain words, no markdown.
print: true only when they clearly tell you to print it as it is.
other: true when this has nothing to do with this print or 3D printing; leave the rest out then."""


def cleaned(raw):
    """What may be set, out of what the page or the AI sent."""
    out, raw = {}, raw if isinstance(raw, dict) else {}
    number = lambda k, lo, hi: max(lo, min(hi, float(raw[k])))
    try:
        if raw.get("material"):
            out["material"] = str(raw["material"])[:40]
        if raw.get("quality") in ("fine", "normal", "fast"):
            out.update(quality=raw["quality"], layer=None)
        if raw.get("layer"):
            out["layer"] = number("layer", 0.04, 0.6)
        if raw.get("infill"):
            key = re.sub(r"[\s-]", "", str(raw["infill"]).lower())
            name = next((n for n, v in INFILL.items() if key in (re.sub(r"[\s-]", "", n.lower()), v.replace("-", ""))), None)
            if name:
                out["infill"] = name
        if raw.get("density") is not None:
            out["density"] = int(number("density", 0, 100))
        if raw.get("walls") is not None:
            out["walls"] = int(number("walls", 1, 10))
        if raw.get("scale") is not None:
            out["scale"] = int(round(number("scale", 5, 2000)))
        for k in ("support", "brim", "strong"):
            if isinstance(raw.get(k), bool):
                out[k] = raw[k]
        if isinstance(raw.get("way"), int) and not isinstance(raw.get("way"), bool):
            out["way"] = raw["way"]
    except (TypeError, ValueError):
        pass
    return out


class Print(vo_screens.Screen):
    kind, writes = "print", True

    def __init__(self, question, path, missing="", later="", **said):
        super().__init__(question, _title(path) if path else "3D print")
        self.path, self.missing, self.later = path, missing, later            # later: a sentence with more in it than the patterns understand
        self.said = said.pop("material", "")
        self.want = dict({"quality": "normal", "layer": None, "strong": False, "infill": None, "density": None, "walls": None, "support": True, "brim": None, "scale": 100}, **said)
        self.tri = self.whole = self.printer = self.profile = None            # whole: the model as it is in the file; tri: at the size it will be printed
        self.ways, self.order_, self.sel, self.best, self.mine, self.turn = [], [], None, None, False, 0      # mine: you picked the way yourself; turn: which round of slicing this is
        self.running, self.folder, self._paths, self.peek = [], None, {}, 0
        self.shown, self.seed, self._started, self._ready = False, None, False, threading.Event()
        self._busy = threading.Lock()
        self.loads, self.strength, self._thin = None, None, None             # loads: where it is held and pushed, and what it must hold
        self.changed(strength=None, stage="Reading the file", ways=[], chips=[], material="", sel=None, sent=False, facts="", want=self.want, peek=0)

    def on_show(self):
        import vo_viewer
        return vo_viewer.BOARD[0] is self

    def play(self, *a):
        self.shown = True
        super().play(*a)

    # -- working it out
    def write(self, stream=None, history=()):
        if self._started:                                    # it was got ready when you dropped it
            self._ready.wait(300)
            return
        self._started = True
        try:
            if not studio():
                raise ValueError("I need Bambu Studio for this, and I can't find it on this computer.")
            if self.missing:
                raise ValueError("Drop the 3D file on the bar first, then tell me the material." if self.missing == "it" else
                                 "I can't find a 3D file called %s. Drop it on the bar, then tell me the material." % self.missing)
            self.printer = Printer()
            self.profile = self.printer.material(self.said) if self.said else None
            note = ""
            if self.said and not self.profile:
                note = "Your %s has no profile for %s, so this is PLA. " % (self.printer.model.replace("Bambu Lab ", ""), self.said)
            self.profile = self.profile or (self.printer.now if not self.said and self.printer.now in self.printer.materials() else self.printer.material("PLA"))
            if self.seed and self.seed.whole is not None:
                self.whole = self.seed.whole
            else:
                self.whole = load(self.path)
            if self.later and stream:
                got = self._interpret(self.later, stream, history)
                self._take(cleaned(got.get("set")))
            size = np.ptp(self.whole.reshape(-1, 3), axis=0) * self.want["scale"] / 100
            if size.max() < 3:
                note += "It's tiny, only %.1f millimetres. The file may be in another unit. " % size.max()
            told = []

            def early():                                     # comparing takes a while: say what is there already
                if self.sel is not None and not told:
                    told.append(self.sel)
                    self.step(note + self.sentence())
            self.work(ready=lambda: threading.Timer(3.0, early).start())
            if not told:
                told.append(None)
                self.step(note + self.sentence())
            elif told[0] != self.sel:
                self.step("I found a better way. " + self.sentence())
        except Stopped:
            pass
        except Exception as exc:
            self.fail(exc)
        self._ready.set()
        self.done()

    def fail(self, exc):
        text = str(exc) if isinstance(exc, ValueError) else "I couldn't get that ready to print (%s)." % type(exc).__name__
        self.sel = None
        self.changed(**dict(self._view() if self.printer and self.profile else {}, stage="", sel=None, failed=text))
        self.step(text)

    def _fits(self, way):
        s, p = way["size"], self.printer.size
        return s[2] <= p[2] - 1 and (s[0] <= p[0] - 1 and s[1] <= p[1] - 1 or s[1] <= p[0] - 1 and s[0] <= p[1] - 1)

    def _lay(self, turn):
        """Find the ways to lay it, at the size it has now."""
        self.tri = self.whole * (self.want["scale"] / 100.0)
        found = [w for w in ways(self.tri, 8) if self._fits(w)][:4]
        if self.turn != turn:                                # the size was changed again meanwhile
            raise Stopped()
        if not found:
            size, most = np.ptp(self.tri.reshape(-1, 3), axis=0), self.printer.size
            raise ValueError("It's too big for your printer: %d by %d by %d millimetres. The most it can print is %d by %d by %d." % (tuple(size) + tuple(most)))
        low, up = min(w["size"][2] for w in found), max(w["size"][2] for w in found)
        for w in found:
            w["name"] = "Lying flat" if w["size"][2] < low + 1 else "Standing up" if w["size"][2] > up - 1 else "On its side"
        self.ways, self.sel, self.best, self.mine = found, None, None, False

    @vo_status.doing("Slicing")
    def work(self, first=None, ready=None):
        """Slice the most promising way and show it at once, then the others to compare. first() is called when the one on show is ready."""
        with self._busy:                                     # the round before stops as soon as turn moves on
            self.turn += 1
            turn = self.turn
            for p in self.running:
                if p.poll() is None:
                    p.kill()
            self.running = []
            if self.folder:
                shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = folder = tempfile.mkdtemp(prefix="edithprint_")
            import vo_viewer
            for old in [p for p in _OPEN if p is not self and not (p.on_show() and vo_viewer.is_open())]:
                _OPEN.remove(old)
                old.tidy()
            if self not in _OPEN:
                _OPEN.append(self)
        wanted = lambda: self.turn == turn and (not self.shown or self.on_show())
        if not self.ways:
            self.changed(**dict(self._view(), stage="Working out how to lay it", sel=None, sent=False, failed=""))
            self._lay(turn)
        for w in self.ways:
            for k in ("mins", "grams", "support", "layers", "gcode", "job", "bad"):
                w.pop(k, None)
        self._paths, self.best = {}, None
        lead = self.sel if self.sel is not None else 0
        self.order_ = list(range(len(self.ways)))
        files = settings(self.printer, self.profile, self.want)
        self.changed(**dict(self._view(), stage="Slicing", sel=None, sent=False, failed=""))

        def one(i):
            try:
                got = slice_it(self.tri, self.ways[i], files, self.printer.plate, os.path.join(folder, str(i)), self.running, wanted)
                if wanted():
                    self.ways[i].update(got)
            except ValueError as exc:
                if wanted():
                    self.ways[i]["bad"] = str(exc)
            except Stopped:
                pass
            except OSError:                                  # its folder has gone because another round began
                if wanted():
                    raise
            if not wanted():
                raise Stopped()

        def show(i):
            self.sel = i
            self.changed(**dict(self._view(), stage="", sel=i))
        one(lead)
        if "mins" in self.ways[lead]:
            show(lead)
            if first or ready:
                (first or ready)()
        with ThreadPoolExecutor(2 if len(self.tri) > 400000 or not self.shown else 3) as pool:
            for job in [pool.submit(one, i) for i in range(len(self.ways)) if i != lead]:
                job.result()
                self.changed(**self._view())
        good = [i for i, w in enumerate(self.ways) if "mins" in w]
        if not good:
            raise ValueError(self.ways[lead].get("bad") or "Bambu Studio couldn't slice it.")
        self.order_.sort(key=lambda i: score(self.ways[i], self.want["strong"]) if i in good else math.inf)         # the best one on top
        self.best = self.order_[0]
        if not self.mine and not first or self.sel not in good:                # after a change, what you are looking at stays
            self.sel = self.best
        self.changed(**dict(self._view(), stage="", sel=self.sel))
        if first and "mins" not in self.ways[lead]:
            first()

    def cost(self):
        w = self.ways[self.sel]
        return "It takes about %s and %d grams, with %s." % (_said_time(w["mins"]), max(1, round(w["grams"])), ("no support", "a little support to break off", "some support to break off")[_much(w)])

    def sentence(self):
        w = self.ways[self.sel]
        others = [v for v in self.ways if "mins" in v and v is not w]
        yours = self.best is not None and self.sel != self.best
        say = "%s it %s, in %s. %s" % ("This prints" if yours else "I'd print", w["name"].lower(), self._short(), self.cost())
        slower = min((v["mins"] for v in others), default=0) - w["mins"]
        if yours and w["mins"] - self.ways[self.best]["mins"] >= 5:
            say += " That's %s longer than the best way." % _said_time(w["mins"] - self.ways[self.best]["mins"])
        elif slower >= 10 and not yours:
            say += " The other ways take at least %s longer." % _said_time(slower)
        return say

    # -- what the page needs
    def _short(self):
        return re.sub("^Generic ", "", short_name(self.profile))

    def _view(self):
        short, names = self._short(), {}
        for i in self.order_:
            names.setdefault(self.ways[i]["name"], []).append(i)
        rows = []
        for i in self.order_:
            w = self.ways[i]
            same = names[w["name"]]
            rows.append({"n": i, "name": w["name"] + (" %d" % (same.index(i) + 1) if len(same) > 1 else ""), "size": " × ".join("%d" % round(v) for v in w["size"]) + " mm", "time": _time(w["mins"]) if "mins" in w else "",
                         "grams": round(w["grams"], 1) if "grams" in w else 0, "support": _much(w), "bad": w.get("bad", "")})
        _m, p, f = settings(self.printer, self.profile, self.want)
        first = lambda v: v[0] if isinstance(v, list) else v
        now = dict(self.want, infill=next((n for n, v in INFILL.items() if v == p["sparse_infill_pattern"]), "Lines"), density=int(float(str(p["sparse_infill_density"]).strip("%"))), walls=int(p["wall_loops"]), layer=float(p["layer_height"]))
        return {"strength": self.strength, "material": short, "chips": [c for c in COMMON if self.printer.material(c)] + ([] if short in COMMON else [short]), "want": now, "infills": list(INFILL), "ways": rows, "best": self.best, "round": self.turn,
                "plate": self.printer.size, "peek": self.peek,
                "facts": "%s mm layers  ·  %s°, bed %s°  ·  %s" % (p["layer_height"], first(f["nozzle_temperature"]), first(f.get(PLATE_TEMP[self.printer.plate], "0")), self.printer.plate)}

    def layers(self, key):
        """The layers of one way, for the page: key is round * 10 + way."""
        turn, i = divmod(key, 10)
        if turn != self.turn or i >= len(self.ways) or "gcode" not in self.ways[i]:
            return None
        if key not in self._paths:
            self._paths[key] = paths(self.ways[i]["gcode"])
        return self._paths[key]

    # -- changing it
    def _take(self, new):
        """Put these wishes in. -> True when something is different now."""
        before = (self.profile, dict(self.want))
        new = dict(new)
        said = new.pop("material", "")
        new.pop("way", None)
        if said:
            profile = self.printer.material(said)
            if not profile:
                raise ValueError("Your printer has no profile for %s." % said)
            self.profile = profile
        if "quality" in new:
            new.setdefault("layer", None)
        self.want.update(new)
        if self.want["scale"] != before[1]["scale"]:
            self.ways, self.order_, self.sel, self.best, self.mine = [], [], None, None, False
        if any(self.want[k] != before[1][k] for k in ("infill", "density")):
            self.peek += 1                                   # the page looks inside by itself
        return before != (self.profile, self.want)

    def change(self, new, say=""):
        """Other material or settings: slice it again. Returns at once. say: what to say about it; nothing when a button did it. Raises ValueError when it can't be."""
        if self.whole is None or not self.printer:
            return
        way = new.get("way")
        different = self._take(new)
        if way is not None and 0 <= way < len(self.ways):
            self.sel, self.mine = way, True
            if not different and "mins" in self.ways[way]:
                self.data.update(sel=way, sent=False)
                return self._tell_it(say)
        elif not different and self.sel is not None:
            return self._tell_it(say)

        if self.loads and different:
            self.strength = {"busy": True, "need": self.loads["need"]}

        def go():
            try:
                self.work(lambda: self._tell_it(say))
                if self.loads and different:
                    self._weigh()
            except Stopped:
                pass
            except Exception as exc:
                self.fail(exc)
                if say:
                    self.order("go", self.steps[-1])
        threading.Thread(target=go, name="slicing", daemon=True).start()

    def _tell_it(self, say):
        self.asking = ""
        step = {"say": ("%s %s" % (say.strip(), self.cost()) if say.strip() else self.sentence()), "draw": [], "focus": []}
        if say:
            self.steps.append(step)
            self.changed()
            self.order("go", step)
        else:                                                # what is written below the preview keeps up with the buttons, without saying it all again
            if self.state == "playing":
                self.order("pause")
            self.steps.append(step)
            self.now = len(self.steps) - 1
            self.changed()

    def order(self, what, step=None):
        if what == "play" and self.state == "ended" and self.steps:            # say it again: how it is now, not all it has been
            what, step = "go", self.steps[-1]
        super().order(what, step)

    def tell_now(self, text):
        self.step(text)
        self.order("go", self.steps[-1])

    def _interpret(self, q, stream, history=()):
        v = self._view()
        now = "the part is \"%s\", printer %s, which can print up to %d by %d by %d mm." % ((self.title, self.printer.model) + tuple(self.printer.size))
        if v:
            now += " Material %s. Settings: %s. %s\nWays to lay it (the one on show is number %s):\n%s" % (v["material"], json.dumps(v["want"]), v["facts"], self.sel,
                "\n".join("%d: %s, %s high-by-width %s, %s, %s g, support: %s" % (r["n"], r["name"], "", r["size"], r["time"], r["grams"], ("none", "a little", "some")[r["support"]]) for r in v["ways"]))
        size = " by ".join("%.0f" % x for x in np.ptp(self.whole.reshape(-1, 3), axis=0))
        got = []
        from vo_board import Reader
        import vo_lang
        stream(TALK % (now, ", ".join(INFILL), size) + vo_lang.reply_rule(), list(history)[-4:] + [{"role": "user", "content": q}], Reader(got.append).feed)
        return got[0] if got else {}

    def talk(self, q, stream, history=()):
        """Anything said while this is on show. Blocking for a few seconds. -> what was answered, or None when it isn't about the print."""
        if not self.printer or self.whole is None:
            return None
        self.asking = q
        self.tell()
        try:
            got = self._interpret(q, stream, history)
            say = " ".join(re.sub(r"[*#`_]+", "", str(got.get("say") or "")).split())[:500]
            if got.get("other") or not (say or got.get("set") or got.get("print")):
                return None
            new = cleaned(got.get("set"))
            if new:
                self.change(new, say or "Done.")
            elif got.get("print") is True:
                self.send()
            else:
                self.step(say)
                self.order("go", self.steps[-1])
            return say or "Done."
        except ValueError as exc:
            self.step(str(exc))
            self.order("go", self.steps[-1])
            return str(exc)
        finally:
            self.asking = ""
            self.tell()

    # -- how much it holds, and whether its walls are thick enough
    def _placed(self, tri, way):
        """The model as it lies on the plate this way, in the middle of it."""
        p = tri.reshape(-1, 3) @ way["m"].T
        every = self.tri.reshape(-1, 3) @ way["m"].T
        lo, hi = every.min(axis=0), every.max(axis=0)
        p += [self.printer.size[0] / 2 - (lo[0] + hi[0]) / 2, self.printer.size[1] / 2 - (lo[1] + hi[1]) / 2, -lo[2]]
        return np.ascontiguousarray(p, "<f4")

    def _way(self, key):
        turn, i = divmod(key, 10)
        return self.ways[i] if turn == self.turn and i < len(self.ways) and self.tri is not None else None

    def pmesh(self, key):
        way = self._way(key)
        return None if way is None else struct.pack("<II", len(self.tri), 0) + self._placed(self.tri, way).tobytes()

    def thin(self, key):
        way = self._way(key)
        if way is None:
            return None
        if self._thin is None or self._thin[0] != self.want["scale"]:
            import vo_check
            pos, _n, thick = vo_check.thickness(self.tri)
            self._thin = self.want["scale"], pos[thick < 0.8]
        thin = self._thin[1]
        return struct.pack("<II", len(thin), 0) + self._placed(thin, way).tobytes()

    def _strong(self):
        """What the material takes before it breaks, in MPa; None for one that just bends."""
        short = self._short().upper()
        if "TPU" in short:
            return None
        return next((v for k, v in STRENGTH.items() if k in short), 40.0)

    def _ask_stress(self, **more):
        import vo_viewer
        cross = np.cross(self.tri[:, 1] - self.tri[:, 0], self.tri[:, 2] - self.tri[:, 0])
        faces = self.loads["pushed"]
        total = cross[faces].sum(axis=0)
        down = -self.ways[self.sel]["m"][2]                  # towards the plate, as you see it
        how = self.loads["how"]
        if how == "down" or np.linalg.norm(total) < 0.2 * np.linalg.norm(cross[faces], axis=1).sum():      # all round a hole has no "into"
            way = -down if how == "pull" else down
        else:
            way = total / np.linalg.norm(total) * (1 if how == "pull" else -1)
        out = vo_viewer.stress_run(self.folder, tri=self.tri, held=np.array(self.loads["held"]), pushed=np.array(faces), way=way, **more)
        if "error" in out:
            raise ValueError(str(out["error"]))
        return out

    def _holds(self, layers):
        """For each way of lying, the weight in kg it takes with as much again to spare."""
        strong = self._strong()
        return [round(float(strong / ((w["m"][2] ** 2) @ np.asarray(layers, float)) / 9.81 / 2), 2) for w in self.ways]

    def _weigh(self, search=False):
        """What the settings chosen hold; search: first find the lightest ones that hold what is wanted."""
        loads = self.loads
        if not loads or self.sel is None:
            return
        need = loads["need"]
        self._asked = asked = getattr(self, "_asked", 0) + 1               # a later question makes this one not matter
        self.strength = {"busy": True, "need": need}
        self.changed(**self._view())
        try:
            strong = self._strong()
            if strong is None:
                raise ValueError("TPU bends and doesn't snap, so I can't work out what it holds.")
            if search:
                first = [self.sel] + [i for i, w in enumerate(self.ways) if i != self.sel and "mins" in w]
                out = self._ask_stress(most=strong / (need * 9.81 * 2), ups=np.array([self.ways[i]["m"][2] for i in first]))
                found = json.loads(str(out["found"]))
                if self.loads is not loads:
                    return
                self.sel, self.mine = first[found["up"]], True
                if found["enough"]:
                    self.strength = {"busy": True, "need": need}
                    if self._take({"walls": found["walls"], "density": found["infill"]}):
                        self.work()
                layers = found["layers"]
            else:
                p = settings(self.printer, self.profile, self.want)[1]
                out = self._ask_stress(infill=float(str(p["sparse_infill_density"]).strip("%")), wall=int(p["wall_loops"]) * 0.42)
                layers = out["layers"]
            if self.loads is not loads or self._asked != asked:
                return
            holds = self._holds(layers)
            got = {"need": need, "ways": holds, "ok": holds[self.sel] >= need * 0.99}
            got["text"] = ("It holds %s with room to spare." % _kg(holds[self.sel]) if got["ok"] else
                           "Only %s with room to spare, even solid. Make the part thicker, or use a stronger material." % _kg(holds[self.sel]) if search else
                           "Only %s with room to spare." % _kg(holds[self.sel]))
            self.strength = got
        except Stopped:
            return
        except ValueError as exc:
            self.strength = {"need": need, "text": str(exc), "ok": False}
        except Exception as exc:
            if self._asked != asked:
                return
            self.strength = {"need": need, "text": "I couldn't work that out (%s)." % type(exc).__name__, "ok": False}
        self.changed(**self._view())

    def hold(self, d):
        """Where it is held and pushed (triangle numbers), and what it has to take. Works it out in its own time."""
        try:
            faces = {k: sorted({int(i) for i in d[k]}) for k in ("held", "pushed")}
            need = float(d["need"])
        except (KeyError, TypeError, ValueError):
            return
        if self.tri is None or self.sel is None or not 0 < need <= 100000 or any(not f or f[0] < 0 or f[-1] >= len(self.tri) for f in faces.values()):
            return
        if self.strength and self.strength.get("busy"):
            return
        self.loads = dict(faces, need=need, how=d.get("how") if d.get("how") in ("push", "pull", "down") else "push")
        self.strength = {"busy": True, "need": need}
        threading.Thread(target=self._weigh, args=(True,), name="strength", daemon=True).start()

    def act(self, verb, d):
        if verb == "hold":
            return self.hold(d)
        if self.state == "playing" and verb in ("set", "way"):
            self.order("pause")
        if verb == "set":
            try:
                self.change(cleaned(d))
            except ValueError as exc:
                self.changed(failed=str(exc))
        elif verb == "way" and isinstance(d.get("n"), int) and 0 <= d["n"] < len(self.ways) and "mins" in self.ways[d["n"]]:
            self.change({"way": d["n"]})
        elif verb == "print":
            self.send()

    def send(self):
        """Open the finished job in Bambu Studio. Nothing prints until you press Print plate there."""
        if self.sel is None or self.data.get("stage") or self.data.get("sent") or "job" not in self.ways[self.sel]:
            return False
        os.makedirs(READY, exist_ok=True)
        out = os.path.join(READY, re.sub(r'[<>:"/\\|?*]+', " ", self.title).strip() + ".3mf")
        shutil.copyfile(self.ways[self.sel]["job"], out)
        self.changed(sent=True)
        APP["open"](out)
        threading.Thread(target=self._leave, daemon=True).start()
        return True

    def _leave(self):
        """Out of the way once Bambu Studio is there."""
        import vo_viewer
        time.sleep(3.5)
        if self.on_show():
            vo_viewer.close()
        self.tidy()

    def tidy(self):
        self.turn += 1
        for p in self.running:
            if p.poll() is None:
                p.kill()
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)


def _kg(v):
    return "1,000 kg or more" if v >= 1000 else "%d kg" % v if v >= 10 else "%.1f kg" % v


def prepare(path):
    """A 3D file was dropped: slice it now, out of sight, so it is there when you ask."""
    if not button(path) or os.path.getsize(path) > 60_000_000:
        return
    PREP[0] = b = Print("", path)
    b.key = os.path.getmtime(path)
    threading.Thread(target=b.write, name="print-ahead", daemon=True).start()


def screen(q, path, **said):
    """The print screen for this file: the one that was got ready, or a new one."""
    b, PREP[0] = PREP[0], None
    if b and (b.path != path or b.shown or getattr(b, "key", 0) != (os.path.getmtime(path) if os.path.isfile(path) else 1) or b.data.get("failed")):
        b = None
    if b and not {k: v for k, v in said.items() if v}:
        b.question = q
        return b
    new = Print(q, path, **said)
    new.seed = b                                             # at least the file needn't be read again
    return new


WORDS = "3D print settings: infill, honeycomb, gyroid, grid, cubic, lightning, walls, layer height, support, brim, nozzle, PLA, PETG, TPU, ABS, ASA, percent, lay it flat, slice"


@atexit.register
def _clean():
    for p in _OPEN:
        p.tidy()


def _open(path):
    subprocess.Popen([studio(), path], close_fds=True)


APP = {"open": _open}

# ================================================================== asking for it ==
_BASE = r"(?:pla|petg|pctg|pet|tpu|abs|asa|pa6?|paht|nylon|pc|polycarbonate|pva|bvoh|hips|pp|ppa|pha|eva)"
_KINDS = r"(?:hf|cf|gf|basic|matte|silk\+?|tough\+?|wood|marble|metal|galaxy|glow|sparkle|lite|translucent|aero|dynamic|pure|high speed)"
_MATERIAL = re.compile(r"\b((?:(?:bambu|generic)\s+)?(?:" + _KINDS + r"\s+)?" + _BASE + r"(?:[\s-]+" + _KINDS + r")*)(?![\w+])", re.I)
_VERB = r"(?:3[\s-]?d[\s-]?)?print|slice|get|prepare|make"
_ASK = re.compile(r"(?:(?P<verb>3[\s-]?d[\s-]?print|print|slice)|(?:get|prepare|set up|make)\s+(?=.+\b(?:ready|print|printing|printer)\b))\s*(?P<what>.*)", re.I)
_IT = re.compile(r"(?:it|this|that|this one|that one|(?:the|this|that|my) (?:file|model|part|stl|step|3d file|3d model|thing)|)", re.I)


_FILLS = {r"(?:3[\s-]?d honey ?comb)": "3D honeycomb", r"honey[\s-]?\w+": "Honeycomb", r"g[iy]roids?|gyroyd": "Gyroid", r"triang(?:les?|ular)": "Triangles", r"adaptive(?: cubic)?": "Adaptive", r"cubic|cubes?": "Cubic",
          r"lightning": "Lightning", r"grid": "Grid", r"cross[\s-]?hatch": "Cross hatch", r"lines?|rectilinear": "Lines", r"concentric": "Concentric"}
_FILL = r"(?:in[\s-]?fill(?:ing)?|fill(?:ing)?|pattern|info|inside)"
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def wishes(t, loose=False):
    """(what is said about material and settings, the sentence without that). loose: the print screen is open, so "gyroid" alone is enough."""
    out, rest = {}, t

    def cut(pattern, key, value):
        nonlocal rest
        m = re.search(r"[\s,]*\b(?:(?:and|but|in|with|use|using|make it|so it'?s|as|at|to|a|an|the)\s+)*" + pattern + r"(?![\w%])", rest, re.I)
        if m and key not in out:
            out[key] = value(m) if callable(value) else value
            rest = rest[:m.start()] + " " + rest[m.end():]
    cut(r"(\d{1,3})\s*(?:%|percent)\s+(?:of\s+)?" + _FILL, "density", lambda m: min(100, int(m.group(1))))
    cut(_FILL + r"\s+(?:(?:to|at|of|is)\s+)*(\d{1,3})\s*(?:%|percent)?", "density", lambda m: min(100, int(m.group(1))))
    for words, name in _FILLS.items():
        cut(r"(?:" + words + r")(?:\s+" + _FILL + r")" + ("?" if loose else ""), "infill", name)
    cut(r"(\d|one|two|three|four|five|six)\s+walls?", "walls", lambda m: max(1, int(_NUMBERS.get(m.group(1).lower(), m.group(1)))))
    cut(r"(?:(?:no|without(?: any)?|turn off(?: the)?|remove(?: the)?) supports?|supports? off)", "support", False)
    cut(r"(?:(?:with|add|turn on(?: the)?) supports?|supports? on)", "support", True)
    m = _MATERIAL.search(rest)
    if m:
        words = m.group(1).lower().replace("nylon", "pa").replace("polycarbonate", "pc")
        out["material"] = re.sub(r"[\s-]+", " ", words).upper()
        rest = re.sub(r"\s*\b(?:in|with|using|out of|from|as|to|use)?\s*$", "", rest[:m.start()]) + rest[m.end():]
    for word, key, value in ((r"(?:very )?(?:fine|finer|detailed|high[\s-]quality|smooth|smoother|best quality|good quality)", "quality", "fine"), (r"(?:fast|faster|quick|quickly|quicker|draft|rough)", "quality", "fast"),
                             (r"(?:normal|standard)(?: quality)?", "quality", "normal"), (r"(?:very )?(?:strong|stronger|sturdy|sturdier)", "strong", True)):
        cut(word + r"\b(?: quality| detail| settings| print)?", key, value)
    return out, re.sub(r"(?:\s+(?:in|with|and|use|using|at|but))+$", "", " ".join(rest.split()).strip(" ,."), flags=re.I)


def _confirm(said):
    parts = [("in " + said["material"].replace("GENERIC ", "")) if said.get("material") else "", {"fine": "finer layers", "fast": "thicker, faster layers", "normal": "normal layers"}.get(said.get("quality"), ""),
             "stronger, with more walls" if said.get("strong") else "", said["infill"].lower() + " inside" if said.get("infill") else "", "%d percent full" % said["density"] if "density" in said else "",
             "%d wall%s" % (said["walls"], "s" if said["walls"] > 1 else "") if said.get("walls") else "", {True: "support where it's needed", False: "no support"}.get(said.get("support"), "")]
    t = ", ".join(p for p in parts if p)
    return "Okay, " + t + "."


def ask(q, here, copied=lambda: []):
    """"Print this in PETG", "3D print the gripper in PLA, strong", and with the print screen open "use TPU", "make it stronger", "print it". None when it isn't about printing a model."""
    t = vo_screens._plain(q)
    if not studio() or re.match(r"(?:what|why|how|which|who|when|where|is|are|does|do|did|has|was|tell|explain|compare)\b", t, re.I):
        return None
    said, rest = wishes(t, isinstance(here, Print))
    if isinstance(here, Print):
        if re.fullmatch(r"(?:yes|yeah|ok|okay|looks good|perfect|great|good)?[\s,]*(?:(?:i like it|looks good)[\s,]*)?(?:print|print it|print this|print that|send it(?: to (?:the |my )?printer)?|start (?:it|the print|printing)|go ahead)?(?: now)?", rest, re.I) and rest and not said:
            if not here.send() and not here.data.get("sent"):
                here.tell_now("It can't be printed like this." if here.data.get("failed") else "One moment, I'm still slicing it.")
            return here
        if said and len(t.split()) <= 12 and re.fullmatch(r"(?:(?:print|slice|do|make|try|use|change|switch|set|put|have)?\s*(?:it|this|that|the (?:material|quality|filament))?\s*(?:to|in|with|instead|be|a bit|a little|more|again|and|the|,|\s)*)", rest, re.I) and here.printer:
            try:
                here.change(said, _confirm(said))
            except ValueError as exc:                        # no such material
                here.tell_now(str(exc))
            return here
    m = _ASK.fullmatch(rest)
    if not m:
        return None
    what = re.sub(r"[\s,]*\b(?:(?:and )?(?:get|make|have) (?:it )?ready(?: (?:to|for) (?:3[\s-]?d )?(?:print(?:ing)?|the printer))?|ready(?: (?:to|for) (?:3[\s-]?d )?(?:print(?:ing)?|the printer))?|(?:for|to) (?:3[\s-]?d )?(?:print(?:ing)?|the printer)|"
                  r"on (?:my |the )?(?:bambu(?: lab)?|3[\s-]?d)?\s*printer|for me|out)$", "", m["what"], flags=re.I).strip(" ,.")
    import vo_viewer
    path, later = None, ""
    more = re.match(r"(?:it|this|that)(?: (?:file|model|part|stl|step|thing))?\s+(\S.*)", what, re.I)
    if more and not _IT.fullmatch(what) and LAST[0]:         # "print this in PLA twice as big": the AI reads the rest
        what, later = "this", q
    if _IT.fullmatch(what):
        path = next((f for f in copied() or [] if vo_viewer.can_show(f)), None) if not LAST[0] else LAST[0]
    else:
        words = re.sub(r"^(?:my|the|this|that|a)\s+|\s+(?:file|model|part|stl|step)$", "", what, flags=re.I)
        path = next((f for f in vo_screens._files_like(words, 40) if vo_viewer.can_show(f) and all(w in " ".join(vo_screens._wordset(os.path.basename(f))) for w in vo_screens._wordset(words))), None)
    if not path or not os.path.isfile(path):
        if "material" not in said and not re.match(r"3|slice", m["verb"] or "", re.I):
            return None                                      # "print the lab report" is about paper
        return Print(q, "", **dict(said, missing=what if not _IT.fullmatch(what) else "it"))
    LAST[0] = path
    return screen(q, path, later=later, **said)

"""Turns CAD, 3D, data and other non-text files into plain words the AI can answer questions about."""
import json
import os
import re
import struct
import tarfile
import zipfile
from html.parser import HTMLParser

import numpy as np

CAD = {".step", ".stp", ".iges", ".igs", ".stl", ".obj", ".3mf", ".dxf", ".blend"}
MORE_TEXT = {".scad", ".kicad_pcb", ".kicad_sch", ".kicad_pro", ".jsx", ".tsx", ".vue", ".php", ".rb", ".swift", ".kt", ".lua", ".r", ".m", ".ino", ".pde",
             ".v", ".vhd", ".asm", ".s", ".srt", ".vtt", ".ics", ".vcf", ".conf", ".properties", ".gitignore", ".cmake", ".gradle", ".dart", ".pl", ".ps"}
OTHER = {".zip", ".tar", ".tgz", ".gz", ".ipynb", ".htm", ".html", ".eml", ".odt", ".odp", ".ods", ".epub", ".xlsx"}
KINDS = CAD | OTHER
LIMIT = {e: 600_000_000 for e in CAD | {".zip", ".tar", ".tgz", ".gz"}}      # these are often large; only a summary is kept
DOCUMENT_LIMIT = 250_000_000      # Word, PDF and the like. Plain text has no limit: only its beginning is ever read


def _size(points, unit):
    p = np.asarray(points, dtype=float)
    d = p.max(axis=0) - p.min(axis=0)
    return "%s %s" % (" x ".join("%.6g" % round(float(v), 3) for v in d), unit)


def _top(values, n=12):
    seen = {}
    for v in values:
        seen[v] = seen.get(v, 0) + 1
    return sorted(seen.items(), key=lambda kv: -kv[1])[:n]


def step(text):
    def names(pattern):
        return list(dict.fromkeys(n for n in re.findall(pattern, text) if n.strip()))
    count = lambda word: len(re.findall(r"=\s*%s\s*\(" % word, text))
    inch = bool(re.search(r"CONVERSION_BASED_UNIT\s*\(\s*'INCH", text, re.I))
    unit = "inches" if inch else "mm" if re.search(r"SI_UNIT\s*\(\s*\.MILLI\.\s*,\s*\.METRE\.", text) else "metres" if ".METRE." in text else "units"
    out = ["STEP CAD model."]
    head = re.search(r"FILE_NAME\s*\((.*?)\)\s*;", text, re.S)
    if head:
        out.append("File header (name, date, author, program): " + " ".join(head.group(1).split())[:300])
    parts = names(r"=\s*PRODUCT\s*\(\s*'([^']*)'")
    out.append("Part names (%d): %s" % (len(parts), ", ".join(parts[:60]) or "none given"))
    used = count("NEXT_ASSEMBLY_USAGE_OCCURRENCE")
    out.append("Assembly: %d placed parts." % used if used else "A single part, not an assembly.")
    out.append("Units: %s." % unit)
    pts = [(float(a), float(b), float(c)) for a, b, c in
           re.findall(r"CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(\s*([-\d.E+]+)\s*,\s*([-\d.E+]+)\s*,\s*([-\d.E+]+)\s*\)", text)]
    if pts:
        out.append("Approximate overall size from its points: %s%s." % (_size(pts, unit), " (each part is in its own position, so treat this as rough)" if used else ""))
    out.append("Solid bodies: %d. Faces: %d (flat %d, cylindrical %d)." % (count("MANIFOLD_SOLID_BREP") + count("BREP_WITH_VOIDS"), count("ADVANCED_FACE"),
                                                                           count("PLANE"), count("CYLINDRICAL_SURFACE")))
    radii = _top(round(float(r) * 2, 3) for r in re.findall(r"CYLINDRICAL_SURFACE\s*\(\s*'[^']*'\s*,\s*#\d+\s*,\s*([-\d.E+]+)\s*\)", text))
    if radii:
        out.append("Cylinder diameters (holes, bosses or rounded edges): " + ", ".join("%g %s x%d" % (d, unit, n) for d, n in radii) + ".")
    return "\n".join(out)


def _placed_parts(text):
    """How many single parts an assembly has, counting a part again each time it is used (the same number the 3D view shows)."""
    kids = {}
    for a, b in re.findall(r"=\s*NEXT_ASSEMBLY_USAGE_OCCURRENCE\s*\((?:[^;']|'[^']*')*?(#\d+)\s*,\s*(#\d+)\s*,", text):
        kids.setdefault(a, []).append(b)
    known = {}

    def leaves(p, deep=0):
        if p not in known:
            known[p] = sum(leaves(k, deep + 1) for k in kids[p]) if p in kids and deep < 60 else 1
        return known[p]
    inside = {b for v in kids.values() for b in v}
    total = sum(leaves(p) for p in kids if p not in inside)
    solids = len(re.findall(r"=\s*(?:MANIFOLD_SOLID_BREP|BREP_WITH_VOIDS)\s*\(", text))
    return total + max(0, solids - len(inside - set(kids))) if total else solids          # some parts are made of several solids


def model_outline(path):
    """What is needed to say what a 3D model is, in everyday words: its name, how many components, and what they are called."""
    name, ext = os.path.splitext(os.path.basename(path))
    out = ["File name: " + name]
    if ext.lower() in (".step", ".stp"):
        with open(path, "rb") as f:
            text = f.read().decode("latin-1")
        n = _placed_parts(text) or 1
        out.append("Number of components: %s" % ("about %d" % (round(n / 10) * 10) if n > 30 else n))
        parts = {}
        for p in re.findall(r"=\s*PRODUCT\s*\(\s*'([^']*)'", text):
            p = re.sub(r"\((?:Mirror|\d+)\)|<\d+>|_\d+$", "", p).strip()        # copies of the same part count once
            if p and not re.fullmatch(r"(?:part|body|solid|component|nauo)\s*\d*", p, re.I):
                parts[p] = parts.get(p, 0) + 1
        if parts:
            out.append("Component names: " + ", ".join(list(parts)[:150]))
    elif ext.lower() == ".obj":
        with open(path, encoding="utf-8", errors="replace") as f:
            names = [l[2:].strip() for l in f if l[:2] in ("o ", "g ")]
        if names:
            out.append("Component names: " + ", ".join(dict.fromkeys(names[:150])))
    return "\n".join(out)


def _mesh(kind, tri):
    """tri is an (n, 3, 3) array of triangle corners."""
    vol = abs(float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum())) / 6.0
    return ("%s 3D mesh: %d triangles.\nSize (X x Y x Z): %s (STL files don't store units; usually mm).\n"
            "Volume if it is watertight: %.6g cubic units (%.4g cm3 if the units are mm)." % (kind, len(tri), _size(tri.reshape(-1, 3), "units"), vol, vol / 1000))


def stl(data):
    n = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    if n and len(data) == 84 + n * 50:
        rows = np.frombuffer(data, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")], offset=84, count=n)
        return _mesh("STL", rows["v"].astype(float))
    pts = np.array(re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data), dtype=float)
    if len(pts) < 3:
        raise ValueError("That STL file has no triangles I can read.")
    return _mesh("STL", pts[: len(pts) // 3 * 3].reshape(-1, 3, 3))


def obj(text):
    pts = [tuple(map(float, m)) for m in re.findall(r"^v\s+(\S+)\s+(\S+)\s+(\S+)", text, re.M)]
    if not pts:
        raise ValueError("That OBJ file has no points.")
    names = re.findall(r"^[og]\s+(.+)$", text, re.M)
    return "OBJ 3D mesh: %d points, %d faces.\nSize: %s.\nObjects: %s" % (len(pts), len(re.findall(r"^f\s", text, re.M)), _size(pts, "units"), ", ".join(names[:40]) or "unnamed")


def threemf(path):
    with zipfile.ZipFile(path) as z:
        models = [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.lower().endswith(".model")]
    xml = "\n".join(models)
    pts = [tuple(map(float, m)) for m in re.findall(r"<vertex\s+x=\"([^\"]+)\"\s+y=\"([^\"]+)\"\s+z=\"([^\"]+)\"", xml)]
    unit = (re.search(r"<model[^>]*\bunit=\"(\w+)\"", xml) or [None, "millimeter"])[1]
    return "3MF 3D printing model: %d meshes, %d triangles.\nSize of the largest extent of all meshes: %s." % (
        xml.count("<mesh>"), xml.count("<triangle "), _size(pts, unit) if pts else "unknown")


def dxf(text):
    lines = [l.strip() for l in text.splitlines()]
    pairs = list(zip(lines[0::2], lines[1::2]))
    kinds, layers, words, section, name = [], [], [], "", ""
    for code, value in pairs:
        if code == "0":
            name = value
            if section == "ENTITIES" and value != "ENDSEC":
                kinds.append(value)
        elif code == "2" and name == "SECTION":
            section = value
        elif section == "ENTITIES" and code == "8":
            layers.append(value)
        elif section == "ENTITIES" and code == "1" and name in ("TEXT", "MTEXT", "DIMENSION"):
            words.append(value)
    return "DXF drawing.\nShapes: %s\nLayers: %s\nText on the drawing: %s" % (
        ", ".join("%s x%d" % kv for kv in _top(kinds)) or "none", ", ".join(k for k, _ in _top(layers, 30)) or "none", " | ".join(words[:100]) or "none")


def iges(text):
    lines = text.splitlines()
    head = " ".join(l[:72].strip() for l in lines if len(l) > 72 and l[72] in "SG")
    types = _top(l[:8].strip() for l in [l for l in lines if len(l) > 72 and l[72] == "D"][0::2])
    return "IGES CAD model.\nHeader: %s\nEntity type numbers and how many: %s" % (head[:600], ", ".join("%s x%d" % kv for kv in types))


class _Strip(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style")

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style") and self.skip > 0

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.out.append(data.strip())


def _plain(html):
    p = _Strip()
    p.feed(html)
    return "\n".join(p.out)


def _listing(what, names):
    return "%s holding %d files:\n%s" % (what, len(names), "\n".join(names[:200]))


def read(path, ext):
    """The words for a file whose extension is in KINDS. Raises ValueError with a friendly reason."""
    try:
        if ext == ".zip":
            with zipfile.ZipFile(path) as z:
                return _listing("A zip", ["%s (%d KB)" % (i.filename, i.file_size // 1024) for i in z.infolist() if not i.is_dir()])
        if ext in (".tar", ".tgz", ".gz"):
            with tarfile.open(path) as t:
                return _listing("An archive", [m.name for m in t.getmembers()[:5000] if m.isfile()])
        if ext == ".3mf":
            return threemf(path)
        if ext in (".odt", ".odp", ".ods"):
            with zipfile.ZipFile(path) as z:
                return re.sub(r"<[^>]+>", " ", re.sub(r"</text:(?:p|h)>", "\n", z.read("content.xml").decode("utf-8", "replace")))
        if ext == ".epub":
            with zipfile.ZipFile(path) as z:
                return "\n".join(_plain(z.read(n).decode("utf-8", "replace")) for n in z.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
        if ext == ".xlsx":
            return xlsx(path)
        with open(path, "rb") as f:
            data = f.read()
        if ext == ".stl":
            return stl(data)
        if ext == ".blend":
            m = re.match(rb"BLENDER[-_][vV](\d)(\d\d)", data)
            return "A Blender scene, %s MB%s. Its objects can only be seen by opening it in Blender." % (
                round(len(data) / 1e6, 1), ", saved by Blender %s.%d" % (m.group(1).decode(), int(m.group(2))) if m else " (compressed)")
        text = data.decode("utf-8", "replace")
        if ext in (".step", ".stp"):
            return step(text)
        if ext == ".obj":
            return obj(text)
        if ext == ".dxf":
            return dxf(text)
        if ext in (".iges", ".igs"):
            return iges(text)
        if ext == ".ipynb":
            return "\n\n".join("[%s]\n%s" % (c.get("cell_type"), "".join(c.get("source", []))) for c in json.loads(text).get("cells", []))
        if ext == ".eml":
            import email
            from email import policy
            m = email.message_from_bytes(data, policy=policy.default)
            body = m.get_body(preferencelist=("plain", "html"))
            return "From: %s\nSubject: %s\nDate: %s\n\n%s" % (m["from"], m["subject"], m["date"], _plain(body.get_content()) if body else "")
        return _plain(text)
    except ValueError:
        raise
    except Exception:
        raise ValueError("I couldn't read that %s file; it may be damaged or a kind I don't know." % ext)


def xlsx(path):
    """Every sheet as rows, numbers included."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        xml = lambda n: z.read(n).decode("utf-8", "replace")
        unescape = lambda s: s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")
        shared = ["".join(re.findall(r"<t[^>]*>([^<]*)</t>", si)) for si in re.findall(r"<si>(.*?)</si>", xml("xl/sharedStrings.xml"), re.S)] \
            if "xl/sharedStrings.xml" in names else []
        out = []
        for sheet in sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
            out.append("Sheet " + re.search(r"(\d+)", sheet).group(1))
            for row in re.findall(r"<row\b[^>]*>(.*?)</row>", xml(sheet), re.S)[:2000]:
                cells = []
                for attrs, body in re.findall(r"<c\b([^>]*?)(?:/>|>(.*?)</c>)", row, re.S):
                    v = re.search(r"<(?:v|t)[^>]*>([^<]*)</(?:v|t)>", body)
                    if v:
                        s = v.group(1)
                        cells.append(unescape(shared[int(s)] if 't="s"' in attrs and s.isdigit() and int(s) < len(shared) else s))
                out.append(" | ".join(cells))
    return "\n".join(out)

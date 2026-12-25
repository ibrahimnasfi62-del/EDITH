"""Where things are on the whiteboard: puts labels where they cover nothing, and finds the room that is left."""
import math
import re

WIDE, HIGH = 2200, 1040                                      # the whole board; the page zooms in on the part that is used
MAIN = 1340, 800                                             # the explanation itself keeps to this corner, so there is room for questions
MARGIN = 40
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _between(points, gap=14.0):
    """The same corners with points all along the lines between them."""
    out = list(points[:1])
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        n = max(1, min(200, int(math.hypot(x1 - x0, y1 - y0) / gap)))
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(1, n + 1)]
    return out


def _oval(x, y, rx, ry):
    n = max(12, min(120, int((rx + ry) / 5)))
    return [(x + rx * math.sin(2 * math.pi * i / n), y - ry * math.cos(2 * math.pi * i / n)) for i in range(n + 1)]


def _path(d):
    """Points along an SVG path; arcs are taken as straight, which is near enough here."""
    pts, x, y, x0, y0 = [], 0.0, 0.0, 0.0, 0.0
    for cmd, rest in re.findall(r"([MLHVCSQTAZmlhvcsqtaz])([^MLHVCSQTAZmlhvcsqtaz]*)", d):
        kind, nums = cmd.upper(), [float(v) for v in re.findall(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", rest)]
        if kind == "Z":
            pts.append((x0, y0))
            x, y = x0, y0
            continue
        k = _ARGS[kind]
        for i in range(0, len(nums) - k + 1, k):
            a = nums[i:i + k]
            ox, oy = (x, y) if cmd.islower() else (0.0, 0.0)
            if kind == "H":
                ctrl, end = [], (a[0] + ox, y)
            elif kind == "V":
                ctrl, end = [], (x, a[0] + oy)
            else:
                pairs = [(a[-2] + ox, a[-1] + oy)] if kind == "A" else [(a[j] + ox, a[j + 1] + oy) for j in range(0, k, 2)]
                ctrl, end = pairs[:-1], pairs[-1]
            if kind == "M" and i == 0:
                x0, y0 = end
                pts.append(end)
            elif ctrl:
                c = [(x, y)] + ctrl + [end]
                for j in range(1, 13):                       # a Bezier curve of whatever degree
                    t, q = j / 12, c
                    while len(q) > 1:
                        q = [(p[0] + (r[0] - p[0]) * t, p[1] + (r[1] - p[1]) * t) for p, r in zip(q, q[1:])]
                    pts.append(q[0])
            else:
                pts.append(end)
            x, y = end
    return pts


def text_box(d):
    w, h = len(d["s"]) * d["size"] * 0.51 + 10, d["size"] * 1.25
    return d["x"] - w / 2, d["y"] - h / 2, d["x"] + w / 2, d["y"] + h / 2


def trace(d):
    """Points along everything one drawn thing puts on the board."""
    t = d["t"]
    if t == "text":
        x0, y0, x1, y1 = text_box(d)
        pts = [(x0 + (x1 - x0) * i / 8, y0 + (y1 - y0) * j / 3) for i in range(9) for j in range(4)]
        return pts + (_between([tuple(d["lead"][:2]), tuple(d["lead"][2:])]) if d.get("lead") else [])
    if t in ("line", "arrow", "rod"):
        return _between(list(zip(d["p"][::2], d["p"][1::2])))
    if t in ("coil", "wave"):
        x0, y0, x1, y1 = d["p"]
        n, k = math.hypot(x1 - x0, y1 - y0), d["w"] / 2
        ox, oy = -(y1 - y0) / n * k, (x1 - x0) / n * k
        return [q for s in (-1, 0, 1) for q in _between([(x0 + ox * s, y0 + oy * s), (x1 + ox * s, y1 + oy * s)])]
    if t == "rect":
        x, y, w, h = d["x"], d["y"], d["w"], d["h"]
        return _between([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)])
    if t in ("circle", "gear"):
        return _oval(d["x"], d["y"], d["r"], d["r"])
    if t == "oval":
        return _oval(d["x"], d["y"], d["rx"], d["ry"])
    if t == "curve":
        return _between(_path(d["d"]))
    return []


def bounds(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys)) if points else None


def _travel(moves, ident, pts):
    """The same points, and where moving takes them."""
    out = list(pts)
    for m in moves:
        if m.get("id") != ident:
            continue
        if m["t"] == "slide":
            out += [(x + m["dx"], y + m["dy"]) for x, y in pts]
        elif m["t"] in ("spin", "orbit"):
            for x, y in pts[::4]:
                out += _oval(m["x"], m["y"], math.hypot(x - m["x"], y - m["y"]), math.hypot(x - m["x"], y - m["y"]))[::3]
    return out


def place(steps, first):
    """Give every label from step `first` on its spot: beside its part, in the board, off everything else, nearest first. Other writing is moved only if it is on top of something."""
    shapes = [d for s in steps for d in s["draw"] if d["t"] in ("line", "arrow", "rod", "coil", "wave", "rect", "circle", "gear", "oval", "curve", "text") and not d.get("of")]
    moves = [d for s in steps for d in s["draw"] if d["t"] in ("slide", "spin", "orbit")]
    write = [d for n, s in enumerate(steps) if n >= first for d in s["draw"] if d["t"] == "text" and not d.get("of")]
    shapes = [d for d in shapes if not any(d is q for q in write)]
    traces = [(d, _travel(moves, d.get("id"), trace(d))) for d in shapes]
    busy = [p for _, pts in traces for p in pts]
    lines = {}
    for p in busy:
        lines.setdefault((int(p[0] // 50), int(p[1] // 50)), []).append(p)
    for d in shapes:                                         # a label doesn't go half over a solid part either
        if d.get("fill"):
            x0, y0, x1, y1 = bounds(trace(d))
            busy += [(x, y) for x in range(int(x0) + 10, int(x1), 24) for y in range(int(y0) + 10, int(y1), 20)] if (x1 - x0) * (y1 - y0) < 90000 else []
    cells = {}
    for p in busy:
        cells.setdefault((int(p[0] // 50), int(p[1] // 50)), []).append(p)

    def hits(x0, y0, x1, y1, cells=cells):
        return sum(1 for i in range(int(x0 // 50), int(x1 // 50) + 1) for j in range(int(y0 // 50), int(y1 // 50) + 1)
                   for x, y in cells.get((i, j), ()) if x0 <= x <= x1 and y0 <= y <= y1)
    for d in write:
        x0, y0, x1, y1 = text_box(d)
        x, y = min(((dx, dy) for dx in (0, -60, 60, -120, 120, -200, 200) for dy in (0, -30, 30, -60, 60, -100, 100, -150, 150)
                    if (dx, dy) == (0, 0) or x0 + dx > MARGIN and y0 + dy > MARGIN and x1 + dx < WIDE - MARGIN and y1 + dy < HIGH - MARGIN),
                   key=lambda m: 40 * hits(x0 + m[0], y0 + m[1], x1 + m[0], y1 + m[1], lines) + math.hypot(*m) * 0.4)
        d["x"], d["y"] = d["x"] + x, d["y"] + y
        for p in trace(d):
            for g in (cells, lines):
                g.setdefault((int(p[0] // 50), int(p[1] // 50)), []).append(p)
    for n, s in enumerate(steps):
        for d in s["draw"]:
            if not d.get("of"):
                continue
            if n >= first or "x" not in d:
                own = [p for q in shapes if q.get("id") == d["of"] and q["t"] != "text" for p in trace(q)]
                if not own:                                  # its part isn't there: under the drawing, rather than nowhere
                    own = [(530, 640)]
                bx0, by0, bx1, by1 = bounds(own)
                right, low = MAIN if bx0 < MAIN[0] - 100 and by0 < MAIN[1] - 60 else (WIDE - MARGIN, HIGH - MARGIN)
                best = None
                w, h = len(d["s"]) * d["size"] * 0.51 + 10, d["size"] * 1.25
                for gap in (16, 40, 70, 105, 150, 200, 260):
                    spots = [(x, by0 - gap - h / 2) for x in ((bx0 + bx1) / 2, bx0, bx1)] + [(x, by1 + gap + h / 2) for x in ((bx0 + bx1) / 2, bx0, bx1)]
                    spots += [(bx1 + gap + w / 2, y) for y in ((by0 + by1) / 2, by0, by1)] + [(bx0 - gap - w / 2, y) for y in ((by0 + by1) / 2, by0, by1)]
                    spots += [(x, (by0 + by1) / 2 + dy) for x in (bx1 + gap + w / 2, bx0 - gap - w / 2) for dy in (-160, -80, 80, 160)]
                    spots += [((bx0 + bx1) / 2 + dx, y) for y in (by0 - gap - h / 2, by1 + gap + h / 2) for dx in (-240, -120, 120, 240)]
                    if gap == 16 and bx1 - bx0 > w + 50 and by1 - by0 > h + 30:
                        spots.append(((bx0 + bx1) / 2, (by0 + by1) / 2))           # big enough to be written inside
                    for x, y in spots:
                        x0, y0, x1, y1 = x - w / 2, y - h / 2, x + w / 2, y + h / 2
                        if x0 < MARGIN or y0 < MARGIN or x1 > right or y1 > low:
                            continue
                        near = min(own, key=lambda p: math.hypot(max(x0 - p[0], 0, p[0] - x1), max(y0 - p[1], 0, p[1] - y1)))
                        a = (min(max(near[0], x0), x1), min(max(near[1], y0), y1))
                        away = math.hypot(near[0] - a[0], near[1] - a[1])
                        cross = 0
                        if away > 34:                        # a line back to its part: count what it would run across
                            for px, py in _between([a, near], 12)[1:-3]:
                                cross += hits(px - 8, py - 8, px + 8, py + 8) > 0
                        cost = 40 * hits(x0 - 8, y0 - 5, x1 + 8, y1 + 5) + 9 * cross + away * 0.5
                        if best is None or cost < best[0]:
                            best = (cost, x, y, a, near, away)
                    if best and best[0] < 30:
                        break
                _, d["x"], d["y"], a, near, away = best or (0, 530, 640, None, None, 0)
                d["x"], d["y"] = round(d["x"], 1), round(d["y"], 1)
                d.pop("lead", None)
                if away > 34:
                    k = 9 / away
                    d["lead"] = [round(v, 1) for v in (a[0] + (near[0] - a[0]) * k, a[1] + (near[1] - a[1]) * k, near[0] - (near[0] - a[0]) * k, near[1] - (near[1] - a[1]) * k)]
            for p in trace(d):
                cells.setdefault((int(p[0] // 50), int(p[1] // 50)), []).append(p)


def free(steps, kept=0):
    """The biggest empty rectangle left as (x, y, w, h). Everything left of `kept` counts as taken."""
    size = 40
    cols, rows = WIDE // size, HIGH // size
    taken = [[(c * size < kept) or c == 0 or r == 0 or c == cols - 1 or r == rows - 1 for c in range(cols)] for r in range(rows)]
    moves = [d for s in steps for d in s["draw"] if d["t"] in ("slide", "spin", "orbit")]
    for s in steps:
        for d in s["draw"]:
            if d["t"] == "text" and "x" not in d:
                continue
            pts = _travel(moves, d.get("id"), trace(d))
            if not pts:
                continue
            if d["t"] in ("rect", "circle", "gear", "oval", "curve", "coil", "wave", "text"):
                x0, y0, x1, y1 = bounds(pts)                 # the inside of a shape isn't room either
                pts = pts + [(x, y) for x in range(int(x0), int(x1) + 1, size // 2) for y in range(int(y0), int(y1) + 1, size // 2)]
            for x, y in pts:
                for px, py in ((x - 12, y - 12), (x + 12, y + 12)):
                    c, r = int(px // size), int(py // size)
                    if 0 <= c < cols and 0 <= r < rows:
                        taken[r][c] = True
    best, high = (0, 0, 0, 0, 0), [0] * cols
    for r in range(rows):
        high = [0 if taken[r][c] else high[c] + 1 for c in range(cols)]
        for c in range(cols):
            low = 99
            for c2 in range(c, cols):
                low = min(low, high[c2])
                if not low:
                    break
                area = low * (c2 - c + 1) * (min(low, c2 - c + 1) ** 0.5)          # a square is easier to draw in than a strip
                if area > best[0]:
                    best = (area, c, r - low + 1, c2 - c + 1, low)
    return tuple(v * size for v in best[1:])

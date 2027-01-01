"""PCB maker: say what the board should do, get a real two-layer board. The AI only chooses the parts and what connects to what;
this file places them, draws the copper, checks it and writes the files a board factory takes. Low voltage only, parts you solder by hand."""
import csv
import heapq
import html
import json
import math
import os
import random
import re
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(HERE, "data", "pcb")

STEP = 0.635                        # routing grid, a quarter of the 2.54 mm pin spacing
SNAP = 1.27                         # parts sit on this grid, so their pins land on it too
TRACK, POWER = 0.4, 1.0             # track widths, mm
CLEAR = 0.2                         # smallest gap between different copper (factories manage 0.127)
VIA, VIA_DRILL = 1.2, 0.6
EDGE = 0.5                          # copper stays this far inside the board
MARGIN = 6.5                        # from the parts to the board edge: room for the screw holes
HOLE_AT, HOLE, HEAD = 3.5, 3.2, 6.0             # M3 screw holes in the corners, and the room a screw head needs


# ================================================================== the parts ==
def _fp(pins, body, pad=1.7, drill=0.9, height=3.0, marks=(), round_body=False):
    return {"pins": pins, "body": body, "pad": pad, "drill": drill, "height": height, "marks": marks, "round": round_body}


def _row(names, pitch, x=0.0):
    return [(n, x, i * pitch) for i, n in enumerate(names)]


# From Arduino's own pinout drawing for the Nano (A000005), seen from the top with the USB socket at the top; rows 15.24 mm apart.
NANO_LEFT = ["D13", "3V3", "REF", "A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "5V", "RST", "GND", "VIN"]
NANO_RIGHT = ["D12", "D11", "D10", "D9", "D8", "D7", "D6", "D5", "D4", "D3", "D2", "GND", "RST", "RX0", "TX1"]
ALIAS = {"D0": "RX0", "D1": "TX1", "RX": "RX0", "TX": "TX1", "AREF": "REF", "RESET": "RST", "+5V": "5V", "+3V3": "3V3", "3.3V": "3V3",
         "D14": "A0", "D15": "A1", "D16": "A2", "D17": "A3", "D18": "A4", "D19": "A5"}          # other names for the same Nano pins
NAMED = {"header": ["1", "2"], "terminal": ["1", "2"], "transistor": ["E", "B", "C"], "regulator": ["IN", "GND", "OUT"], "mosfet": ["G", "D", "S"]}
TYPES = ("resistor", "capacitor", "electrolytic", "diode", "led", "button", "header", "terminal", "potentiometer",
         "transistor", "regulator", "mosfet", "dip", "nano")


def footprint(part):
    """-> pins [(name, x, y)] in mm around the part's origin, and what it looks like. Raises ValueError for a part it doesn't know."""
    kind, pins = part.get("type"), part.get("pins")
    if kind in ("resistor", "diode"):
        names = ("A", "K") if kind == "diode" else ("1", "2")
        marks = ("band",) if kind == "diode" else ()
        return _fp([(names[0], -5.08, 0.0), (names[1], 5.08, 0.0)], (-3.2, -1.3, 3.2, 1.3), height=2.6, marks=marks)
    if kind == "capacitor":
        return _fp([("1", -2.54, 0.0), ("2", 2.54, 0.0)], (-3.2, -1.4, 3.2, 1.4), height=5.0)
    if kind == "electrolytic":
        return _fp([("+", -1.27, 0.0), ("-", 1.27, 0.0)], (-3.3, -3.3, 3.3, 3.3), pad=1.6, drill=0.8, height=11.0, marks=("plus",), round_body=True)
    if kind == "led":
        return _fp([("A", -1.27, 0.0), ("K", 1.27, 0.0)], (-3.0, -3.0, 3.0, 3.0), pad=1.7, drill=0.9, height=8.0, marks=("plus",), round_body=True)
    if kind == "button":                                      # the usual 6 mm push button: the two A legs are joined inside it, and so are the two B
        return _fp([("A", -3.25, -2.25), ("A", 3.25, -2.25), ("B", -3.25, 2.25), ("B", 3.25, 2.25)], (-3.1, -3.1, 3.1, 3.1), pad=1.8, drill=1.1, height=5.0)
    if kind == "potentiometer":
        return _fp([("1", -2.54, 0.0), ("2", 0.0, 0.0), ("3", 2.54, 0.0)], (-4.8, -2.4, 4.8, 2.4), pad=1.7, drill=1.0, height=10.0)
    if kind == "header":
        names = [str(n) for n in (pins or NAMED[kind])]
        if not 1 <= len(names) <= 20:
            raise ValueError("a header can have 1 to 20 pins")
        return _fp(_row(names, 2.54), (-1.3, -1.3, 1.3, (len(names) - 1) * 2.54 + 1.3), pad=1.7, drill=1.0, height=8.5, marks=("names",))
    if kind == "terminal":
        names = [str(n) for n in (pins or NAMED[kind])]
        if len(names) not in (2, 3):
            raise ValueError("a screw terminal has 2 or 3 pins")
        return _fp(_row(names, 5.08), (-3.8, -2.6, 3.8, (len(names) - 1) * 5.08 + 2.6), pad=2.6, drill=1.3, height=10.0, marks=("names",))
    if kind in ("transistor", "regulator", "mosfet"):
        names = [str(n) for n in (pins or NAMED[kind])]
        if len(names) != 3:
            raise ValueError("a %s has 3 legs" % kind)
        if kind == "transistor":
            return _fp([(n, (i - 1) * 2.54, 0.0) for i, n in enumerate(names)], (-4.0, -2.0, 4.0, 2.0), pad=1.6, drill=0.8, height=5.0, marks=("legs",))
        return _fp([(n, (i - 1) * 2.54, 0.0) for i, n in enumerate(names)], (-5.2, -3.2, 5.2, 1.8), pad=1.9, drill=1.2, height=16.0, marks=("legs",))
    if kind == "dip":
        try:
            count = int(pins)
        except (TypeError, ValueError):
            count = 0
        if count not in (6, 8, 14, 16, 18, 20, 28):
            raise ValueError("a DIP chip needs its number of pins")
        half = count // 2
        high = (half - 1) * 2.54
        found = [(str(i + 1), -3.81, i * 2.54) for i in range(half)] + [(str(half + i + 1), 3.81, high - i * 2.54) for i in range(half)]
        return _fp(found, (-2.4, -1.6, 2.4, high + 1.6), pad=1.6, drill=0.8, height=4.0, marks=("pin1",))
    if kind == "nano":
        found = _row(NANO_LEFT, 2.54, -7.62) + _row(NANO_RIGHT, 2.54, 7.62)
        return _fp(found, (-9.0, -3.8, 9.0, 39.4), pad=1.7, drill=1.0, height=8.5, marks=("usb",))
    raise ValueError("I don't have a footprint for a %s" % kind)


def _turn(x, y, r):
    return ((x, y), (-y, x), (-x, -y), (y, -x))[r % 4]


def _box(b, r):
    pts = [_turn(x, y, r) for x, y in ((b[0], b[1]), (b[2], b[3]))]
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def _solid(fp):
    """Everything the part takes up: its body, its pads and the pin names printed beside it."""
    half = fp["pad"] / 2.0
    xs = [fp["body"][0], fp["body"][2]] + [p[1] - half for p in fp["pins"]] + [p[1] + half for p in fp["pins"]]
    ys = [fp["body"][1], fp["body"][3]] + [p[2] - half for p in fp["pins"]] + [p[2] + half for p in fp["pins"]]
    if "names" in fp["marks"]:
        xs.append(fp["body"][2] + 2.6)
    if "legs" in fp["marks"]:
        ys.append(3.6)
    return min(xs), min(ys), max(xs), max(ys)


def _area(fp, r):
    """The room a turned part needs, with space above it for its name."""
    x0, y0, x1, y1 = _box(_solid(fp), r)
    return x0, y0 - 1.8, x1, y1


# ================================================================== what the AI asked for ==
def check_design(design):
    """The parts and the wiring make sense? -> (parts, nets) ready to use. Raises ValueError saying what is wrong."""
    parts, seen = [], {}
    for raw in design.get("parts") or []:
        ref = str(raw.get("ref", "")).strip().upper()
        if not re.match(r"^[A-Z]{1,3}\d{0,3}$", ref) or ref in seen:
            raise ValueError("every part needs its own name like R1: %r" % ref)
        fp = footprint(raw)
        seen[ref] = {"ref": ref, "type": raw["type"], "value": str(raw.get("value", ""))[:24], "pins": raw.get("pins"), "fp": fp}
        parts.append(seen[ref])
    if not 1 <= len(parts) <= 30:
        raise ValueError("I can lay out 1 to 30 parts")
    nets, taken = [], {}
    for raw in design.get("nets") or []:
        name = str(raw.get("name", "")).strip()[:16] or "N%d" % (len(nets) + 1)
        pins = []
        for one in raw.get("pins") or []:
            ref, _, pin = str(one).strip().partition(".")
            ref = ref.upper()
            if ref not in seen:
                raise ValueError("net %s uses %s, which is not one of the parts" % (name, ref))
            if seen[ref]["type"] == "nano":
                pin = ALIAS.get(pin.upper(), pin)
            real = next((p[0] for p in seen[ref]["fp"]["pins"] if p[0].upper() == pin.upper()), None)
            if real is None:
                raise ValueError("%s has no pin called %s (it has %s)" % (ref, pin, ", ".join(dict.fromkeys(p[0] for p in seen[ref]["fp"]["pins"]))))
            if taken.get((ref, real), name) != name:
                raise ValueError("%s.%s is wired to two nets (%s and %s): make them one net" % (ref, real, taken[(ref, real)], name))
            if (ref, real) not in taken:
                taken[(ref, real)] = name
                pins.append((ref, real))
        if len(pins) >= 2:
            power = bool(raw.get("power")) or bool(re.match(r"^(?:gnd|vcc|vin|v\+|v[msdc]{1,2}|vbat|bat\+?|\+?\d+(?:\.\d)?v|power|motor.*)$", name, re.I))
            nets.append({"name": name, "pins": pins, "width": POWER if power else TRACK})
    if not nets:
        raise ValueError("nothing is wired together")
    loose = [p["ref"] for p in parts if not any(ref == p["ref"] for net in nets for ref, _ in net["pins"])]
    if loose:
        raise ValueError("%s is not wired to anything" % ", ".join(loose))
    return parts, nets


# ================================================================== where the parts go ==
def place(parts, nets, seed=0, gap=2.2, steps=14000):
    """Simulated annealing: parts that are wired together end up close, nothing overlaps, connectors go to the edge.
    -> {ref: (x, y, turn)}, or None if it couldn't pull the parts apart."""
    rnd = random.Random(seed)
    n = len(parts)
    index = {p["ref"]: i for i, p in enumerate(parts)}
    boxes = [[_area(p["fp"], r) for r in range(4)] for p in parts]
    spots = [[{name: _turn(x, y, r) for name, x, y in p["fp"]["pins"]} for r in range(4)] for p in parts]
    wires = [[(index[ref], pin) for ref, pin in net["pins"]] for net in nets]
    mine = [[k for k, w in enumerate(wires) if any(i == j for j, _ in w)] for i in range(n)]
    edge = [p["type"] in ("header", "terminal") for p in parts]
    side = math.sqrt(sum((b[0][2] - b[0][0] + gap) * (b[0][3] - b[0][1] + gap) for b in boxes)) * 1.3
    state = []
    x = y = tall = 0.0
    for i in range(n):                                    # start in rows, nothing on top of anything
        b = boxes[i][0]
        w, h = b[2] - b[0] + gap, b[3] - b[1] + gap
        if x + w > side and x > 0:
            x, y, tall = 0.0, y + tall, 0.0
        state.append([_snap(x - b[0]), _snap(y - b[1]), 0])
        x, tall = x + w, max(tall, h)

    def rect(i):
        x, y, r = state[i]
        b = boxes[i][r]
        return x + b[0], y + b[1], x + b[2], y + b[3]
    rects = [rect(i) for i in range(n)]

    def wire(k):
        xs, ys = [], []
        for i, pin in wires[k]:
            dx, dy = spots[i][state[i][2]][pin]
            xs.append(state[i][0] + dx)
            ys.append(state[i][1] + dy)
        return (max(xs) - min(xs)) + (max(ys) - min(ys))
    lengths = [wire(k) for k in range(len(wires))]

    def clash(i):
        a, total = rects[i], 0.0
        for j in range(n):
            if j != i:
                b = rects[j]
                w = min(a[2], b[2]) - max(a[0], b[0]) + gap
                h = min(a[3], b[3]) - max(a[1], b[1]) + gap
                if w > 0 and h > 0:
                    total += w * h + 2.0
        return total

    def around():
        x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
        x1, y1 = max(r[2] for r in rects), max(r[3] for r in rects)
        far = sum(min(rects[i][0] - x0, rects[i][1] - y0, x1 - rects[i][2], y1 - rects[i][3]) for i in range(n) if edge[i])
        w, h = x1 - x0, y1 - y0
        return (w + h) * 3.0 + abs(w - h) * 0.3 + far * 2.0
    frame = around()
    heat, cool = 30.0, (0.02 / 30.0) ** (1.0 / steps)
    for _ in range(steps):
        i = rnd.randrange(n)
        j = rnd.randrange(n) if rnd.random() < 0.15 else i
        moved = {i, j}
        old = [(k, list(state[k]), rects[k]) for k in moved]
        nets_moved = set(mine[i]) | set(mine[j])
        before = sum(lengths[k] for k in nets_moved) + sum(clash(k) for k in moved) * 8.0 + frame
        if j != i:
            state[i][:2], state[j][:2] = state[j][:2], state[i][:2]
        elif rnd.random() < 0.2:
            state[i][2] = (state[i][2] + rnd.choice((1, 2, 3))) % 4
        else:
            reach = max(1.27, min(side, heat * 2.0))
            state[i][0] = _snap(state[i][0] + rnd.uniform(-reach, reach))
            state[i][1] = _snap(state[i][1] + rnd.uniform(-reach, reach))
        for k in moved:
            rects[k] = rect(k)
        new_lengths = {k: wire(k) for k in nets_moved}
        new_frame = around()
        after = sum(new_lengths.values()) + sum(clash(k) for k in moved) * 8.0 + new_frame
        if after <= before or rnd.random() < math.exp((before - after) / heat):
            for k, v in new_lengths.items():
                lengths[k] = v
            frame = new_frame
        else:
            for k, s, r in old:
                state[k], rects[k] = s, r
        heat *= cool
    for i in range(n):
        for j in range(i + 1, n):
            a, b = rects[i], rects[j]
            if min(a[2], b[2]) - max(a[0], b[0]) > -0.4 and min(a[3], b[3]) - max(a[1], b[1]) > -0.4:
                return None
    return {p["ref"]: tuple(state[i]) for i, p in enumerate(parts)}


def _snap(v):
    return round(v / SNAP) * SNAP


# ================================================================== the board ==
def lay_out(parts, nets, where):
    """Puts the placed parts on a board with its corner at 0,0: every pad with its net, and the screw holes."""
    boxes = []
    for p in parts:
        x, y, r = where[p["ref"]]
        b = _area(p["fp"], r)
        boxes.append((x + b[0], y + b[1], x + b[2], y + b[3]))
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    dx, dy = _snap(MARGIN - x0 + SNAP / 2), _snap(MARGIN - y0 + SNAP / 2)
    wide = math.ceil((max(b[2] for b in boxes) + dx + MARGIN) / STEP) * STEP
    high = math.ceil((max(b[3] for b in boxes) + dy + MARGIN) / STEP) * STEP
    net_of = {(ref, pin): net["name"] for net in nets for ref, pin in net["pins"]}
    placed, pads = [], []
    for p in parts:
        x, y, r = where[p["ref"]]
        x, y = x + dx, y + dy
        placed.append(dict(p, x=x, y=y, turn=r))
        for k, (name, px, py) in enumerate(p["fp"]["pins"]):
            tx, ty = _turn(px, py, r)
            pads.append({"ref": p["ref"], "pin": name, "x": round(x + tx, 4), "y": round(y + ty, 4), "size": p["fp"]["pad"],
                         "drill": p["fp"]["drill"], "net": net_of.get((p["ref"], name), "%s.%s.%d" % (p["ref"], name, k))})
    holes = [(x, y) for x in (HOLE_AT, wide - HOLE_AT) for y in (HOLE_AT, high - HOLE_AT)]
    return {"w": wide, "h": high, "parts": placed, "nets": nets, "pads": pads, "holes": holes, "tracks": [], "vias": []}


# ================================================================== drawing the copper ==
def _mark(grid, cols, rows, x1, y1, x2, y2, reach):
    """Blocks every grid point closer than `reach` to the segment (a point is a segment of no length)."""
    for gy in range(max(0, int((min(y1, y2) - reach) / STEP)), min(rows, int((max(y1, y2) + reach) / STEP) + 2)):
        for gx in range(max(0, int((min(x1, x2) - reach) / STEP)), min(cols, int((max(x1, x2) + reach) / STEP) + 2)):
            if _to_segment(gx * STEP, gy * STEP, x1, y1, x2, y2) < reach - 1e-9:
                grid[gy * cols + gx] = 1


def _to_segment(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    long = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / long)) if long else 0.0
    return math.hypot(px - x1 - t * dx, py - y1 - t * dy)


def _blocked(board, net, half, cols, rows):
    """For copper of half-width `half` belonging to `net`: the grid points it must not use, on the top and the bottom."""
    grids = [bytearray(cols * rows), bytearray(cols * rows)]
    keep = half + CLEAR + 0.05
    inside = EDGE + half
    for g in grids:
        for gy in range(rows):
            for gx in range(cols):
                x, y = gx * STEP, gy * STEP
                if x < inside or y < inside or x > board["w"] - inside or y > board["h"] - inside:
                    g[gy * cols + gx] = 1
        for hx, hy in board["holes"]:
            _mark(g, cols, rows, hx, hy, hx, hy, HEAD / 2.0 + half)
        for pad in board["pads"]:
            if pad["net"] != net:
                _mark(g, cols, rows, pad["x"], pad["y"], pad["x"], pad["y"], pad["size"] / 2.0 + keep)
    for t in board["tracks"]:
        if t["net"] != net:
            _mark(grids[t["layer"]], cols, rows, t["x1"], t["y1"], t["x2"], t["y2"], t["w"] / 2.0 + keep)
    for v in board["vias"]:
        if v["net"] != net:
            for g in grids:
                _mark(g, cols, rows, v["x"], v["y"], v["x"], v["y"], VIA / 2.0 + keep)
    return grids


MOVES = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)]


def _search(tracks_grid, via_grid, cols, rows, starts, goals, goal_xy):
    """A* over two layers. starts and goals are sets of (gx, gy, layer). -> list of them from a start to a goal, or None."""
    gx0, gy0 = goal_xy

    def guess(x, y):
        a, b = abs(x - gx0), abs(y - gy0)
        return max(a, b) + 0.414 * min(a, b)
    best = {s: 0.0 for s in starts}
    came = {}
    heap = [(guess(s[0], s[1]), 0.0, s) for s in starts]
    heapq.heapify(heap)
    while heap:
        _, cost, here = heapq.heappop(heap)
        if cost > best[here]:
            continue
        if here in goals:
            path = [here]
            while path[-1] in came:
                path.append(came[path[-1]])
            return path[::-1]
        x, y, z = here
        grid = tracks_grid[z]
        prev = came.get(here)
        steps = []
        for dx, dy, price in MOVES:
            nx, ny = x + dx, y + dy
            if not (0 <= nx < cols and 0 <= ny < rows) or grid[ny * cols + nx]:
                continue
            if dx and dy and (grid[y * cols + nx] or grid[ny * cols + x]):       # no squeezing round a corner
                continue
            if prev and prev[2] == z and (dx, dy) != (x - prev[0], y - prev[1]):
                price += 0.2                                  # straight lines look better and read better
            steps.append(((nx, ny, z), price))
        if not via_grid[0][y * cols + x] and not via_grid[1][y * cols + x] and not tracks_grid[1 - z][y * cols + x]:
            steps.append(((x, y, 1 - z), 14.0))
        for there, price in steps:
            total = cost + price
            if total < best.get(there, 1e18):
                best[there] = total
                came[there] = here
                heapq.heappush(heap, (total + guess(there[0], there[1]), total, there))
    return None


def _pad_cells(pad, cols, rows):
    """Grid points well inside a pad, on both layers."""
    r = max(pad["size"] * 0.3, STEP * 0.75)
    found = []
    for gy in range(int((pad["y"] - r) / STEP), int((pad["y"] + r) / STEP) + 2):
        for gx in range(int((pad["x"] - r) / STEP), int((pad["x"] + r) / STEP) + 2):
            if 0 <= gx < cols and 0 <= gy < rows and math.hypot(gx * STEP - pad["x"], gy * STEP - pad["y"]) <= r:
                found.append((gx, gy))
    return [(gx, gy, z) for gx, gy in found for z in (0, 1)]


def route_net(board, net):
    """Joins all the pins of one net. -> True, or False when there is no way through."""
    cols, rows = int(round(board["w"] / STEP)) + 1, int(round(board["h"] / STEP)) + 1
    half = net["width"] / 2.0
    tracks_grid = _blocked(board, net["name"], half, cols, rows)
    via_grid = _blocked(board, net["name"], VIA / 2.0, cols, rows)
    groups = [[p for p in board["pads"] if (p["ref"], p["pin"]) == pin] for pin in net["pins"]]     # legs joined inside a part count as one
    cell_pad = {}
    for group in groups:
        for pad in group:
            for c in _pad_cells(pad, cols, rows):
                cell_pad[c] = pad
    tree = {c for c, pad in cell_pad.items() if (pad["ref"], pad["pin"]) == net["pins"][0]}
    left = list(range(1, len(groups)))
    while left:
        at = [(cell_pad[c]["x"], cell_pad[c]["y"]) for c in tree if c in cell_pad]
        k = min(left, key=lambda i: min(math.hypot(p["x"] - x, p["y"] - y) for p in groups[i] for x, y in at))
        left.remove(k)
        goals = {c for c, pad in cell_pad.items() if (pad["ref"], pad["pin"]) == net["pins"][k]}
        aim = (int(round(groups[k][0]["x"] / STEP)), int(round(groups[k][0]["y"] / STEP)))
        path = _search(tracks_grid, via_grid, cols, rows, tree, goals, aim)
        if path is None:
            return False
        _lay(board, net, path, cell_pad)
        tree |= set(path) | goals
    return True


def _lay(board, net, path, cell_pad):
    """Turns a path of grid points into straight tracks and vias, ending on the middle of the pads."""
    def seg(a, b, layer):
        if math.hypot(a[0] - b[0], a[1] - b[1]) > 1e-6:
            board["tracks"].append({"net": net["name"], "layer": layer, "w": net["width"],
                                    "x1": round(a[0], 4), "y1": round(a[1], 4), "x2": round(b[0], 4), "y2": round(b[1], 4)})
    xy = lambda c: (c[0] * STEP, c[1] * STEP)
    for end, cell in (("a", path[0]), ("b", path[-1])):
        pad = cell_pad.get(cell)
        if pad:
            seg((pad["x"], pad["y"]), xy(cell), cell[2])
    start, way = 0, None
    for i in range(1, len(path)):
        a, b = path[i - 1], path[i]
        step = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        if step[2]:
            seg(xy(path[start]), xy(a), a[2])
            board["vias"].append({"net": net["name"], "x": round(a[0] * STEP, 4), "y": round(a[1] * STEP, 4)})
            start, way = i, None
        elif way is None:
            way = step
        elif step != way:
            seg(xy(path[start]), xy(a), a[2])
            start, way = i - 1, step
    seg(xy(path[start]), xy(path[-1]), path[-1][2])


def route(board, tries=6):
    """All the nets; one that gets boxed in goes to the front of the queue and everything is drawn again."""
    def size(net):
        pts = [(p["x"], p["y"]) for p in board["pads"] if p["net"] == net["name"]]
        return max(x for x, _ in pts) - min(x for x, _ in pts) + max(y for _, y in pts) - min(y for _, y in pts)
    order = sorted(board["nets"], key=size)
    for _ in range(tries):
        board["tracks"], board["vias"] = [], []
        failed = next((net for net in order if not route_net(board, net)), None)
        if failed is None:
            return True
        if order[0] is failed:
            return False
        order.remove(failed)
        order.insert(0, failed)
    return False


# ================================================================== checking the copper ==
def _cross(a, b, c, d):
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def _apart(a, b):
    """Distance between the edges of two pieces of copper (x1, y1, x2, y2, half-width)."""
    if _cross(a[:2], a[2:4], b[:2], b[2:4]):
        return -a[4] - b[4]
    return min(_to_segment(a[0], a[1], *b[:4]), _to_segment(a[2], a[3], *b[:4]),
               _to_segment(b[0], b[1], *a[:4]), _to_segment(b[2], b[3], *a[:4])) - a[4] - b[4]


def check_board(board):
    """A second opinion that doesn't trust the router: every net is in one piece, and different nets never come closer than CLEAR.
    -> list of what is wrong (empty when it's good)."""
    copper = []                                            # (layers, x1, y1, x2, y2, half, net, pin or None)
    for p in board["pads"]:
        copper.append(((0, 1), (p["x"], p["y"], p["x"], p["y"], p["size"] / 2.0), p["net"], (p["ref"], p["pin"])))
    for v in board["vias"]:
        copper.append(((0, 1), (v["x"], v["y"], v["x"], v["y"], VIA / 2.0), v["net"], None))
    for t in board["tracks"]:
        copper.append(((t["layer"],), (t["x1"], t["y1"], t["x2"], t["y2"], t["w"] / 2.0), t["net"], None))
    wrong = []
    parent = list(range(len(copper)))

    def top(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, (la, a, na, _) in enumerate(copper):
        x0, x1 = min(a[0], a[2]) - a[4] - CLEAR, max(a[0], a[2]) + a[4] + CLEAR
        y0, y1 = min(a[1], a[3]) - a[4] - CLEAR, max(a[1], a[3]) + a[4] + CLEAR
        if x0 + CLEAR < 0 or y0 + CLEAR < 0 or x1 - CLEAR > board["w"] or y1 - CLEAR > board["h"]:
            wrong.append("copper of %s is off the board" % na)
        for j in range(i + 1, len(copper)):
            lb, b, nb, _ = copper[j]
            if max(b[0], b[2]) + b[4] < x0 or min(b[0], b[2]) - b[4] > x1 or max(b[1], b[3]) + b[4] < y0 or min(b[1], b[3]) - b[4] > y1:
                continue
            if not set(la) & set(lb):
                continue
            gap = _apart(a, b)
            if na != nb and gap < CLEAR - 1e-6:
                wrong.append("%s and %s are %.2f mm apart" % (na, nb, gap))
            elif na == nb and gap < -0.01:
                parent[top(i)] = top(j)
    for net in board["nets"]:
        for pin in net["pins"]:                            # legs joined inside the part
            same = [i for i, c in enumerate(copper) if c[3] == pin]
            for i in same[1:]:
                parent[top(i)] = top(same[0])
        ends = {top(i) for i, c in enumerate(copper) if c[2] == net["name"] and c[3] is not None}
        if len(ends) > 1:
            wrong.append("%s is in %d pieces" % (net["name"], len(ends)))
    return wrong


def build(design, seconds=40.0):
    """The whole job: -> a checked board. Raises ValueError when it can't."""
    parts, nets = check_design(design)
    started, wrong = time.monotonic(), None
    for attempt in range(12):
        gap = 2.2 + 0.45 * attempt                          # a tight board first; more room between parts if the tracks don't fit
        where = place(parts, nets, seed=attempt, gap=gap)
        if where:
            board = lay_out(parts, nets, where)
            if route(board):
                wrong = check_board(board)
                if not wrong:
                    return board
        if time.monotonic() - started > seconds:
            break
    raise ValueError("I couldn't fit all the connections on two layers. Try fewer parts, or split it into two boards.")


# ================================================================== the writing on the board ==
# a tiny line font on a grid 2 wide and 4 tall: each run is x,y pairs joined by lines
FONT = {
    "A": "0401102124|0222", "B": "000414231202|00102112", "C": "211001031423", "D": "00102123140400", "E": "20000424|0212", "F": "200004|0212",
    "G": "2110010314232212", "H": "0004|2024|0222", "I": "0020|1014|0424", "J": "20231403", "K": "0004|200224", "L": "000424", "M": "0400122024",
    "N": "04002420", "O": "10212314030110", "P": "040010211202", "Q": "10212314030110|1324", "R": "040010211202|1224", "S": "21100112231403",
    "T": "0020|1014", "U": "0003142320", "V": "001420", "W": "0004122420", "X": "0024|2004", "Y": "001220|1214", "Z": "00200424",
    "0": "10212314030110", "1": "011014|0424", "2": "011021220424", "3": "01102112|12231403", "4": "100222|2024", "5": "20000212231404",
    "6": "2110010314231202", "7": "002014", "8": "1021120110|1223140312", "9": "2212011021231403",
    "+": "1113|0222", "-": "0222", ".": "1314", "_": "0424", "/": "0420", "?": "01102112|1314",
}


def strokes(text, x, y, high=1.2, centre=True):
    """The text as line segments, `high` mm tall with its top at y."""
    u = high / 4.0
    text = text.upper()
    if centre:
        x -= (len(text) * 3 - 1) * u / 2.0
    out = []
    for i, ch in enumerate(text):
        for run in FONT.get(ch, "").split("|"):
            pts = [(x + (i * 3 + int(run[k])) * u, y + int(run[k + 1]) * u) for k in range(0, len(run) - 1, 2)]
            out += [(a, b) for a, b in zip(pts, pts[1:])]
    return out


def silk(board):
    """-> the white printing: line segments ((x1, y1), (x2, y2))."""
    out = []
    for p in board["parts"]:
        fp, r = p["fp"], p["turn"]
        at = lambda x, y: tuple(a + b for a, b in zip((p["x"], p["y"]), _turn(x, y, r)))
        x0, y0, x1, y1 = fp["body"]
        if fp["round"]:
            ring = [at((x0 + x1) / 2 + math.cos(i * math.pi / 12) * (x1 - x0) / 2, (y0 + y1) / 2 + math.sin(i * math.pi / 12) * (y1 - y0) / 2) for i in range(25)]
        else:
            ring = [at(x0, y0), at(x1, y0), at(x1, y1), at(x0, y1), at(x0, y0)]
        out += list(zip(ring, ring[1:]))
        if "band" in fp["marks"]:
            out.append((at(x1 - 1.0, y0), at(x1 - 1.0, y1)))
        if "pin1" in fp["marks"]:
            out += [(at(-0.8, y0), at(0.0, y0 + 0.9)), (at(0.0, y0 + 0.9), at(0.8, y0))]
        if "usb" in fp["marks"]:
            out += list(zip(*[[at(*q) for q in ((-3.8, y0), (-3.8, y0 + 5.0), (3.8, y0 + 5.0), (3.8, y0))][k:] for k in (0, 1)]))
        room = _area(fp, r)
        out += strokes(p["ref"], p["x"] + (room[0] + room[2]) / 2.0, p["y"] + room[1] + 0.2)
        if "plus" in fp["marks"]:                            # beside the leg that takes the plus side
            name, px, py = fp["pins"][0]
            x, y = at(px, py - 1.9)
            out += strokes("+", x, y - 0.5, 1.0)
        if "names" in fp["marks"]:                            # beside each pin of a connector
            for name, px, py in fp["pins"]:
                word = name[:4]
                if r in (1, 3):                               # a row lying flat: the names go beside it, centred on their pins
                    x, y = at(fp["body"][2] + 1.0, py)
                    out += strokes(word, x, y - 0.4, 0.8)
                else:
                    x, y = at(fp["body"][2] + 0.4, py)
                    out += strokes(word, x if r == 0 else x - (len(word) * 3 - 1) * 0.2, y - 0.4, 0.8, centre=False)
        if "legs" in fp["marks"]:
            for name, px, py in fp["pins"]:
                x, y = at(px, 2.8)
                out += strokes(name[:3], x, y - 0.4, 0.8)
    return [(a, b) for a, b in out if all(0.2 < q[0] < board["w"] - 0.2 and 0.2 < q[1] < board["h"] - 0.2 for q in (a, b))]


# ================================================================== the files ==
def _gerber(board, shapes):
    """shapes: ("pad", x, y, size) or ("line", x1, y1, x2, y2, width). Gerber counts y upwards, so it is turned over here."""
    sizes = sorted({round(s[3] if s[0] == "pad" else s[5], 4) for s in shapes})
    code = {d: 10 + i for i, d in enumerate(sizes)}
    at = lambda x, y: "X%dY%d" % (round(x * 1e6), round((board["h"] - y) * 1e6))
    out = ["G04 EDITH*", "%FSLAX46Y46*%", "%MOMM*%", "%LPD*%", "G01*"]
    out += ["%%ADD%dC,%.4f*%%" % (code[d], d) for d in sizes]
    for s in shapes:
        if s[0] == "pad":
            out += ["D%d*" % code[round(s[3], 4)], at(s[1], s[2]) + "D03*"]
        else:
            out += ["D%d*" % code[round(s[5], 4)], at(s[1], s[2]) + "D02*", at(s[3], s[4]) + "D01*"]
    return "\n".join(out + ["M02*", ""])


def _drill(board, holes):
    """Excellon: holes is a list of (x, y, diameter)."""
    sizes = sorted({d for _, _, d in holes})
    out = ["M48", "METRIC,TZ"] + ["T%dC%.3f" % (i + 1, d) for i, d in enumerate(sizes)] + ["%", "G90", "G05"]
    for i, d in enumerate(sizes):
        out.append("T%d" % (i + 1))
        out += ["X%.3fY%.3f" % (x, board["h"] - y) for x, y, dd in holes if dd == d]
    return "\n".join(out + ["M30", ""])


def gerbers(board, name):
    """-> {file name: text}: what a board factory needs."""
    copper = []
    for layer in (0, 1):
        shapes = [("pad", p["x"], p["y"], p["size"]) for p in board["pads"]] + [("pad", v["x"], v["y"], VIA) for v in board["vias"]]
        shapes += [("line", t["x1"], t["y1"], t["x2"], t["y2"], t["w"]) for t in board["tracks"] if t["layer"] == layer]
        copper.append(_gerber(board, shapes))
    mask = _gerber(board, [("pad", p["x"], p["y"], p["size"] + 0.1) for p in board["pads"]] + [("pad", x, y, HOLE) for x, y in board["holes"]])
    ink = _gerber(board, [("line", a[0], a[1], b[0], b[1], 0.15) for a, b in silk(board)])
    w, h = board["w"], board["h"]
    edge = _gerber(board, [("line", a, b, c, d, 0.1) for a, b, c, d in ((0, 0, w, 0), (w, 0, w, h), (w, h, 0, h), (0, h, 0, 0))])
    plated = [(p["x"], p["y"], p["drill"]) for p in board["pads"]] + [(v["x"], v["y"], VIA_DRILL) for v in board["vias"]]
    return {name + "-F_Cu.gtl": copper[0], name + "-B_Cu.gbl": copper[1], name + "-F_Mask.gts": mask, name + "-B_Mask.gbs": mask,
            name + "-F_Silkscreen.gto": ink, name + "-Edge_Cuts.gko": edge, name + "-PTH.drl": _drill(board, plated),
            name + "-NPTH.drl": _drill(board, [(x, y, HOLE) for x, y in board["holes"]])}


def real_size_page(board, title, notes=()):
    """A page that prints at true size: lay your parts on the paper before paying for the board."""
    rows = ['<rect x="0" y="0" width="%.3f" height="%.3f" fill="none" stroke="#000" stroke-width="0.2"/>' % (board["w"], board["h"])]
    rows += ['<line x1="%.3f" y1="%.3f" x2="%.3f" y2="%.3f" stroke="#444" stroke-width="0.15"/>' % (a + b) for a, b in silk(board)]
    for p in board["pads"]:
        rows.append('<circle cx="%.3f" cy="%.3f" r="%.3f" fill="none" stroke="#000" stroke-width="0.2"/>' % (p["x"], p["y"], p["size"] / 2))
        rows.append('<circle cx="%.3f" cy="%.3f" r="%.3f" fill="#000"/>' % (p["x"], p["y"], p["drill"] / 2))
    rows += ['<circle cx="%.3f" cy="%.3f" r="%.3f" fill="none" stroke="#000" stroke-width="0.2"/>' % (x, y, HOLE / 2) for x, y in board["holes"]]
    said = "".join("<li>%s</li>" % html.escape(str(n)) for n in notes)
    title = html.escape(title)
    return ('<!doctype html><meta charset="utf-8"><title>%s</title><style>body{font:14px system-ui,sans-serif;margin:12mm}</style>'
            '<h3>%s: %.1f &times; %.1f mm</h3><p>Print at 100%% (not &ldquo;fit to page&rdquo;), then stand your parts on the holes to check they fit.</p><ul>%s</ul>'
            '<svg width="%.3fmm" height="%.3fmm" viewBox="0 0 %.3f %.3f">%s</svg>'
            % (title, title, board["w"], board["h"], said, board["w"], board["h"], board["w"], board["h"], "".join(rows)))


def model(board):
    """The board and its parts as blocks, for the 3D window: one named object each, in millimetres, height upwards (z)."""
    out, count = [], [0]

    def block(name, x0, y0, x1, y1, z0, z1):
        out.append("o " + name)
        for z in (z0, z1):
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                out.append("v %.3f %.3f %.3f" % (x, board["h"] - y, z))
        n = count[0]
        for f in ((1, 2, 3, 4), (5, 8, 7, 6), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 8, 4), (4, 8, 5, 1)):
            out.append("f " + " ".join(str(n + i) for i in f))
        count[0] += 8
    block("Board", 0, 0, board["w"], board["h"], 0.0, 1.6)
    for p in board["parts"]:
        b = _box(p["fp"]["body"], p["turn"])
        low = 4.0 if p["type"] == "nano" else 1.6
        block(p["ref"], p["x"] + b[0], p["y"] + b[1], p["x"] + b[2], p["y"] + b[3], low, low + p["fp"]["height"] * (0.3 if p["type"] == "nano" else 1.0))
    return "\n".join(out + [""])


def picture(board, path, wide=768, high=328):
    """A picture of the board for the card."""
    import vo_gfx as gfx
    tall = board["h"] > board["w"] * 1.3                   # a tall board is shown lying down (turned, not mirrored)
    bw, bh = (board["h"], board["w"]) if tall else (board["w"], board["h"])
    k = min((wide - 24) / bw, (high - 24) / bh)
    ox, oy = (wide - bw * k) / 2.0, (high - bh * k) / 2.0

    def at(x, y):
        if tall:
            x, y = y, board["w"] - x
        return ox + x * k, oy + y * k
    cv = gfx.Canvas(wide, high, 1.0)
    colour = lambda r, g, b, a=1.0: gfx.argb(r, g, b, a)

    def line(a, b, w, c):
        path_ = cv.new_path()
        (x1, y1), (x2, y2) = at(*a), at(*b)
        gfx.gp.GdipAddPathLine(path_, x1, y1, x2, y2)
        cv.stroke_path(path_, c, max(1.0, w * k), round_cap=True)
        cv.del_path(path_)

    def dot(x, y, d, c):
        px, py = at(x, y)
        cv.fill_ellipse(px - d * k / 2.0, py - d * k / 2.0, d * k, d * k, c)
    cv.fill_rect(0, 0, wide, high, colour(20, 22, 26))
    cv.fill_round_rect(ox, oy, bw * k, bh * k, 10, colour(14, 78, 52))
    for layer, shade in ((1, colour(32, 100, 150)), (0, colour(48, 156, 96))):
        for t in board["tracks"]:
            if t["layer"] == layer:
                line((t["x1"], t["y1"]), (t["x2"], t["y2"]), t["w"], shade)
    for v in board["vias"]:
        dot(v["x"], v["y"], VIA, colour(190, 196, 204))
        dot(v["x"], v["y"], VIA_DRILL, colour(12, 40, 30))
    for a, b in silk(board):
        line(a, b, 0.18, colour(236, 240, 244, 0.92))
    for p in board["pads"]:
        dot(p["x"], p["y"], p["size"], colour(222, 178, 82))
        dot(p["x"], p["y"], p["drill"], colour(20, 22, 26))
    for x, y in board["holes"]:
        dot(x, y, HEAD - 1.0, colour(210, 214, 220))
        dot(x, y, HOLE, colour(20, 22, 26))
    cv.save_png(path)
    cv.close()
    return path


def save(design, board, folder=None):
    """A new folder for this board (an older one is never written over). -> {"folder", "zip", "page", "model", "parts"}."""
    folder = folder or FOLDER
    base = "_".join(re.sub(r"[^A-Za-z0-9 ]+", " ", str(design.get("name", ""))).split()[:4]) or "Board"
    for n in range(1, 1000):
        name = base if n == 1 else "%s_%d" % (base, n)
        where = os.path.join(folder, name)
        if not os.path.exists(where):
            os.makedirs(where)
            break
    else:
        raise OSError("too many boards of that name")
    made = {"folder": where, "zip": os.path.join(where, name + "-order.zip"), "page": os.path.join(where, name + "-real-size.html"),
            "model": os.path.join(where, name + "-3d.obj"), "parts": os.path.join(where, name + "-parts.csv")}
    with zipfile.ZipFile(made["zip"], "w", zipfile.ZIP_DEFLATED) as z:
        for filename, text in gerbers(board, name).items():
            z.writestr(filename, text)
    with open(made["page"], "w", encoding="utf-8") as f:
        f.write(real_size_page(board, str(design.get("name") or "Board"), design.get("notes") or []))
    with open(made["model"], "w", encoding="utf-8") as f:
        f.write(model(board))
    with open(made["parts"], "w", encoding="utf-8", newline="") as f:
        rows = csv.writer(f)
        rows.writerow(["Part", "Type", "Value", "Connected pins"])
        for p in board["parts"]:
            joined = ["%s=%s" % (pin, net["name"]) for net in board["nets"] for ref, pin in net["pins"] if ref == p["ref"]]
            rows.writerow([p["ref"], p["type"], p["value"], ", ".join(joined)])
    with open(os.path.join(folder, "last.json"), "w", encoding="utf-8") as f:
        json.dump(design, f)
    return made


# ================================================================== asking for one ==
_THING = r"(?:pcb|printed circuit board|circuit board)"
_NEW = re.compile(r"\b(?:design|make|create|build|lay ?out|generate|draw|need|want)\b(?:\s+\w+){0,4}?\s+(?:a |an |the |me |my |new |another )*(?:\w+\s+){0,3}?" + _THING + r"\b"
                  r"|^\W*(?:can you |could you |please )?(?:design|make|create) (?:me )?(?:a |the )?circuit\b"
                  r"|^\W*" + _THING + r" (?:for|with|that)\b", re.I)
_ASKING = re.compile(r"^\W*(?:what|how|why|when|where|who|is|are|does|do)\b", re.I)
_CHANGE = re.compile(r"^\W*(?:(?:ok(?:ay)?|now|also|and|can you|could you|please)\b[, ]*)*"
                     r"(?:(?:add|remove|change|replace|swap|use|put|delete|take out)\b.*\b(?:board|pcb)\b|make (?:the|my|this|that) (?:board|pcb)\b)", re.I)
_MAINS = re.compile(r"\bmains\b|\b(?:110|120|220|230|240) ?v(?:olts?)?\b|\bwall (?:outlet|socket|power)\b|\bac power\b|\bhousehold (?:power|current)\b", re.I)

ASK = ("You design simple low-voltage circuit boards for a student; the parts are soldered by hand. Reply with only JSON, no other words:\n"
       '{"name": "two to four words", "about": "one plain sentence on what it does", '
       '"parts": [{"ref": "R1", "type": "resistor", "value": "330"}], "nets": [{"name": "GND", "pins": ["J1.GND", "R1.2"], "power": true}], '
       '"notes": ["the most important thing the student must know, under 90 characters"]}\n'
       "Part types and their pin names: resistor 1,2; capacitor 1,2; electrolytic +,-; diode A,K; led A,K; button A,B; "
       "potentiometer 1,2,3 (2 is the wiper); header (give \"pins\": a list of up to 20 names, e.g. [\"SIG\",\"5V\",\"GND\"]); "
       "terminal (screw terminal, \"pins\": 2 or 3 names); transistor (TO-92), mosfet (TO-220) and regulator (TO-220): give \"pins\" as the leg "
       "names in order, left to right seen from the flat front, for that exact part in value; dip (give \"pins\": 6, 8, 14, 16, 18, 20 or 28; "
       "pins are numbers); nano (Arduino Nano: D2-D13, TX1, RX0, A0-A7, 5V, 3V3, GND, VIN, RST, REF).\n"
       "Rules: every pin that must be connected is in a net, and every part is in at least one net. Every LED has its own series resistor. "
       "Servos, motors, sensors, batteries and anything off the board plug into a header or terminal; a servo plug is SIG, 5V, GND in that order. "
       "A coil gets a diode across it. Each chip gets 100 nF across its supply. Do not power motors or servos from an Arduino pin or its 5V "
       "regulator: give them their own power terminal with a shared ground. Mark supply, ground and motor nets \"power\": true. "
       "Use a header for any module you don't have and say so in notes. At most 30 parts. Never more than 24 V. If they ask for mains power "
       'or more than 30 V, reply only {"refuse": "why, one sentence"}.')


def _last(folder):
    try:
        with open(os.path.join(folder or FOLDER, "last.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def wants(q, folder=None):
    q = q or ""
    if _ASKING.search(q):
        return False
    return bool(_NEW.search(q)) or bool(_CHANGE.search(q) and _last(folder) is not None)


def parse(answer):
    """The JSON out of the reply, or None."""
    a, b = (answer or "").find("{"), (answer or "").rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        found = json.loads(answer[a:b + 1])
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def answer(q, llm, folder=None):
    """The answer card: a picture of the board, what to know, and buttons for the files."""
    if _MAINS.search(q):
        return _card("I only design low-voltage boards, up to 24 V. A mistake on a mains board can electrocute you or start a fire, "
                     "so use a bought, certified power supply and let my board run from its low-voltage side.")
    last = _last(folder) if _CHANGE.search(q) and not _NEW.search(q) else None
    ask = q if not last else "The board so far:\n%s\n\nThe change wanted: %s\n\nReply with the whole changed design." % (json.dumps(last), q)
    board, design, problem = None, None, ""
    for attempt in range(2):
        design = parse(llm(ask if not problem else "%s\n\nYour last design was wrong: %s. Reply with the whole corrected design." % (ask, problem), system=ASK, tokens=3000))
        if design and design.get("refuse"):
            return _card(str(design["refuse"]))
        if not design:
            problem = "it was not JSON"
            continue
        try:
            board = build(design)
            break
        except ValueError as exc:
            problem = str(exc)
    if board is None:
        return _card("I couldn't make that board: %s. Try telling me the parts you have and what each should do." % (problem or "no design came back"))
    made = save(design, board, folder)
    counts = {}
    for p in board["parts"]:
        label = (p["value"] + " " if p["value"] and p["type"] != "nano" else "") + p["type"].replace("nano", "Arduino Nano")
        counts[label] = counts.get(label, 0) + 1
    notes = [str(n).strip() for n in (design.get("notes") or []) if str(n).strip()]
    head = "%s: %.0f \u00d7 %.0f mm, two layers." % (str(design.get("name") or "Your board"), board["w"], board["h"])
    lines = [head, ", ".join("%d \u00d7 %s" % (n, label) if n > 1 else label for label, n in counts.items()) + "."]
    lines += notes[:1]                                    # the rest are on the print-to-check page
    legs = any(p["type"] in ("transistor", "mosfet", "regulator") for p in board["parts"])
    lines.append("Before ordering, check the circuit%s: I only check the copper." % (" and the transistor's leg order" if legs else ""))
    picture_path = os.path.join(made["folder"], "board.png")
    picture(board, picture_path)
    card = _card("\n".join(lines), "%s Check it over before you order it." % head)
    card["images"] = [picture_path]
    card["buttons"] = [("Order files", "showfile:" + made["zip"]), ("3D view", "view3d:" + made["model"]),
                       ("Print to check", "openfile:" + made["page"]), ("Parts", "openfile:" + made["parts"])]
    return card


def _card(text, reply=None):
    return {"kind": "answer", "title": "Circuit board", "text": text, "reply": reply or text, "live": True}

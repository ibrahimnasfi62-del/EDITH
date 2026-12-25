"""Our own tilted 3D map picture for the place and travel cards, drawn from OpenStreetMap vector tiles (OpenFreeMap: free, no key, only the
tile numbers around the place are requested). Sharp at any screen size, unlike the 256-pixel picture tiles.
Where OpenStreetMap has few buildings, vo_overture adds more.
Credit shown on the card: (c) OpenStreetMap contributors, Overture Maps Foundation; map data schema (c) OpenMapTiles."""
import gzip
import functools
import json
import math
import os
import random
import struct
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "tiles")
UA = {"User-Agent": "EDITH/1.0 (desktop app)"}
TILEJSON = "https://tiles.openfreemap.org/planet"
_SOURCE = [""]

# ------------------------------------------------------------------ reading a vector tile (protocol buffers) ---
def _varint(b, i):
    n = s = 0
    while True:
        c = b[i]
        i += 1
        n |= (c & 127) << s
        if c < 128:
            return n, i
        s += 7


def _fields(b):
    i, end = 0, len(b)
    while i < end:
        key, i = _varint(b, i)
        num, wire = key >> 3, key & 7
        if wire == 0:
            v, i = _varint(b, i)
        elif wire == 2:
            n, i = _varint(b, i)
            v, i = b[i:i + n], i + n
        elif wire == 5:
            v, i = b[i:i + 4], i + 4
        else:
            v, i = b[i:i + 8], i + 8
        yield num, v


def _value(b):
    for num, v in _fields(b):
        if num == 1:
            return v.decode("utf-8", "replace")
        if num == 2:
            return struct.unpack("<f", v)[0]
        if num == 3:
            return struct.unpack("<d", v)[0]
        if num == 6:
            return (v >> 1) ^ -(v & 1)
        return v
    return None


def _packed(b):
    i, out = 0, []
    while i < len(b):
        v, i = _varint(b, i)
        out.append(v)
    return out


def _paths(geometry):
    """Drawing commands -> list of point lists (in tile units)."""
    g, i, x, y, out, cur = _packed(geometry), 0, 0, 0, [], []
    while i < len(g):
        cmd, count = g[i] & 7, g[i] >> 3
        i += 1
        if cmd == 7:
            if cur:
                cur.append(cur[0])
            continue
        for _ in range(count):
            x += (g[i] >> 1) ^ -(g[i] & 1)
            y += (g[i + 1] >> 1) ^ -(g[i + 1] & 1)
            i += 2
            if cmd == 1:
                if len(cur) > 0:
                    out.append(cur)
                cur = []
            cur.append((x, y))
    if cur:
        out.append(cur)
    return out


def decode(data, wanted):
    """-> {layer name: [(type, tags, paths)]} for the layers we draw."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    out = {}
    for num, layer in _fields(data):
        if num != 3:
            continue
        name, feats, keys, values, extent = "", [], [], [], 4096
        for n, v in _fields(layer):
            if n == 1:
                name = v.decode()
            elif n == 2:
                feats.append(v)
            elif n == 3:
                keys.append(v.decode())
            elif n == 4:
                values.append(v)
            elif n == 5:
                extent = v
        if name not in wanted:
            continue
        values = [_value(v) for v in values]
        rows = []
        for f in feats:
            kind, tags, geom = 0, [], b""
            for n, v in _fields(f):
                if n == 2:
                    tags = _packed(v)
                elif n == 3:
                    kind = v
                elif n == 4:
                    geom = v
            props = {keys[tags[i]]: values[tags[i + 1]] for i in range(0, len(tags) - 1, 2)}
            rows.append((kind, props, [[(x / extent, y / extent) for x, y in p] for p in _paths(geom)]))
        out[name] = rows
    return out


# ------------------------------------------------------------------ fetching ---
def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10) as r:
        return r.read()


def _tile(z, x, y):
    path = os.path.join(CACHE, "v%d_%d_%d.pbf" % (z, x, y))
    if os.path.isfile(path):
        with open(path, "rb") as f:
            return f.read()
    if not _SOURCE[0]:
        _SOURCE[0] = json.loads(_get(TILEJSON))["tiles"][0]
    data = _get(_SOURCE[0].replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y)))
    os.makedirs(CACHE, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return data


# ------------------------------------------------------------------ drawing: a city seen at an angle, in the evening ---
LAND, WATER, PARK, GRASS = "#171b26", "#10355f", "#14432c", "#183529"
ROOF, ROOF_EDGE, WALL = "#47506a", "#6d7896", "#3a425b"
HERE_ROOF, HERE_EDGE, HERE_WALL = "#4a93ff", "#cfe2ff", "#2766cf"
CASE, HALO, HAZE = "#0d0f17", "#0f121b", (38, 50, 88)
ROADS = {       # class: (colour, width at zoom 16 in card units, casing)
    "motorway": ("#ffb347", 7.0, True), "trunk": ("#f0a552", 6.4, True), "primary": ("#93a0c2", 6.0, True), "secondary": ("#76829f", 5.0, True),
    "tertiary": ("#646e8a", 4.4, True), "minor": ("#454e67", 3.2, True), "service": ("#393f54", 1.8, False), "pier": ("#2c3243", 2.0, False),
    "path": ("#4a6a5c", 0.8, False), "track": ("#4a6a5c", 0.8, False), "rail": ("#414862", 0.9, False), "transit": ("#414862", 0.8, False)}
ORDER = ["path", "track", "pier", "service", "minor", "rail", "transit", "tertiary", "secondary", "primary", "trunk", "motorway"]
MAIN = ("motorway", "trunk", "primary", "secondary")
POI = {"restaurant": "#ff9f4a", "cafe": "#ff9f4a", "fast_food": "#ff9f4a", "bar": "#ff9f4a", "shop": "#ffd257", "grocery": "#ffd257",
       "railway": "#5aa9ff", "bus": "#5aa9ff", "museum": "#c08cff", "attraction": "#c08cff", "monument": "#c08cff", "park": "#55c98a",
       "hospital": "#ff6b6b", "school": "#d9b48f", "college": "#d9b48f", "lodging": "#8fa0ff", "stadium": "#55c98a"}
WANTED = {"water", "waterway", "landcover", "landuse", "park", "building", "transportation", "transportation_name", "water_name", "poi", "place"}


def tilted(u, v, w, h):
    """Where a point of the flat map (card units from the middle) lands when seen at an angle: nearer (lower) things are bigger."""
    far = 2.1 * h
    s = far / max(far - v * 0.66, far * 0.35)
    return w / 2.0 + u * s, h / 2.0 + v * 0.75 * s, s


@functools.lru_cache(maxsize=32)
def lift_of(path):
    """How high above the ground the pin should float, over the highlighted building (card units)."""
    try:
        with open(path + ".lift") as f:
            return float(f.read())
    except (OSError, ValueError):
        return 0.0


def _shade(colour, k):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(int(colour[i:i + 2], 16) * k))) for i in (1, 3, 5))


def _inside(x, y, ring):
    hit = False
    for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def _mid(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


@functools.lru_cache(maxsize=32)
def _font(size, bold=False):
    from PIL import ImageFont
    try:
        return ImageFont.truetype("C:/Windows/Fonts/%s" % ("seguisb.ttf" if bold else "segoeui.ttf"), int(round(size)))
    except OSError:
        return ImageFont.load_default()


def _name(p):
    return p.get("name:en") or p.get("name_en") or p.get("name:latin") or p.get("name") or ""


def _tidy(keep=250):
    """The saved tiles and pictures don't grow for ever: the oldest go first."""
    try:
        files = sorted((os.path.join(CACHE, f) for f in os.listdir(CACHE) if f.endswith((".pbf", "_v.png", ".lift"))), key=os.path.getmtime)
        for f in files[:-keep]:
            os.remove(f)
    except OSError:
        pass


def _overture(tz, wanted_tiles, size, x0, y0, s):
    """Overture's buildings for the same tiles, placed on the drawing like flat_layer does."""
    import vo_overture
    vo_overture.CACHE = CACHE
    n = 2 ** tz
    with ThreadPoolExecutor(max_workers=4) as ex:
        found = list(ex.map(lambda t: (t, decode(vo_overture.tile(tz, t[0] % n, t[1]), {"building"})), wanted_tiles))
    for (tx, ty), data in found:
        ox, oy = (tx * size - x0) * s, (ty * size - y0) * s
        for kind, props, paths in data.get("building", []):
            yield kind, props, [[(ox + px * size * s, oy + py * size * s) for px, py in p] for p in paths]


def render(lat, lon, z, w, h, k=2, above=2, focus=False, tags=True):
    """A picture w x h card units around (lat, lon) at web zoom z, `k` pixels per unit. `focus` lights up the building that is there.
    -> PNG path or None (offline and so on)."""
    from PIL import Image, ImageColor, ImageDraw, ImageFilter
    try:
        out = os.path.join(CACHE, "map4_%.5f_%.5f_%d_%dx%d%s%s_v.png" % (lat, lon, z, w, h, "f" if focus else "", "" if tags else "q"))
        if os.path.isfile(out):
            return out
        tz = max(0, min(14, int(z) - 1 if z <= 15 else 14))                   # vector data stops at 14: nearer views are the same data, drawn bigger
        world = 2.0 ** z * 256
        cx = (lon + 180.0) / 360.0 * world
        cy = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * world
        size = world / 2 ** tz                                                # one vector tile, in card units
        x0, y0 = cx - w / 2.0, cy - h / 2.0
        more_x, more_y = w * 0.45, h * 0.6                                    # looking at an angle shows more ground around
        want = [(x, y) for y in range(int((y0 - more_y) // size), int((y0 + h + more_y) // size) + 1)
                for x in range(int((x0 - more_x) // size), int((x0 + w + more_x) // size) + 1)]
        with ThreadPoolExecutor(max_workers=4) as ex:
            tiles = list(ex.map(lambda t: (t, decode(_tile(tz, t[0] % 2 ** tz, t[1]), WANTED)), want))
        s = k * above                                                         # drawn large, then shrunk: smooth edges
        W, H = w * s, h * s
        img = Image.new("RGB", (W, H), LAND)
        d = ImageDraw.Draw(img)

        def view(x, y, up=0.0):
            sx, sy, scale = tilted(x / s - w / 2.0, y / s - h / 2.0, w, h)
            return sx * s, (sy - up * scale) * s

        def flat_layer(name):
            for (tx, ty), data in tiles:
                ox, oy = (tx * size - x0) * s, (ty * size - y0) * s
                for kind, props, paths in data.get(name, []):
                    yield kind, props, [[(ox + px * size * s, oy + py * size * s) for px, py in p] for p in paths]

        def layer(name):
            for kind, props, paths in flat_layer(name):
                yield kind, props, [[view(x, y) for x, y in p] for p in paths]

        def fill(paths, colour):
            for p in paths:
                if len(p) > 2:
                    d.polygon(p, fill=colour)

        def glow(mask, colour, radius, strength):
            soft = mask.filter(ImageFilter.GaussianBlur(radius * s)).point(lambda v: int(v * strength))
            img.paste(Image.new("RGB", (W, H), colour), (0, 0), soft)

        # the ground
        for _, p, paths in layer("landcover"):
            if p.get("class") in ("grass", "wood", "farmland", "wetland"):
                fill(paths, GRASS)
        for _, p, paths in layer("landuse"):
            if p.get("class") in ("cemetery", "pitch", "playground", "stadium"):
                fill(paths, GRASS)
        green = Image.new("L", (W, H), 0)
        for kind, _, paths in layer("park"):
            if kind == 3:
                fill(paths, PARK)
                for p in paths:
                    if len(p) > 2:
                        ImageDraw.Draw(green).polygon(p, fill=255)
        for _, _, paths in layer("water"):
            fill(paths, WATER)
        for _, _, paths in layer("waterway"):
            for p in paths:
                d.line(p, fill=WATER, width=int(3 * s), joint="curve")

        grow = 2.0 ** ((z - 16) * 0.55)                                       # thinner roads when zoomed out
        roads = {}
        for kind, p, paths in layer("transportation"):
            c = p.get("class")
            if kind == 2 and c in ROADS and p.get("brunnel") != "tunnel":
                roads.setdefault(c, []).extend(paths)
            elif kind == 3 and c in ("pier", "path"):
                fill(paths, "#252b3a")
        for names, colour, strength in ((("motorway", "trunk"), "#ff9d2e", 0.55), (("primary", "secondary"), "#5f7fd6", 0.45)):
            mask = Image.new("L", (W, H), 0)
            md = ImageDraw.Draw(mask)
            for c in names:
                for path in roads.get(c, []):
                    md.line(path, fill=255, width=int((ROADS[c][1] * grow + 5) * s), joint="curve")
            glow(mask, colour, 5, strength)                                   # the main roads light the ground beside them
        d = ImageDraw.Draw(img)
        for casing in (True, False):
            for c in ORDER:
                colour, width, cased = ROADS[c]
                if casing and not cased:
                    continue
                px = max(1, int(round((width * grow + (1.8 if casing else 0)) * s)))
                for path in roads.get(c, []):
                    d.line(path, fill=CASE if casing else colour, width=px, joint="curve")
                    if not casing and px > 4:                                 # round the ends so joins look clean
                        for ex_, ey in (path[0], path[-1]):
                            d.ellipse((ex_ - px / 2.0, ey - px / 2.0, ex_ + px / 2.0, ey + px / 2.0), fill=colour)
        for c in MAIN:                                                        # a light line down the middle of the big roads
            for path in roads.get(c, []):
                d.line(path, fill=_shade(ROADS[c][0], 1.28), width=max(1, int(0.8 * grow * s)), joint="curve")

        rng = random.Random(int(lat * 1e4) ^ int(lon * 1e4))
        if z >= 15:                                                           # trees in the parks
            box = green.getbbox()
            if box:
                for _ in range(420):
                    x, y = rng.uniform(box[0], box[2]), rng.uniform(box[1], box[3])
                    if green.getpixel((min(W - 1, int(x)), min(H - 1, int(y)))) and img.getpixel((min(W - 1, int(x)), min(H - 1, int(y)))) == ImageColor.getrgb(PARK):
                        r = rng.uniform(1.6, 2.8) * s
                        d.ellipse((x - r * 0.3, y - r * 0.3, x + r * 1.5, y + r * 0.8), fill="#0d2a1d")
                        d.ellipse((x - r, y - r * 2, x + r, y), fill=rng.choice(("#2b7a4b", "#328655", "#256b43")))

        # buildings: shadows first, then walls and roofs from the far side to the near one
        lift, complete = 0.0, True
        if z >= 15:
            unit = 156543.03 * math.cos(math.radians(lat)) / 2 ** z           # metres in one card unit
            def rise(metres):                                                 # low buildings get extra height, or they read as flat
                return metres / unit * 0.75 + 10.0 * math.exp(-metres / 30.0) * 2.0 ** (z - 16)

            def standing(features):
                out_ = []
                for _, p, paths in features:
                    if p.get("hide_3d"):
                        continue
                    known = p.get("render_height") or p.get("height") or (p.get("num_floors") or 0) * 3.2
                    for ring in paths:
                        if len(ring) <= 3:
                            continue
                        xs, ys = [x for x, _ in ring], [y for _, y in ring]
                        if max(xs) < -mx_ * s or min(xs) > W + mx_ * s or max(ys) < -my_ * s or min(ys) > H + my_ * s:
                            continue
                        # no height on record: bigger footprints are a little taller, with some variety
                        guess = 7.0 + min(9.0, (max(xs) - min(xs)) * (max(ys) - min(ys)) / (s * s) / 260.0) + (int(xs[0]) % 5)
                        out_.append((ring[:-1] if ring[0] == ring[-1] else ring, rise(float(known or guess))))
                return out_

            mx_, my_ = w * 0.45, h * 0.6
            blocks = standing(flat_layer("building"))
            if len(blocks) < 60:                                              # OpenStreetMap is thin here: look for more
                try:
                    more = standing(_overture(tz, [t for t, _ in tiles], size, x0, y0, s))
                    if len(more) > len(blocks):
                        blocks = more
                except Exception:
                    complete = False                                          # no connection to it: draw again next time
            mine = set()
            if focus:
                mine = {i for i, (ring, _) in enumerate(blocks) if _inside(W / 2.0, H / 2.0, ring)}
                if not mine:
                    near = sorted((math.hypot(sum(x for x, _ in r) / len(r) - W / 2.0, sum(y for _, y in r) / len(r) - H / 2.0), i) for i, (r, _) in enumerate(blocks))
                    if near and near[0][0] < 28 * s:
                        mine = {near[0][1]}
                if mine:                                                      # one landmark is often several blocks: light them all
                    middle = [(sum(x for x, _ in r) / len(r), sum(y for _, y in r) / len(r)) for r, _ in blocks]
                    mine |= {i for i in range(len(blocks)) if any(_inside(*middle[i], blocks[j][0]) for j in mine)}
                    lift = min(h * 0.27, max(blocks[i][1] for i in mine))
            # nothing runs off the top: towers are cut to fit, and the highlighted one ends under its pin
            top_mine = max((blocks[i][1] for i in mine), default=1.0)
            blocks = [(r, tall * min(1.0, h * 0.27 / top_mine) if i in mine else min(tall, h * 0.3)) for i, (r, tall) in enumerate(blocks)]
            shadow = Image.new("L", (W, H), 0)
            sd = ImageDraw.Draw(shadow)
            for ring, tall in blocks:
                off = min(tall, 90) * 0.55 * s
                base = [view(x, y) for x, y in ring]
                cast = [view(x + off, y + off * 0.5) for x, y in ring]
                sd.polygon(cast, fill=255)
                for i in range(len(base)):
                    sd.polygon([base[i - 1], base[i], cast[i], cast[i - 1]], fill=255)
            img.paste(Image.new("RGB", (W, H), "#05070d"), (0, 0), shadow.filter(ImageFilter.GaussianBlur(3 * s)).point(lambda v: int(v * 0.55)))
            if mine:
                mask = Image.new("L", (W, H), 0)
                for i in mine:
                    ImageDraw.Draw(mask).polygon([view(x, y) for x, y in blocks[i][0]], fill=255)
                glow(mask, HERE_ROOF, 13, 1.0)
            d = ImageDraw.Draw(img)
            eye = (W / 2.0, H * 2.3)
            for i in sorted(range(len(blocks)), key=lambda i: (i in mine, blocks[i][1] if i in mine else max(y for _, y in blocks[i][0]))):
                ring, tall = blocks[i]
                base = [view(x, y) for x, y in ring]
                if max(x for x, _ in base) < 0 or min(x for x, _ in base) > W or max(y for _, y in base) < -40 * s or min(y for _, y in base) > H + 90 * s:
                    continue
                roof = [view(x, y, tall) for x, y in ring]
                turn = 1 if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(base, base[1:] + base[:1])) > 0 else -1
                here = i in mine
                walls = []
                for j in range(len(base)):
                    a, b = base[j - 1], base[j]
                    ex_, ey = b[0] - a[0], b[1] - a[1]
                    long = math.hypot(ex_, ey)
                    if not long:
                        continue
                    nx, ny = turn * ey / long, -turn * ex_ / long
                    if nx * (eye[0] - (a[0] + b[0]) / 2) + ny * (eye[1] - (a[1] + b[1]) / 2) > 0:          # only the sides we can see
                        walls.append(((a[1] + b[1]) / 2, a, b, roof[j - 1], roof[j], 0.62 + 0.55 * max(0.0, -0.75 * nx + 0.45 * ny), long))
                for _, a, b, ra, rb, light, long in sorted(walls):
                    wall = HERE_WALL if here else WALL
                    for band, depth in enumerate((0.72, 0.86, 1.0, 1.1)):                               # darker towards the street
                        d.polygon([_mid(a, ra, band / 4.0), _mid(b, rb, band / 4.0), _mid(b, rb, (band + 1) / 4.0), _mid(a, ra, (band + 1) / 4.0)],
                                  fill=_shade(wall, light * depth))
                    high = a[1] - ra[1]
                    if high > 22 * s:                                                                    # floors and a few lit windows
                        floors = int(high / (6 * s))
                        for f in range(1, floors):
                            d.line([_mid(a, ra, f / floors), _mid(b, rb, f / floors)], fill=_shade(wall, light * 1.22), width=max(1, s // 3))
                        for f in range(floors):
                            x = rng.random() * 6 * s / long
                            while x < 1 - 4 * s / long:
                                if rng.random() < 0.13:
                                    t = (f + 0.5) / floors
                                    d.line([_mid(_mid(a, b, x), _mid(ra, rb, x), t), _mid(_mid(a, b, x + 3 * s / long), _mid(ra, rb, x + 3 * s / long), t)],
                                           fill="#ffd58a", width=int(1.6 * s))
                                x += 7 * s / long
                    d.line([a, ra], fill=_shade(wall, light * 1.35), width=max(1, s // 3))
                top = HERE_ROOF if here else _shade(ROOF, rng.choice((0.93, 1.0, 1.07)))
                d.polygon(roof, fill=top)
                d.line(roof + roof[:1], fill=HERE_EDGE if here else ROOF_EDGE, width=int((1.2 if here else 0.7) * s), joint="curve")

        # the far end fades into the evening
        fade = Image.new("L", (1, H), 0)
        for y in range(int(H * 0.45)):
            fade.putpixel((0, y), int(215 * (1 - y / (H * 0.45)) ** 1.7))
        img.paste(Image.new("RGB", (W, H), HAZE), (0, 0), fade.resize((W, H)))

        # names: little dark tags, few of them
        over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        o = ImageDraw.Draw(over)
        pin_y = H / 2.0 - lift * s
        taken = [(W - 172 * s, H - 18 * s, W, H), (W / 2 - 16 * s, pin_y - 36 * s, W / 2 + 16 * s, H / 2.0 + 8 * s)]             # credit, pin

        def free(box):
            if box[0] < 4 * s or box[1] < 4 * s or box[2] > W - 4 * s or box[3] > H - 4 * s:
                return False
            if any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for b in taken):
                return False
            taken.append(box)
            return True

        def centred(x, y, text, size_, colour):
            f = _font(size_ * s, True)
            l, t, r, b = o.textbbox((0, 0), text, font=f, stroke_width=int(1.8 * s))
            if free((x - (r - l) / 2.0 - 3 * s, y - (b - t) / 2.0 - 2 * s, x + (r - l) / 2.0 + 3 * s, y + (b - t) / 2.0 + 2 * s)):
                o.text((x - (l + r) / 2.0, y - (t + b) / 2.0), text, font=f, fill=colour, stroke_width=int(1.8 * s), stroke_fill=HALO)

        places = sorted(((p.get("rank", 99), n, p, paths) for n, (_, p, paths) in enumerate(layer("place"))
                         if _name(p) and paths and p.get("class") in ("city", "town", "suburb", "quarter", "neighbourhood", "village")), key=lambda t: t[:2])
        named = 0
        for _, _, p, paths in places:
            before = len(taken)
            if named < 5:
                centred(paths[0][0][0], paths[0][0][1], _name(p), 11.5, "#ffffff")
            named += len(taken) - before
        for _, p, paths in layer("water_name"):
            if _name(p) and paths:
                pts = paths[0]
                centred(pts[len(pts) // 2][0], pts[len(pts) // 2][1], _name(p), 11, "#9ccbff")

        spots = sorted(((p.get("rank", 99), n, p, paths) for n, (_, p, paths) in enumerate(layer("poi")) if _name(p) and paths and p.get("class") in POI), key=lambda t: t[:2])
        shown, seen = 0, set()
        for _, _, p, paths in spots:
            if shown >= (5 if tags else 0):
                break
            x, y = paths[0][0]
            f = _font(9.5 * s, True)
            text = _name(p) if len(_name(p)) <= 22 else _name(p)[:20].rstrip() + "\u2026"
            if text.lower() in seen or not (0 < x < W and 0 < y < H):
                continue
            wide = o.textlength(text, font=f)
            box = (x - (wide + 21 * s) / 2.0, y - 27 * s, x + (wide + 21 * s) / 2.0, y - 10 * s)
            if not free(box):
                continue
            seen.add(text.lower())
            o.line([(x, y - 11 * s), (x, y)], fill=(255, 255, 255, 120), width=max(1, int(0.8 * s)))           # a tag on a thin stalk
            o.ellipse((x - 2.2 * s, y - 2.2 * s, x + 2.2 * s, y + 2.2 * s), fill=POI[p["class"]])
            o.rounded_rectangle(box, radius=8.5 * s, fill=(14, 17, 27, 232), outline=(255, 255, 255, 40), width=max(1, int(0.6 * s)))
            o.ellipse((box[0] + 5 * s, y - 22 * s, box[0] + 12 * s, y - 15 * s), fill=POI[p["class"]])
            o.text((box[0] + 15.5 * s, (box[1] + box[3]) / 2.0), text, font=f, fill="#f2f4fa", anchor="lm")
            shown += 1

        streets = []
        for kind, p, paths in layer("transportation_name"):
            if kind == 2 and _name(p) and p.get("class") in ROADS:
                for path in paths:
                    for a, b in zip(path, path[1:]):
                        streets.append((ORDER.index(p["class"]) if p["class"] in ORDER else 0, math.dist(a, b), a, b, _name(p)))
        done, sizes = [], {}
        for rank, length, a, b, text in sorted(streets, key=lambda t: (-t[0], -t[1])):
            if len(done) >= 4:
                break
            mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
            if text in done or not (0 < mx < W and 0 < my < H):
                continue
            f = _font(10 * s, True)
            if text not in sizes:
                sizes[text] = o.textbbox((0, 0), text, font=f, stroke_width=int(1.8 * s))
            l, t, r, bt = sizes[text]
            if length < (r - l) * 0.9:
                continue
            ang = (math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) + 90) % 180 - 90          # never upside down
            cos, sin = abs(math.cos(math.radians(ang))), abs(math.sin(math.radians(ang)))
            bw, bh = (r - l + 4 * s) * cos + (bt - t + 4 * s) * sin, (r - l + 4 * s) * sin + (bt - t + 4 * s) * cos
            if not free((mx - bw / 2.0, my - bh / 2.0, mx + bw / 2.0, my + bh / 2.0)):
                continue
            tag = Image.new("RGBA", (int(r - l) + 4 * s, int(bt - t) + 4 * s), (0, 0, 0, 0))
            ImageDraw.Draw(tag).text((2 * s - l, 2 * s - t), text, font=f, fill="#dfe4f2", stroke_width=int(1.8 * s), stroke_fill=HALO)
            tag = tag.rotate(-ang, expand=True, resample=Image.BICUBIC)
            over.alpha_composite(tag, (max(0, int(mx - tag.width / 2.0)), max(0, int(my - tag.height / 2.0))))
            done.append(text)

        img = Image.alpha_composite(img.convert("RGBA"), over).convert("RGB").resize((w * k, h * k), Image.LANCZOS)
        os.makedirs(CACHE, exist_ok=True)
        if not complete:
            out = out[:-6] + "_again_v.png"
        with open(out + ".lift", "w") as f:
            f.write("%.1f" % lift)
        img.save(out + ".tmp", "PNG")
        os.replace(out + ".tmp", out)
        _tidy()
        return out
    except Exception:
        return None

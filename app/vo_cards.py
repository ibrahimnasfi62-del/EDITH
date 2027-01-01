"""Answer cards drawn the way the original VoiceOS renders them (measurements read from its renderer code)."""
import math
import os
import time
import ctypes
import urllib.request

import vo_gfx as gfx

HERE = os.path.dirname(os.path.abspath(__file__))
W = lambda a=1.0: gfx.argb(255, 255, 255, a)
RGB = lambda h, a=1.0: gfx.argb(int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16), a)
SEG, SEMI = "Segoe UI", "Segoe UI Semibold"
FULLBLEED = ()


# ----------------------------------------------------------------- map tiles ---
def _dark(path):
    """Restyle a light OpenStreetMap tile into a dark navy map (cached as *_d.png). Falls back to the original tile."""
    dp = path[:-4] + "_d.png"
    if os.path.exists(dp):
        return dp
    try:
        from PIL import Image, ImageOps
        im = Image.open(path).convert("RGB")
        g = ImageOps.invert(im.convert("L"))
        g = g.point(lambda v: int(14 + (v / 255.0) ** 1.15 * 150))                # roads/labels light, ground dark
        r = g.point(lambda v: int(v * 0.80)); gg = g.point(lambda v: int(v * 0.92)); bl = g.point(lambda v: min(255, int(v * 1.12 + 10)))
        out = Image.merge("RGB", (r, gg, bl))
        # keep water readable: blue-dominant pixels of the source stay bluish
        src = im.split()
        mask = Image.eval(ImageOps.autocontrast(Image.eval(src[2], lambda v: v)), lambda v: 0)
        out.save(dp)
        return dp
    except Exception:
        return path


def fetch_tiles(lat, lon, z=16, w=392, h=286, route=False):
    """The map behind a card: our own drawing from OpenStreetMap data (vo_map), or OpenStreetMap's picture tiles if that fails.
    Only the tile numbers around the place are requested. Returns draw info or None."""
    import vo_map
    own = vo_map.render(lat, lon, z, w, h, focus=not route, tags=not route)       # a place is lit up; a journey keeps the map quiet
    if own:
        return [(own, -w / 2.0, -h / 2.0)]
    try:
        n = 2.0 ** z
        px = (lon + 180.0) / 360.0 * n * 256
        py = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n * 256
        out = []
        for ty in range(int((py - h / 2) // 256), int((py + h / 2) // 256) + 1):
            for tx in range(int((px - w / 2) // 256), int((px + w / 2) // 256) + 1):
                path = os.path.join(HERE, "tiles", "%d_%d_%d.png" % (z, tx, ty))
                if not os.path.exists(path):
                    req = urllib.request.Request("https://tile.openstreetmap.org/%d/%d/%d.png" % (z, tx, ty),
                                                 headers={"User-Agent": "VoiceNotch/1.0 (local desktop app)"})
                    with urllib.request.urlopen(req, timeout=10) as r:
                        os.makedirs(os.path.dirname(path), exist_ok=True)
                        open(path, "wb").write(r.read())
                out.append((_dark(path), tx * 256 - px, ty * 256 - py))
        return out
    except Exception:
        return None


_imgs = {}


def _image(path):
    if path not in _imgs:
        img = ctypes.c_void_p()
        f = gfx.gp.GdipLoadImageFromFile
        f.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
        f.restype = ctypes.c_int
        if f(path, ctypes.byref(img)) == 0:
            # convert once to premultiplied 32-bit so every frame can blit it without a pixel-format conversion (3x faster)
            try:
                wd, ht, fast = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_void_p()
                gfx.gp.GdipGetImageWidth(img, ctypes.byref(wd))
                gfx.gp.GdipGetImageHeight(img, ctypes.byref(ht))
                gfx.gp.GdipCloneBitmapAreaI.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
                if gfx.gp.GdipCloneBitmapAreaI(0, 0, int(wd.value), int(ht.value), 0x000E200B, img, ctypes.byref(fast)) == 0 and fast.value:
                    gfx.gp.GdipDisposeImage(img)
                    img = fast
            except Exception:
                pass
            _imgs[path] = img
        else:
            _imgs[path] = None
    return _imgs[path]


def _draw_image(cv, img, x, y, w, h, sw=256.0, sh=256.0):
    f = gfx.gp.GdipDrawImageRectRect
    F = ctypes.c_float
    f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [F] * 8 + [ctypes.c_int] + [ctypes.c_void_p] * 3
    f.restype = ctypes.c_int
    gfx.gp.GdipSetInterpolationMode(cv.g, 3)          # bilinear: much cheaper than high-quality bicubic and fine for map tiles
    f(cv.g, img, x, y, w, h, 0.0, 0.0, sw, sh, 2, None, None, None)


def sheet(path):
    return _image(path)


def draw_cell(cv, img, idx, cols, cell, pad, inner, x, y, size):
    f = gfx.gp.GdipDrawImageRectRect
    F = ctypes.c_float
    f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [F] * 8 + [ctypes.c_int] + [ctypes.c_void_p] * 3
    f.restype = ctypes.c_int
    gfx.gp.GdipSetInterpolationMode(cv.g, 7)
    f(cv.g, img, x, y, size, size, float((idx % cols) * cell + pad), float((idx // cols) * cell + pad),
      float(inner), float(inner), 2, None, None, None)


APP_ICONS = {"gmail": 0, "calendar": 1, "maps": 2, "slack": 3, "jira": 4}


def app_icon(cv, name, x, y, size):
    """Small icons for mail, calendar, maps, chat and tasks (orb/app_icons.png, five 128 px cells)."""
    sh = _image(os.path.join(HERE, "orb", "app_icons.png"))
    if sh:
        draw_cell(cv, sh, APP_ICONS[name], 5, 128, 8, 112, x, y, size)


def _pill(cv, x, y, w, h, fill, label, color, size=12, family=SEMI):
    cv.fill_round_rect(x, y, w, h, h / 2.0, fill)
    tw = cv.measure(label, size, family)[0]
    cv.text(x + (w - tw) / 2.0, y + (h - size * 1.3) / 2.0 + 0.5, label, size, color, family)


def _wrap(cv, text, size, width, family=SEG, maxlines=40):
    lines = []
    for para in text.split("\n"):
        cur = ""
        for wd in para.split():
            t = (cur + " " + wd).strip()
            if cv.measure(t, size, family)[0] <= width:
                cur = t
            else:
                lines.append(cur)
                cur = wd
        lines.append(cur)
    return lines[:maxlines]


# ------------------------------------------------------------------- place ---
MAPW, MAPH = 392, 286


def _proj(lat, lon, z):
    n = 2.0 ** z * 256
    return ((lon + 180.0) / 360.0 * n,
            (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n)


def place_height(cv, c):
    if c.get("routes"):
        return int(2 + MAPH + 12 + 20 + 5 + 14 + 8 + 17 + 14 + len(c["routes"]) * 30 + 8)
    lines = len(_wrap(cv, c.get("address", ""), 12.5, 384))
    return int(2 + MAPH + 12 + 20 + 5 + 14 + 8 + 17 * lines + 12 + 29 + 10)


_MAPC = {}


def _map_base(cv, tiles):
    """The tiles, dimming and credit drawn once into their own bitmap; each frame then blits one picture instead of six."""
    key = (tuple(t[0] for t in tiles), tuple(round(t[1]) for t in tiles), cv.scale)
    cached = _MAPC.get(key)
    if cached:
        return cached
    if len(_MAPC) > 6:
        _MAPC.pop(next(iter(_MAPC))).close()
    sc = cv.scale
    mc = gfx.Canvas(int(MAPW * sc), int(MAPH * sc), sc)
    mc.fill_rect(0, 0, MAPW, MAPH, gfx.argb(0x2b, 0x3a, 0x4a, 1.0))
    own = str(tiles[0][0]).endswith("_v.png")               # our own map: one picture, two pixels to a unit
    for p, dx, dy in tiles:
        im = _image(p)
        if im and own:
            _draw_image(mc, im, 0, 0, MAPW, MAPH, MAPW * 2.0, MAPH * 2.0)
        elif im:
            _draw_image(mc, im, round(MAPW / 2.0 + dx), round(MAPH / 2.0 + dy), 257, 257)
    if not own:
        mc.fill_rect(0, 0, MAPW, MAPH, gfx.argb(10, 20, 36, 0.12 if str(tiles[0][0]).endswith("_d.png") else 0.42))
    mc.text(MAPW - 164, MAPH - 15, "\u00a9 OpenStreetMap  \u00b7  Overture Maps" if own else "\u00a9 OpenStreetMap", 8.5, W(0.6))
    _MAPC[key] = mc
    return mc


def paint_place(cv, c, x, y, w, hits):
    mx, my = x + 12, y + 2
    path = cv.path_round_rect(mx, my, MAPW, MAPH, 16)
    cv.clip_path(path)
    cv.fill_rect(mx, my, MAPW, MAPH, gfx.argb(0x2b, 0x3a, 0x4a, 1.0))
    tiles = c.get("tiles")
    if tiles:
        base = _map_base(cv, tiles)
        if base:
            f = gfx.gp.GdipDrawImageRectRect
            F = ctypes.c_float
            f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [F] * 8 + [ctypes.c_int] + [ctypes.c_void_p] * 3
            gfx.gp.GdipSetInterpolationMode(cv.g, 5)
            f(cv.g, base.bitmap, mx, my, MAPW, MAPH, 0.0, 0.0, float(base.w), float(base.h), 2, None, None, None)
    pin = None
    own = bool(tiles) and str(tiles[0][0]).endswith("_v.png")          # our map is seen at an angle
    if c.get("view") and c.get("geo"):
        clat, clon, vz = c["view"]
        ox, oy = _proj(clat, clon, vz)
        def to_xy(la, lo):
            u, v = _proj(la, lo, vz)[0] - ox, _proj(la, lo, vz)[1] - oy
            if own:
                import vo_map
                sx_, sy_, _ = vo_map.tilted(u, v, MAPW, MAPH)
                return mx + sx_, my + sy_
            return mx + MAPW / 2.0 + u, my + MAPH / 2.0 + v
        pts = [to_xy(la, lo) for la, lo in c["geo"].get(c.get("sel"), [])]
        if len(pts) > 1:
            for col, wd in ((W(0.95), 7.5), (RGB("#1d72e8"), 4.5)):
                pth = cv.new_path()
                gfx.gp.GdipStartPathFigure(pth)
                for i in range(len(pts) - 1):
                    gfx.gp.GdipAddPathLine(pth, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
                cv.stroke_path(pth, col, wd)
                cv.del_path(pth)
        sx, sy = to_xy(*c["start"])
        cv.fill_ellipse(sx - 6.5, sy - 6.5, 13, 13, W())
        cv.fill_ellipse(sx - 4, sy - 4, 8, 8, RGB("#1d72e8"))
        pin = to_xy(c["lat"], c["lon"])
    cv.fill_rect(mx, my, MAPW, 1, W(0.16))
    cv.clip_reset()
    cv.del_path(path)
    cx, cy = pin if pin else (mx + MAPW / 2.0, my + MAPH / 2.0)          # pin (#1d72e8)
    if own and not pin:                                                # stand the pin on top of the highlighted building
        import vo_map
        cy -= vo_map.lift_of(tiles[0][0])
    cv.fill_ellipse(cx - 9, cy - 3, 18, 6, gfx.argb(0, 0, 0, 0.35))
    cv.fill_ellipse(cx - 10, cy - 30, 20, 20, RGB("#1d72e8"))
    cv.fill_ellipse(cx - 3.5, cy - 23.5, 7, 7, W())
    pts = [(cx - 8, cy - 14), (cx + 8, cy - 14), (cx, cy)]
    pth = cv.new_path()
    gfx.gp.GdipStartPathFigure(pth)
    gfx.gp.GdipAddPathLine(pth, pts[0][0], pts[0][1], pts[1][0], pts[1][1])
    gfx.gp.GdipAddPathLine(pth, pts[1][0], pts[1][1], pts[2][0], pts[2][1])
    gfx.gp.GdipClosePathFigure(pth)
    cv.fill_path(pth, RGB("#1d72e8"))
    cv.del_path(pth)
    cv.fill_ellipse(cx - 3.5, cy - 23.5, 7, 7, W())
    ty = my + MAPH + 12
    px = x + 16
    cv.text(px, ty, c["title"], 17, W(0.96), SEMI)
    ty += 20 + 5
    cv.text(px, ty, c.get("category", "Place"), 11.5, W(0.62))
    ty += 14 + 8
    for ln in _wrap(cv, c.get("address", ""), 12.5, 384):
        cv.text(px, ty, ln, 12.5, W(0.62))
        ty += 17
    if c.get("routes"):
        cols = {"Car": "#1d72e8", "Walk": "#34c759", "Bike": "#ff9f0a", "Bus / transit": "#bf5af2"}
        ty += 8
        for lab, dur, detail in c["routes"]:
            if c.get("geo") and lab in c["geo"]:
                if lab == c.get("sel"):
                    cv.fill_round_rect(x + 8, ty - 4, w - 16, 28, 10, W(0.09))
                hits.append((x + 8, ty - 4, w - 16, 28, "route:" + lab))
            cv.fill_ellipse(px, ty + 8, 9, 9, RGB(cols.get(lab, "#8e8e93")))
            cv.text(px + 20, ty + 4, lab, 13, W(0.92), SEMI)
            dim = dur == "-"
            dw_ = cv.measure(dur, 15, SEMI)[0]
            cv.text(x + w - 16 - dw_ - 66 if False else px + 150, ty + 2, dur, 15, W(0.4 if dim else 0.98), SEMI)
            cv.text(px + 270, ty + 5, detail, 11.5, W(0.55))
            ty += 30
        return
    ty += 12 - 2
    dw = cv.measure("Directions", 12, SEMI)[0] + 30                  # the thing you most likely want next comes first, in blue
    cv.fill_round_rect(px, ty, dw, 29, 14.5, RGB("#1d72e8", 0.95))
    cv.text(px + 15, ty + 6.5, "Directions", 12, W(), SEMI)
    hits.append((px, ty, dw, 29, "directions"))
    bw = cv.measure("Open in browser", 12, SEMI)[0] + 26
    cv.fill_round_rect(px + dw + 8, ty, bw, 29, 14.5, W(0.09))
    cv.text(px + dw + 8 + 13, ty + 6.5, "Open in browser", 12, W(0.96), SEMI)
    hits.append((px + dw + 8, ty, bw, 29, "open:https://www.openstreetmap.org/?mlat=%s&mlon=%s#map=17/%s/%s" % (c["lat"], c["lon"], c["lat"], c["lon"])))


# ------------------------------------------------------------------- Gmail ---
G_BG, G_BG2, G_HEAD, G_TEXT, G_MUTED = "#202124", "#292A2D", "#404040", "#E8EAED", "#9AA0A6"
G_BLUE, G_CHIP = "#1a73e8", "#C6DAFC"


def _gmail_icon(cv, x, y, s=16):
    app_icon(cv, "gmail", x, y, s + 2)


def email_height(cv, c):
    if c.get("action") == "draft":
        lines = len(_wrap(cv, c["draft"], 14, 384, SEG))
        return int(40 + 36 + 36 + (26 if c.get("alts") and c.get("editing") != "to" else 0) + max(5, lines + 1) * 22 + 24 + 44)
    n = len(inbox_rows(c))
    return int(40 + 6 + (max(n, 1) * INBOX_ROW if n else 40) + (22 if c.get("skipped") else 0) + 10)


def _caret(cv, x, y, h=17):
    import time as _t
    if int(_t.time() / 0.53) % 2 == 0:
        cv.fill_rect(x, y, 1.5, h, RGB(G_TEXT))


def paint_email(cv, c, x, y, w, hits):
    h = email_height(cv, c)
    ed = c.get("editing")
    # a living surface: deep navy at the top easing into a vivid blue (and letting the desktop show through) at the bottom
    if c.get("action") == "draft":                                 # the draft keeps the original Gmail compose look: dark grey, no blue
        cv.fill_rect(x, y, w, h, RGB(G_BG))
        cv.fill_rect(x, y, w, 40, RGB(G_HEAD))
    else:                                                          # the inbox stays plain black like the bar: no header block, just a hairline
        cv.fill_rect(x, y, w, h, gfx.argb(0, 0, 0, 1.0))
        cv.fill_rect(x, y + 39, w, 1, gfx.argb(255, 255, 255, 0.1))
    _gmail_icon(cv, x + 16, y + 12)
    title = "New Message" if c.get("action") == "draft" else "Inbox"
    cv.text(x + 42, y + 10.5, title, 14, W(), SEG)
    cv.text(x + w - 28, y + 9, "\u00d7", 20, W(0.75), SEG)
    hits.append((x + w - 36, y + 4, 30, 32, "close"))
    yy = y + 40
    if c.get("action") == "draft":
        cv.text(x + 16, yy + 9, "To", 14, RGB(G_MUTED), SEG)
        if ed == "to":
            cv.fill_round_rect(x + 44, yy + 3, w - 130, 30, 8, gfx.argb(138, 180, 248, 0.10))
            cv.stroke_round_rect(x + 44.5, yy + 3.5, w - 131, 29, 7.5, RGB(G_BLUE), 1.2)
            tx = c.get("to", "")
            ex = cv.text(x + 54, yy + 9, tx, 14, RGB(G_TEXT), SEG) if tx else x + 54
            _caret(cv, x + 54 + cv.measure(tx, 14, SEG)[0] + 1, yy + 9)
        else:
            addr = c.get("to", "")
            chip = (c.get("to_name") or addr) if addr else "Add email address"
            if addr and c.get("to_name"):
                chip = "%s  <%s>" % (c["to_name"], addr)
            chip = chip if cv.measure(chip, 12, SEG)[0] < w - 150 else addr or chip
            cw = cv.measure(chip, 12, SEG)[0] + 20
            if addr:
                cv.fill_round_rect(x + 48, yy + 5, cw, 26, 13, gfx.argb(138, 180, 248, 0.15))
                cv.text(x + 58, yy + 10.5, chip, 12, RGB(G_CHIP), SEG)
                import vo_svg
                vo_svg.draw(cv, vo_svg.PENCIL, vo_svg.PENCIL_BOX, x + 48 + cw + 10, yy + 9, 15, W(0.5))      # a thin pencil
            else:
                cv.fill_round_rect(x + 48, yy + 5, cw, 26, 13, gfx.argb(251, 188, 4, 0.18))
                cv.text(x + 58, yy + 10.5, chip, 12, gfx.argb(251, 188, 4, 1.0), SEG)
        hits.append((x + 40, yy + 2, w - 130, 32, "edit:to"))
        for lab, off in (("Bcc", 36), ("Cc", 66)):
            cv.text(x + w - off - 6, yy + 11, lab, 12, RGB(G_MUTED), SEG)
        cv.fill_rect(x, yy + 35, w, 1, gfx.argb(232, 234, 237, 0.08))
        yy += 36
        if c.get("alts") and ed != "to":
            cv.text(x + 16, yy + 5, "Also:", 11, RGB(G_MUTED), SEG)
            ax = x + 52
            for a_ in c["alts"][:2]:
                aw = cv.measure(a_, 11, SEG)[0] + 16
                if ax + aw > x + w - 10:
                    break
                cv.fill_round_rect(ax, yy + 2, aw, 20, 10, gfx.argb(255, 255, 255, 0.08))
                cv.text(ax + 8, yy + 5.5, a_, 11, RGB(G_CHIP), SEG)
                hits.append((ax, yy + 2, aw, 20, "to:" + a_))
                ax += aw + 6
            yy += 26
        if ed == "subject":
            cv.fill_rect(x, yy + 35, w, 2, RGB(G_BLUE))
        else:
            cv.fill_rect(x, yy + 35, w, 1, gfx.argb(232, 234, 237, 0.16))
        sub = c["subject"]
        cv.text(x + 16, yy + 9, sub or "Subject", 14, RGB(G_TEXT) if sub else RGB(G_MUTED), SEG)
        if ed == "subject":
            _caret(cv, x + 16 + (cv.measure(sub, 14, SEG)[0] + 1 if sub else 0), yy + 9)
        hits.append((x, yy, w, 36, "edit:subject"))
        yy += 36
        body_lines = _wrap(cv, c["draft"], 14, 384, SEG)
        body_top = yy
        for i, ln in enumerate(body_lines):
            cv.text(x + 16, yy + 12 + i * 22 + 2, ln, 14, RGB(G_TEXT), SEG)
        if ed == "body":
            last = body_lines[-1] if body_lines else ""
            _caret(cv, x + 16 + (cv.measure(last, 14, SEG)[0] + 1 if last else 0), yy + 12 + (len(body_lines) - 1) * 22 + 2)
        label = "Send" if not c.get("done") else ""
        hits.append((x, body_top, w, max(5, len(body_lines) + 1) * 22 + 10, "edit:body"))
        if c.get("done"):
            cv.text(x + 16, y + h - 30, c["done"], 12, gfx.argb(255, 200, 100, 1.0), SEG)
        else:
            bw = cv.measure(label, 13, SEG)[0] + 40
            bx, by = x + w - 12 - bw, y + h - 10 - 32
            cv.fill_round_rect(bx, by, bw, 32, 16, RGB(G_BLUE))
            cv.text(bx + 20, by + 8, label, 13, W(), SEG)
            hits.append((bx, by, bw, 32, "confirm"))
            lab2 = "Done" if ed else "Edit"                              # an obvious way in: Edit starts typing in the message, Done stops
            ew = cv.measure(lab2, 13, SEG)[0] + 36
            ex = bx - 8 - ew
            cv.fill_round_rect(ex, by, ew, 32, 16, W(0.1))
            cv.text(ex + 18, by + 8, lab2, 13, W(0.9), SEG)
            hits.append((ex, by, ew, 32, "done_edit" if ed else "edit:body"))
            if ed:
                cv.text(x + 16, y + h - 28, "Typing - Enter or Esc when done" if ed != "body" else "Typing - Esc when done", 11, RGB(G_MUTED), SEG)
    else:
        _paint_inbox(cv, c, x, y, w, yy, hits)
    return h


_AV = (("#1f3a5f", "#9cc4ff"), ("#2c1f4a", "#c9b3ff"), ("#143a2c", "#7fe0b4"), ("#4a2a1a", "#ffb98a"), ("#4a1f33", "#ff9fc4"))
INBOX_ROW = 60


def inbox_rows(c):
    """Rows to show: dicts with who, sub, when, tag ('reply' / 'fyi' / ''), note."""
    if c.get("rows"):
        return c["rows"][:5]
    return [{"who": a_, "sub": b_, "when": t_, "tag": "", "note": ""} for a_, b_, t_ in (c.get("inbox") or [])][:5]


def _fit(cv, s, size, maxw, font):
    if cv.measure(s, size, font)[0] <= maxw:
        return s
    while len(s) > 2 and cv.measure(s + "\u2026", size, font)[0] > maxw:
        s = s[:-1]
    return s.rstrip() + "\u2026"


def _paint_inbox(cv, c, x, y, w, yy, hits):
    rows = inbox_rows(c)
    unread = c.get("unread")
    if unread:
        lab = "%d unread" % unread
        cv.text(x + w - 48 - cv.measure(lab, 12, SEG)[0], y + 12, lab, 12, W(0.55), SEG)
    if not rows:
        msg = "Nothing important right now" if unread else "Your inbox is clear"
        cv.text(x + 16, yy + 18, msg, 15, W(), SEG)
    for i, r in enumerate(rows):
        ry = yy + 6 + i * INBOX_ROW
        who = r.get("who", "?")
        bg, fg = _AV[sum(map(ord, who)) % len(_AV)]
        cv.fill_ellipse(x + 14, ry + 10, 34, 34, RGB(bg))
        ini = (who.strip()[:1] or "?").upper()
        cv.text(x + 31 - cv.measure(ini, 14, "Segoe UI Semibold")[0] / 2, ry + 18, ini, 14, RGB(fg), "Segoe UI Semibold")
        when = r.get("when", "")
        tw = cv.measure(when, 11, SEG)[0]
        cv.text(x + w - 16 - tw, ry + 12, when, 11, W(0.5), SEG)
        cv.text(x + 58, ry + 8, _fit(cv, who, 14, w - 58 - tw - 36, "Segoe UI Semibold"), 14, W(), "Segoe UI Semibold")
        tag = r.get("tag", "")
        note = r.get("note", "") or r.get("sub", "")
        chip_w = 0
        if tag:
            lab = "Reply" if tag == "reply" else "FYI"
            cw = cv.measure(lab, 11, "Segoe UI Semibold")[0] + 18
            cx = x + w - 16 - cw
            if tag == "reply":
                cv.fill_round_rect(cx, ry + 29, cw, 20, 10, gfx.argb(77, 141, 255, 0.28))
                cv.text(cx + 9, ry + 32, lab, 11, W(0.95), "Segoe UI Semibold")
                hits.append((x + 4, ry + 2, w - 8, INBOX_ROW - 6, "ask:Reply to " + who))
            else:
                cv.fill_round_rect(cx, ry + 29, cw, 20, 10, gfx.argb(255, 255, 255, 0.14))
                cv.text(cx + 9, ry + 32, lab, 11, W(0.75), "Segoe UI Semibold")
            chip_w = cw + 10
        cv.text(x + 58, ry + 30, _fit(cv, note, 12, w - 58 - 16 - chip_w, SEG), 12, W(0.62), SEG)
        if i:
            cv.fill_rect(x + 58, ry - 2, w - 58 - 16, 1, gfx.argb(255, 255, 255, 0.08))
    if c.get("skipped"):
        cv.text(x + 16, yy + 6 + len(rows) * INBOX_ROW + 2, "%d newsletters and notifications left out" % c["skipped"], 11, W(0.4), SEG)


# ---------------------------------------------------------------- Calendar ---
GC_BG, GC_BG2, GC_MUTED, GC_BLUE, GC_EV = "#202124", "#292A2D", "#9AA0A6", "#8AB4F8", "#039BE5"


def calendar_height(cv, c):
    if c.get("action") == "create":
        return 38 + 16 + 58 + 36 + 36 + 14 + 30 + 16
    return 38 + 12 + 3 * 52 + 12


def _gcal_icon(cv, x, y):
    app_icon(cv, "calendar", x, y, 20)


def _row_icon(cv, kind, x, y):
    col = RGB(GC_MUTED)
    if kind == "clock":
        cv.stroke_ellipse(x + 1, y + 1, 14, 14, col, 1.5)
        p = cv.new_path()
        gfx.gp.GdipStartPathFigure(p)
        gfx.gp.GdipAddPathLine(p, x + 8, y + 4, x + 8, y + 8)
        gfx.gp.GdipAddPathLine(p, x + 8, y + 8, x + 11, y + 10)
        cv.stroke_path(p, col, 1.5)
        cv.del_path(p)
    elif kind == "pin":
        cv.stroke_ellipse(x + 3, y + 1, 10, 10, col, 1.5)
        p = cv.new_path()
        gfx.gp.GdipStartPathFigure(p)
        gfx.gp.GdipAddPathLine(p, x + 4, y + 9, x + 8, y + 15)
        gfx.gp.GdipAddPathLine(p, x + 8, y + 15, x + 12, y + 9)
        cv.stroke_path(p, col, 1.5)
        cv.del_path(p)
        cv.fill_ellipse(x + 6.2, y + 4.2, 3.6, 3.6, col)
    elif kind == "person":
        cv.stroke_ellipse(x + 4.5, y + 1, 7, 7, col, 1.5)
        cv.stroke_round_rect(x + 1.5, y + 10, 13, 9, 4.5, col, 1.5)
    elif kind == "video":
        cv.stroke_round_rect(x + 1, y + 3, 10, 9, 2, col, 1.5)
        p = cv.new_path()
        gfx.gp.GdipStartPathFigure(p)
        gfx.gp.GdipAddPathLine(p, x + 11, y + 6.5, x + 15, y + 4)
        gfx.gp.GdipAddPathLine(p, x + 15, y + 4, x + 15, y + 11)
        gfx.gp.GdipAddPathLine(p, x + 15, y + 11, x + 11, y + 8.5)
        cv.stroke_path(p, col, 1.5)
        cv.del_path(p)
    elif kind == "people":
        cv.stroke_ellipse(x + 5, y + 1, 6, 6, col, 1.5)
        cv.stroke_ellipse(x + 2, y + 9, 12, 12, col, 1.5)
    else:   # text lines
        for i in range(3):
            cv.fill_round_rect(x + 1, y + 3 + i * 4, 14 - (i == 2) * 6, 1.6, 0.8, col)


def paint_calendar(cv, c, x, y, w, hits):
    h = calendar_height(cv, c)
    cv.fill_rect(x, y, w, h, RGB(GC_BG))
    cv.fill_rect(x, y, w, 38, RGB(GC_BG2))
    cv.fill_rect(x, y + 37, w, 1, gfx.argb(232, 234, 237, 0.12))
    _gcal_icon(cv, x + 16, y + 10)
    cv.text(x + 44, y + 9.5, "Calendar" if c.get("action") != "create" else "New Event", 14, W(), SEG, c.get("action") == "create")
    cv.text(x + w - 28, y + 6, "\u00d7", 20, W(0.6), SEG)
    hits.append((x + w - 36, y + 2, 30, 32, "close"))
    yy = y + 38
    if c.get("action") == "create":
        # layout of the compact "New Event" card (header, bold title + blue rule, time row, guest chip, Google Meet + Save)
        yy += 16
        cv.text(x + 16, yy, c["new"][0], 18, W(), SEG, True)
        cv.fill_rect(x + 16, yy + 32, w - 32, 3, RGB("#4a7de8"))
        yy += 38 + 20
        _row_icon(cv, "clock", x + 16, yy + 2)
        cv.text(x + 44, yy + 1, "%s \u00b7 %s" % (time.strftime("%A"), c["new"][1]), 14, W(0.95), SEG)
        yy += 36
        _row_icon(cv, "person", x + 16, yy + 5)
        guest = c.get("guest") or ""
        if guest:
            tw = cv.measure(guest, 12.5, SEG)[0] + 28
            cv.fill_round_rect(x + 44, yy, tw, 26, 13, gfx.argb(47, 54, 70, 1.0))
            cv.text(x + 58, yy + 5.5, guest, 12.5, gfx.argb(200, 215, 250, 1.0), SEG)
        else:
            cv.text(x + 44, yy + 4, "Add guest email", 13, gfx.argb(154, 160, 166, 0.85), SEG)
        by = y + h - 16 - 30
        _row_icon(cv, "video", x + 16, by + 8)
        cv.text(x + 44, by + 6, "Google Meet", 13, gfx.argb(154, 160, 166, 0.85), SEG)
        if c.get("done"):
            cv.text(x + w - 16 - cv.measure(c["done"], 12, SEG)[0], by + 7, c["done"], 12, gfx.argb(255, 200, 100, 1.0), SEG)
        else:
            cv.fill_round_rect(x + w - 16 - 66, by, 66, 30, 15, RGB("#5b86e8"))
            cv.text(x + w - 16 - 66 + 33 - cv.measure("Save", 13, SEG, True)[0] / 2, by + 7, "Save", 13, W(), SEG, True)
            hits.append((x + w - 16 - 66, by, 66, 30, "confirm"))
    else:
        yy += 12
        cv.fill_round_rect(x + 12, yy, w - 24, 3 * 52, 6, RGB(GC_BG2))
        for i, (tm, name, du) in enumerate(c["events"]):
            ry = yy + i * 52
            if i:
                cv.fill_rect(x + 12, ry, w - 24, 1, gfx.argb(232, 234, 237, 0.08))
            cv.text(x + 26, ry + 16, tm, 12, RGB(GC_MUTED), SEG)
            cv.fill_round_rect(x + 78, ry + 10, 3, 32, 1.5, RGB(GC_EV))
            cv.text(x + 90, ry + 9, name, 14, W(), SEG, True)
            cv.text(x + 90, ry + 29, du, 12, RGB(GC_MUTED), SEG)
    return h


# ------------------------------------------------------------------- Slack ---
def slack_height(cv, c):
    if c.get("action") == "post":
        return 38 + 8 + 60 + 30 + 14                       # message box, Send button, the same margin as the sides
    return 38 + 8 + 3 * 44 + 10


def paint_slack(cv, c, x, y, w, hits):
    h = slack_height(cv, c)
    cv.fill_rect(x, y, w, h, RGB("#1A1D21"))
    cv.fill_rect(x, y, w, 38, RGB("#222529"))
    cv.fill_rect(x, y + 37, w, 1, gfx.argb(209, 210, 211, 0.13))
    app_icon(cv, "slack", x + 14, y + 8, 22)
    ch = c["title"].split("#")[-1].strip()
    cv.text(x + 42, y + 9, "#", 14, RGB("#818385"), SEMI, True)
    cv.text(x + 54, y + 9, ch, 14, RGB("#E8E8E8"), SEMI, True)
    cv.text(x + w - 28, y + 6, "\u00d7", 20, W(0.6), SEG)
    hits.append((x + w - 36, y + 2, 30, 32, "close"))
    yy = y + 38 + 8
    if c.get("action") == "post":
        cv.fill_round_rect(x + 14, yy + 6, w - 28, 44, 6, RGB("#1A1D21"))
        cv.stroke_round_rect(x + 14.5, yy + 6.5, w - 29, 43, 6, gfx.argb(209, 210, 211, 0.25), 1.0)
        for i, ln in enumerate(_wrap(cv, c["draft"], 13, w - 52)[:2]):
            cv.text(x + 24, yy + 12 + i * 18, ln, 13, RGB("#D1D2D3"))
        by = yy + 60
        if c.get("done"):
            cv.text(x + 14, by + 6, c["done"], 12, gfx.argb(255, 200, 100, 1.0))
        else:
            bw = cv.measure("Send", 13, SEMI)[0] + 32
            cv.fill_round_rect(x + w - 14 - bw, by, bw, 30, 6, RGB("#007a5a"))
            cv.text(x + w - 14 - bw + 16, by + 6.5, "Send", 13, W(), SEMI)
            hits.append((x + w - 14 - bw, by, bw, 30, "confirm"))
    else:
        cols = ["#E01E5A", "#2EB67D", "#ECB22E"]
        for i, (who, m) in enumerate(c["msgs"]):
            ry = yy + i * 44
            cv.fill_round_rect(x + 14, ry + 4, 32, 32, 6, RGB(cols[i % 3]))
            cv.text(x + 30 - cv.measure(who[0], 14, SEMI)[0] / 2, ry + 10, who[0], 14, W(), SEMI)
            cv.text(x + 56, ry + 3, who, 13, RGB("#E8E8E8"), SEMI, True)
            cv.text(x + 56, ry + 21, m, 13, RGB("#D1D2D3"))
    return h


# ----------------------------------------------------------------- Discord ---
def _discord_lines(cv, c, width):
    lines = _wrap(cv, c["draft"], 13, width - 48)
    if len(lines) > 10:                                    # say so rather than hide part of what Send would post
        lines = lines[:9] + ["\u2026 %d more lines (%d characters in all)" % (len(lines) - 9, len(c["draft"]))]
    return lines


def discord_height(cv, c):
    return 38 + 14 + len(_discord_lines(cv, c, 440 - 36)) * 18 + 16 + 30 + 14


def paint_discord(cv, c, x, y, w, hits):
    h = discord_height(cv, c)
    cv.fill_rect(x, y, w, h, RGB("#313338"))
    cv.fill_rect(x, y, w, 38, RGB("#2B2D31"))
    cv.fill_rect(x, y + 37, w, 1, gfx.argb(0, 0, 0, 0.35))
    cv.fill_round_rect(x + 14, y + 8, 22, 22, 7, RGB("#5865F2"))
    cv.text(x + 25 - cv.measure("D", 13, SEMI)[0] / 2, y + 10, "D", 13, W(), SEMI, True)
    cv.text(x + 44, y + 9, "Discord", 14, RGB("#F2F3F5"), SEMI, True)
    cv.text(x + w - 28, y + 6, "\u00d7", 20, W(0.6), SEG)
    hits.append((x + w - 36, y + 2, 30, 32, "close"))
    lines = _discord_lines(cv, c, w)
    boxh = len(lines) * 18 + 16
    yy = y + 38 + 8
    cv.fill_round_rect(x + 14, yy, w - 28, boxh, 8, RGB("#383A40"))
    for i, ln in enumerate(lines):
        cv.text(x + 24, yy + 8 + i * 18, ln, 13, RGB("#DBDEE1"))
    by = yy + boxh + 8
    if c.get("done"):
        cv.text(x + 14, by + 6, c["done"], 12, gfx.argb(255, 200, 100, 1.0))
    elif c.get("send_discord"):
        bw = cv.measure("Send", 13, SEMI)[0] + 32
        cv.fill_round_rect(x + w - 14 - bw, by, bw, 30, 6, RGB("#5865F2"))
        cv.text(x + w - 14 - bw + 16, by + 6.5, "Send", 13, W(), SEMI)
        hits.append((x + w - 14 - bw, by, bw, 30, "confirm"))
    else:
        cv.text(x + 14, by + 6, "Connect Discord in Settings > Apps to send.", 12, W(0.55))
    return h


# -------------------------------------------------------------------- Jira ---
def jira_height(cv, c):
    if c.get("action") == "create":
        return 2 + 38 + 10 + 60 + 12
    return 2 + 38 + 8 + max(1, len(c["issues"])) * 44 + 8


def paint_jira(cv, c, x, y, w, hits):
    h = jira_height(cv, c)
    cv.fill_round_rect(x, y, w, h, 19, RGB("#18191C"))
    cv.stroke_round_rect(x + .5, y + .5, w - 1, h - 1, 18.5, RGB("#34363A"), 1.0)
    path = cv.path_round_rect(x, y, w, h, 19)
    cv.clip_path(path)
    cv.fill_rect(x + 1, y + 1, w - 2, 38, RGB("#1F2023"))
    cv.clip_reset()
    cv.del_path(path)
    cv.fill_rect(x + 1, y + 38, w - 2, 1, RGB("#34363A"))
    app_icon(cv, "jira", x + 13, y + 9, 20)
    cv.text(x + 40, y + 11, "Jira: Issue" if c.get("action") == "create" else "Jira: Issues", 13, RGB("#DEE4EA"), SEMI)
    if c.get("action") != "create":
        t = "%d of %d" % (len(c["issues"]), len(c["issues"]))
        cv.text(x + w - 14 - cv.measure(t, 11)[0], y + 12, t, 11, RGB("#596773"))
    yy = y + 39 + 10
    if c.get("action") == "create":
        cv.text(x + 20, yy + 2, c["new"], 13, RGB("#DEE4EA"), SEMI)
        by = yy + 28
        if c.get("done"):
            cv.text(x + 20, by + 6, c["done"], 12, gfx.argb(255, 200, 100, 1.0))
        else:
            bw = cv.measure("Create", 13, SEMI)[0] + 28
            cv.fill_round_rect(x + w - 12 - bw, by, bw, 28, 6, RGB("#579DFF"))
            cv.text(x + w - 12 - bw + 14, by + 5.5, "Create", 13, RGB("#18191C"), SEMI)
            hits.append((x + w - 12 - bw, by, bw, 28, "confirm"))
        return h
    yy -= 2
    if not c["issues"]:
        cv.text(x + 20, yy + 12, "No open issues.", 13, RGB("#8C9BAB"))
    for i, (key, t, st) in enumerate(c["issues"]):
        ry = yy + i * 44
        if i:
            cv.fill_rect(x + 20, ry - 1, w - 34, 1, gfx.argb(161, 189, 217, 0.10))
        cw_ = cv.measure(st, 11, SEMI)[0] + 16 if st else 0
        maxw = w - 20 - 14 - cw_ - 12
        if cv.measure(t, 13)[0] > maxw:
            while len(t) > 4 and cv.measure(t + "\u2026", 13)[0] > maxw:
                t = t[:-1]
            t = t.rstrip() + "\u2026"
        cv.text(x + 20, ry + 3, t, 13, RGB("#DEE4EA"))
        cv.text(x + 20, ry + 22, key, 11.5, RGB("#579DFF"), SEMI)
        if st:
            cv.fill_round_rect(x + w - 14 - cw_, ry + 11, cw_, 20, 4, gfx.argb(161, 189, 217, 0.16))
            cv.text(x + w - 14 - cw_ + 8, ry + 13.5, st, 11, RGB("#B6C2CF"), SEMI)
    return h


# ---------------------------------------------------------------- Shopping ---
def shop_height(cv, c):
    return 278 + 60 * (len(c["items"]) - 1)


def paint_shop(cv, c, x, y, w, hits):
    h = shop_height(cv, c)
    path = cv.path_round_rect(x, y, w, h, 19)
    cv.fill_path(path, W(0.07))
    cv.clip_path(path)
    cv.fill_rect(x, y, w, 96, W(0.05))                                        # product picture area
    cx, cy = x + w / 2.0, y + 48
    cv.stroke_round_rect(cx - 30, cy - 24, 60, 48, 8, W(0.22), 3.0)     # product-photo placeholder
    cv.fill_ellipse(cx + 8, cy - 14, 9, 9, W(0.22))
    mt = cv.new_path()
    gfx.gp.GdipStartPathFigure(mt)
    gfx.gp.GdipAddPathLine(mt, cx - 26, cy + 20, cx - 8, cy - 2)
    gfx.gp.GdipAddPathLine(mt, cx - 8, cy - 2, cx + 4, cy + 12)
    gfx.gp.GdipAddPathLine(mt, cx + 4, cy + 12, cx + 12, cy + 4)
    gfx.gp.GdipAddPathLine(mt, cx + 12, cy + 4, cx + 26, cy + 20)
    cv.stroke_path(mt, W(0.22), 3.0)
    cv.del_path(mt)
    items = sorted(c["items"], key=lambda it: float(it[1].replace("$", "").replace(",", "")))
    yy = y + 96
    cv.text(x + 16, yy + 14, c["title"], 17, W(0.96), SEMI)
    cv.text(x + 16, yy + 41, "New", 13, W(0.55))
    yy += 70
    cv.fill_rect(x, yy, w, 1, W(0.09))
    best = items[0]
    hi = float(items[-1][1].replace("$", "").replace(",", ""))
    lo = float(best[1].replace("$", "").replace(",", ""))
    cv.text(x + 16, yy + 14, best[1], 30, W(0.96), SEMI, True)
    if hi - lo >= 1 and (hi - lo) / hi >= 0.05:
        t = "Save $%d" % round(hi - lo)
        tw = cv.measure(t, 13, SEMI)[0] + 20
        cv.fill_round_rect(x + w - 16 - tw, yy + 20, tw, 24, 12, gfx.argb(48, 209, 88, 0.16))
        cv.text(x + w - 16 - tw + 10, yy + 23.5, t, 13, RGB("#30d158"), SEMI)
    sy = yy + 14 + 38 + 10
    cv.text(x + 64, sy + 25, "Lowest price", 13, W(0.78))

    def store(item, yy2, name_dy=8):
        cv.fill_round_rect(x + 16, yy2, 36, 36, 9, gfx.argb(0x3a, 0x3a, 0x3c, 1.0))
        cv.text(x + 34 - cv.measure(item[2][0], 16, SEMI)[0] / 2, yy2 + 7, item[2][0], 16, W(0.96), SEMI)
        cv.text(x + 64, yy2 + name_dy, item[2], 15, W(0.96))
    store(best, sy, 3)
    ly = sy + 36 + 14
    cv.fill_rect(x, ly, w, 1, W(0.09))
    for i, it in enumerate(items[1:]):
        ry = ly + i * 60
        if i:
            cv.fill_rect(x + 64, ry, w - 64, 1, W(0.09))
        store(it, ry + 12, -2)
        cv.text(x + w - 16 - cv.measure(it[1], 15, SEMI)[0], ry + 10, it[1], 15, W(0.96), SEMI)
        cv.text(x + 64, ry + 31, it[0], 13, W(0.78))
    cv.clip_reset()
    cv.del_path(path)
    return h


# ----------------------------------------------------------- answer / error ---
def _text_lines(cv, text, maxlines=9):
    """Wrapped answer text; when it is longer than the card allows the last line ends with an ellipsis (never cut mid-sentence silently)."""
    lines = _wrap(cv, text, 15, 384, SEG, 200)
    if len(lines) <= maxlines:
        return lines
    last = lines[maxlines - 1]
    while last and cv.measure(last + "\u2026", 15, SEG)[0] > 384:
        last = last[:-1]
    return lines[:maxlines - 1] + [last.rstrip() + "\u2026"]


MAX_TEXT_LINES = 9

# ------------------------------------------------------------- picture card ---
PIC_W, PIC_GAP, PIC_ROW_H = 384, 8, 124
_PICC = {}


def _pic_layout(n):
    """-> list of (x, y, w, h) cells inside the picture grid, and the grid height. Two columns; an odd last picture spans the row."""
    cells, y = [], 0
    half = (PIC_W - PIC_GAP) // 2
    i = 0
    while i < n:
        if n - i == 1:
            cells.append((0, y, PIC_W, PIC_ROW_H + (40 if n == 1 else 0)))
            y += PIC_ROW_H + (40 if n == 1 else 0) + PIC_GAP
            i += 1
        else:
            cells.append((0, y, half, PIC_ROW_H))
            cells.append((half + PIC_GAP, y, half, PIC_ROW_H))
            y += PIC_ROW_H + PIC_GAP
            i += 2
    return cells, max(0, y - PIC_GAP)


def _pic_lines(cv, c):
    return _wrap(cv, c.get("text", ""), 15, 384, SEG, 200)[:2]


def images_height(cv, c):
    n = len(c.get("images") or [])
    th = 24 + 22 * len(_pic_lines(cv, c)) if c.get("text") else 8
    return th + (_pic_layout(n)[1] + 8 if n else 14)


def _pic_grid(cv, paths):
    """All the pictures cover-cropped into rounded cells, drawn once into one bitmap (each frame then blits it)."""
    key = (tuple(paths), cv.scale)
    cached = _PICC.get(key)
    if cached:
        return cached
    if len(_PICC) > 3:
        _PICC.pop(next(iter(_PICC))).close()
    cells, gh = _pic_layout(len(paths))
    sc = cv.scale
    gc = gfx.Canvas(int(PIC_W * sc), int(max(1, gh) * sc), sc)
    F = ctypes.c_float
    f = gfx.gp.GdipDrawImageRectRect
    f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [F] * 8 + [ctypes.c_int] + [ctypes.c_void_p] * 3
    f.restype = ctypes.c_int
    load = gfx.gp.GdipLoadImageFromFile
    load.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
    load.restype = ctypes.c_int
    for p, (cx, cy, cw, ch) in zip(paths, cells):
        _cover(gc, p, cx, cy, cw, ch, 12)
    _PICC[key] = gc
    return gc


def _cover(gc, path, cx, cy, cw, ch, radius):
    """Draw a picture file cropped to fill the cell (rounded corners); a grey block if it can't be read."""
    F = ctypes.c_float
    f = gfx.gp.GdipDrawImageRectRect
    f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [F] * 8 + [ctypes.c_int] + [ctypes.c_void_p] * 3
    f.restype = ctypes.c_int
    load = gfx.gp.GdipLoadImageFromFile
    load.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
    load.restype = ctypes.c_int
    img = ctypes.c_void_p()
    if load(path, ctypes.byref(img)) != 0 or not img.value:
        gc.fill_round_rect(cx, cy, cw, ch, radius, W(0.06))
        return False
    iw, ih = ctypes.c_uint(), ctypes.c_uint()
    gfx.gp.GdipGetImageWidth(img, ctypes.byref(iw))
    gfx.gp.GdipGetImageHeight(img, ctypes.byref(ih))
    iw, ih = max(1.0, float(iw.value)), max(1.0, float(ih.value))
    k = max(cw / iw, ch / ih)                                       # cover: fill the cell, crop the overflow evenly
    sw, sh = cw / k, ch / k
    clip = gc.path_round_rect(cx, cy, cw, ch, radius)
    gc.clip_path(clip)
    gfx.gp.GdipSetInterpolationMode(gc.g, 7)
    f(gc.g, img, float(cx), float(cy), float(cw), float(ch), (iw - sw) / 2.0, (ih - sh) / 2.0, sw, sh, 2, None, None, None)
    gc.clip_reset()
    gc.del_path(clip)
    gfx.gp.GdipDisposeImage(img)                                    # nothing keeps the original once it is drawn
    return True


def contact_sheet(paths, out_png, cols=4):
    """Numbered thumbnails of the candidate pictures in one PNG, so Claude can judge them in a single look."""
    cw, ch, gap = 250, 180, 6
    rows = (len(paths) + cols - 1) // cols
    gc = gfx.Canvas(cols * cw + (cols - 1) * gap, rows * ch + (rows - 1) * gap, 1.0)
    gc.fill_rect(0, 0, cols * cw + (cols - 1) * gap, rows * ch + (rows - 1) * gap, gfx.argb(24, 24, 24, 1.0))
    for i, p in enumerate(paths):
        cx, cy = (i % cols) * (cw + gap), (i // cols) * (ch + gap)
        _cover(gc, p, cx, cy, cw, ch, 4)
        gc.fill_round_rect(cx + 6, cy + 6, 34, 34, 17, gfx.argb(0, 0, 0, 0.85))
        label = str(i + 1)
        tw = gc.measure(label, 22, SEMI)[0]
        gc.text(cx + 23 - tw / 2.0, cy + 9, label, 22, gfx.argb(255, 255, 255, 1.0), SEMI)
    gc.save_png(out_png)
    gc.close()
    return out_png


def _sources_height(c):
    n = min(4, len(c.get("sources") or []))
    return (10 + 20 * n) if n else 0


def _answer_sources(cv, c, x, y, hits):
    """'Sources' under a research answer: number, title and site; each line opens the page when clicked."""
    for i, (title, dom, url) in enumerate((c.get("sources") or [])[:4]):
        yy = y + 10 + i * 20
        label = "%d  %s" % (i + 1, title)
        while len(label) > 8 and cv.measure(label + "  \u00b7  " + dom, 12, SEG)[0] > 380:
            label = label[:-2].rstrip()
        line = label + "  \u00b7  " + dom
        if cv.measure(line, 12, SEG)[0] > 388:                       # the second half can be long too
            while len(line) > 8 and cv.measure(line + "\u2026", 12, SEG)[0] > 388:
                line = line[:-1]
            line = line.rstrip(" \u00b7") + "\u2026"
        cv.text(x + 16, yy, line, 12, W(0.55), SEG)
        hits.append((x + 12, yy - 2, 392, 20, url if url.startswith("openfile:") else "open:" + url))


def _buttons_height(c):
    return (46 + (26 if c.get("note") else 0)) if c.get("buttons") or c.get("note") else 0


def _answer_buttons(cv, c, x, y, hits):
    """Pill buttons under an answer: the first is the main one (a lighter grey), the others are quiet. Each carries an action."""
    bx = x + 16
    if c.get("note"):
        line = c["note"]
        if cv.measure(line, 13, SEMI)[0] > 390:
            while len(line) > 8 and cv.measure(line + "\u2026", 13, SEMI)[0] > 390:
                line = line[:-1]
            line = line.rstrip() + "\u2026"
        cv.text(bx, y + 6, line, 13, W(0.7), SEMI)
        y += 26
    for i, (label, action) in enumerate(c.get("buttons") or []):
        tw = cv.measure(label, 13, SEMI)[0]
        bw = tw + 36
        if i == 0:
            cv.fill_round_rect(bx, y + 8, bw, 32, 16, W(0.18))
            cv.text(bx + 18, y + 16, label, 13, W(0.98), SEMI)
        else:
            cv.fill_round_rect(bx, y + 8, bw, 32, 16, W(0.07))
            cv.text(bx + 18, y + 16, label, 13, W(0.7), SEMI)
        hits.append((bx, y + 8, bw, 32, action))
        bx += bw + 8


def _pictures_drop(c):
    """How far the buttons move down so they sit under the pictures, not on them."""
    return _pic_layout(len(c["images"]))[1] + 14 if c.get("images") and c.get("buttons") else 0


def _answer_pictures(cv, c, x, y, hits=None):
    paths = c.get("images") or []
    if not paths:
        return
    g = _pic_grid(cv, paths)
    f = gfx.gp.GdipDrawImageRectRect
    F = ctypes.c_float
    f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [F] * 8 + [ctypes.c_int] + [ctypes.c_void_p] * 3
    gfx.gp.GdipSetInterpolationMode(cv.g, 5)
    f(cv.g, g.bitmap, x + 16, y, float(PIC_W), g.h / cv.scale, 0.0, 0.0, float(g.w), float(g.h), 2, None, None, None)
    if hits is not None and c.get("open_image"):                      # click the picture to see it large
        hits.append((x + 16, y, PIC_W, g.h / cv.scale, c["open_image"]))


def paint_images(cv, c, x, y, w, hits):
    top = y + 6
    if c.get("text"):
        for i, ln in enumerate(_pic_lines(cv, c)):
            cv.text(x + 16, top + i * 22, ln, 15, W(0.92))
        top += 18 + 22 * (len(_pic_lines(cv, c)) - 1) + 10
    paths = c.get("images") or []
    if paths:
        g = _pic_grid(cv, paths)
        f = gfx.gp.GdipDrawImageRectRect
        F = ctypes.c_float
        f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [F] * 8 + [ctypes.c_int] + [ctypes.c_void_p] * 3
        gfx.gp.GdipSetInterpolationMode(cv.g, 5)
        f(cv.g, g.bitmap, x + 16, top, float(PIC_W), g.h / cv.scale, 0.0, 0.0, float(g.w), float(g.h), 2, None, None, None)
    return images_height(cv, c)


def _all_lines(cv, text):
    return _wrap(cv, text, 15, 384, SEG, 200)


def _visible_lines(cv, c):
    """The answer's lines. While it is being typed (c["reveal"] = characters shown so far) the wrapping comes from the whole text, so words never jump
    between lines, and only the lines that have started appear."""
    full = _all_lines(cv, c.get("text", ""))
    n = c.get("reveal")
    if n is None:
        return full
    out, acc = [], 0
    for ln in full:
        if acc >= n:
            break
        out.append(ln if n - acc >= len(ln) else ln[:max(0, n - acc)])
        acc += len(ln) + 1
    return out


def _draw_answer_line(cv, x, y, ln, fade):
    """One line of answer text; the newest few letters fade in while the text is being typed."""
    if any("\u0590" <= ch <= "\u08ff" for ch in ln):                  # Arabic / Hebrew: right to left, against the right edge
        ln = "\u200f" + ln + "\u200f"                                  # the marks keep full stops and brackets on the correct side
        cv.text(x + 384 - cv.measure(ln, 15, SEG)[0], y, ln, 15, W(0.92))
        return
    if not fade or len(ln) < 2:
        cv.text(x, y, ln, 15, W(0.92))
        return
    k = min(14, len(ln))
    head, tail = ln[:-k], ln[-k:]
    base = cv.measure("x", 15, SEG)[0]
    if head:
        cv.text(x, y, head, 15, W(0.92))
    for i, ch in enumerate(tail):
        if ch == " ":
            continue
        off = (cv.measure(head + tail[:i] + "x", 15, SEG)[0] - base) if (head or i) else 0.0
        cv.text(x + off, y, ch, 15, W(0.92 * (k - i) / (k + 1)))      # the newest letter is the faintest


def text_height(cv, c):
    pics = (_pic_layout(len(c["images"]))[1] + 4) if c.get("images") else 0           # the pictures under an answer (black below = black at the sides)
    if c.get("streaming"):                                       # while it is being typed the lower edge stretches with the text: the line being typed counts by how much of it is shown
        vis, full = _visible_lines(cv, c), _all_lines(cv, c.get("text", ""))
        n = (len(vis) - 1 + len(vis[-1]) / float(max(1, len(full[len(vis) - 1])))) if vis else 0.0
    else:
        n = len(_visible_lines(cv, c))
    tail = 32 if c.get("images") else 16                 # without pictures: keep the black under the text the same as at the sides
    return tail + 22 * min(MAX_TEXT_LINES, n) + pics + _sources_height(c) + _buttons_height(c)


def paint_text(cv, c, x, y, w, hits):
    h = text_height(cv, c)
    err = c.get("kind") == "error"
    if err:
        cv.text(x + 16, y + 6, c.get("title", ""), 13, gfx.argb(255, 178, 178, 1.0), SEMI)
    lines = _visible_lines(cv, c)
    typing = c.get("reveal") is not None
    top = y + 6 + (20 if err else 0)
    if len(lines) <= MAX_TEXT_LINES:
        for i, ln in enumerate(lines):
            _draw_answer_line(cv, x + 16, top + i * 22, ln, typing and i == len(lines) - 1)
        c["_smax"] = 0
        _answer_sources(cv, c, x, top + 22 * len(lines), hits)
        _answer_buttons(cv, c, x, top + 22 * len(lines) + _sources_height(c) + _pictures_drop(c), hits)
        _answer_pictures(cv, c, x, top + 22 * len(lines) + 14 + _sources_height(c), hits)
        return h + (20 if err else 0)
    # longer than the card: scroll with the mouse wheel (the part off the edge is clipped, a thin bar shows where you are)
    view_h = MAX_TEXT_LINES * 22
    smax = (len(lines) - MAX_TEXT_LINES) * 22 + 6
    c["_smax"] = smax
    off = max(0.0, min(float(smax), float(c.get("scroll", 0))))
    c["scroll"] = off
    p = cv.path_round_rect(x + 8, top - 2, 408, view_h + 4, 2)
    cv.clip_path(p)
    for i, ln in enumerate(lines):
        yy = top + i * 22 - off
        if -22 < yy - top < view_h + 22:
            _draw_answer_line(cv, x + 16, yy, ln, typing and i == len(lines) - 1)
    cv.clip_reset()
    cv.del_path(p)
    track_h = view_h - 8
    thumb_h = max(24.0, track_h * view_h / float(view_h + smax))
    thumb_y = top + 4 + (track_h - thumb_h) * (off / smax if smax else 0)
    cv.fill_round_rect(x + 420, thumb_y, 3, thumb_h, 1.5, W(0.35))
    _answer_sources(cv, c, x, top + view_h, hits)
    _answer_buttons(cv, c, x, top + view_h + _sources_height(c) + _pictures_drop(c), hits)
    _answer_pictures(cv, c, x, top + view_h + 14 + _sources_height(c), hits)
    return h + (20 if err else 0)

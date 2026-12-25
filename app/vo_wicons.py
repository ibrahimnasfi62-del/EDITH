"""Weather icons. Sunny, partly cloudy, rain, snow and thunder use \"Weather Icons Pack v1.1\" by Taha Lahouti (TahaTH),
licensed CC BY 4.0 (orb/weather_pack.png, see CREDITS.md). The other conditions are drawn in code in the same flat style.
kind -> clear, partly, cloudy, drizzle, rain, heavy_rain, thunder, snow, heavy_snow, sleet, fog, haze, wind (+ night variants)
"""
import ctypes
import math
from ctypes import c_void_p, c_int, c_float

import vo_gfx as gfx

gp = gfx.gp
gp.GdipCreatePen1.argtypes = [ctypes.c_uint, c_float, c_int, ctypes.POINTER(c_void_p)]
gp.GdipSetPenStartCap.argtypes = [c_void_p, c_int]
gp.GdipSetPenEndCap.argtypes = [c_void_p, c_int]
gp.GdipDrawLine.argtypes = [c_void_p, c_void_p, c_float, c_float, c_float, c_float]
gp.GdipDeletePen.argtypes = [c_void_p]

A = gfx.argb


def _line(cv, x1, y1, x2, y2, col, w):
    pen = c_void_p()
    gp.GdipCreatePen1(col, w, 0, ctypes.byref(pen))
    gp.GdipSetPenStartCap(pen, 2)
    gp.GdipSetPenEndCap(pen, 2)
    gp.GdipDrawLine(cv.g, pen, x1, y1, x2, y2)
    gp.GdipDeletePen(pen)


def _blob(cv, cx, cy, s, col):
    """A cloud silhouette in one colour."""
    for (dx, dy, r) in ((-0.20, 0.00, 0.19), (0.04, -0.11, 0.25), (0.26, 0.03, 0.16)):
        cv.fill_ellipse(cx + dx * s - r * s, cy + dy * s - r * s, 2 * r * s, 2 * r * s, col)
    cv.fill_round_rect(cx - 0.39 * s, cy - 0.02 * s, 0.81 * s, 0.22 * s, 0.11 * s, col)


def cloud(cv, cx, cy, s, tone=0):
    """Flat white cloud like the pack's (tone 2 = light grey for fog)."""
    col = {0: (255, 255, 255), 2: (214, 220, 232), 3: (168, 179, 199)}.get(tone, (255, 255, 255))
    _blob(cv, cx, cy, s, A(col[0], col[1], col[2], 1.0))


def sun(cv, cx, cy, s, rays=True, dim=1.0):
    r = 0.25 * s
    if rays:
        for k in range(8):
            a = k * math.pi / 4
            _line(cv, cx + math.cos(a) * r * 1.38, cy + math.sin(a) * r * 1.38, cx + math.cos(a) * r * 1.72, cy + math.sin(a) * r * 1.72,
                  A(255, 204, 0, dim), max(1.3, 0.055 * s))
    cv.fill_ellipse(cx - r, cy - r, 2 * r, 2 * r, A(255, 214, 0, dim))


def moon(cv, cx, cy, s, stars=False):
    R = 0.3 * s
    dx, dy, r = 0.2 * s, -0.12 * s, 0.26 * s
    d = math.hypot(dx, dy)
    a = (R * R - r * r + d * d) / (2 * d)
    h = math.sqrt(max(R * R - a * a, 0))
    ux, uy = dx / d, dy / d
    p1 = (a * ux - h * uy, a * uy + h * ux)
    p2 = (a * ux + h * uy, a * uy - h * ux)
    ang = lambda p, c=(0, 0): math.degrees(math.atan2(p[1] - c[1], p[0] - c[0]))
    tc = ang((dx, dy))
    a1, a2 = ang(p1), ang(p2)
    sw = (a2 - a1) % 360
    if ((tc - a1) % 360) < sw:
        sw -= 360
    c = (dx, dy)
    b1, b2 = ang(p2, c), ang(p1, c)
    to = ang((0, 0), c)
    sw2 = (b2 - b1) % 360
    if ((to - b1) % 360) > sw2:
        sw2 -= 360
    path = cv.new_path()
    gp.GdipAddPathArc.argtypes = [c_void_p, c_float, c_float, c_float, c_float, c_float, c_float]
    gp.GdipAddPathArc(path, cx - R, cy - R, 2 * R, 2 * R, a1, sw)
    gp.GdipAddPathArc(path, cx + dx - r, cy + dy - r, 2 * r, 2 * r, b1, sw2)
    gp.GdipClosePathFigure(path)
    cv.fill_path(path, A(255, 226, 120, 1.0))
    cv.del_path(path)
    if stars:
        for (sx, sy, sr) in ((0.30, -0.28, 0.03), (0.38, 0.0, 0.022)):
            cv.fill_ellipse(cx + sx * s - sr * s, cy + sy * s - sr * s, 2 * sr * s, 2 * sr * s, A(255, 244, 200, 0.95))


def _drops(cv, cx, y, s, n, length, width, col, slant=0.09):
    gap = 0.56 * s / max(n, 1)
    x0 = cx - gap * (n - 1) / 2.0
    for i in range(n):
        x = x0 + i * gap + (0.02 * s if i % 2 else 0)
        yy = y + (0.04 * s if i % 2 else 0)
        _line(cv, x + slant * s * 0.5, yy, x - slant * s * 0.5, yy + length, col, width)


def _flake(cv, x, y, r, col):
    for k in range(3):
        a = k * math.pi / 3
        _line(cv, x - math.cos(a) * r, y - math.sin(a) * r, x + math.cos(a) * r, y + math.sin(a) * r, col, max(1.1, r * 0.45))


def _bolt(cv, cx, y, s):
    p = cv.new_path()
    pts = [(0.05, 0.0), (-0.17, 0.27), (-0.03, 0.27), (-0.11, 0.52), (0.19, 0.18), (0.04, 0.18), (0.13, 0.0)]
    gp.GdipAddPathLine.argtypes = [c_void_p, c_float, c_float, c_float, c_float]
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        gp.GdipAddPathLine(p, cx + a[0] * s, y + a[1] * s, cx + b[0] * s, y + b[1] * s)
    gp.GdipClosePathFigure(p)
    cv.linear_fill_path(p, (cx, y), (cx, y + 0.52 * s), A(255, 232, 80, 1.0), A(255, 170, 20, 1.0))
    cv.del_path(p)


def _bars(cv, cx, y, s, col, n=3):
    for i in range(n):
        w = (0.62, 0.5, 0.36)[i] * s
        _line(cv, cx - w / 2, y + i * 0.13 * s, cx + w / 2, y + i * 0.13 * s, col, 0.075 * s)


def _wind(cv, cx, cy, s):
    col = A(205, 214, 230, 1.0)
    for i, (dy, ln, hook) in enumerate(((-0.14, 0.62, 1), (0.02, 0.5, 0), (0.18, 0.4, 0))):
        y = cy + dy * s
        x0 = cx - 0.32 * s
        _line(cv, x0, y, x0 + ln * s, y, col, 0.07 * s)
        if hook:
            r = 0.09 * s
            cv.stroke_ellipse(x0 + ln * s - r + 0.0, y - 2 * r, 2 * r, 2 * r, col, 0.07 * s)


KINDS = {"clear", "partly", "cloudy", "drizzle", "rain", "heavy_rain", "thunder", "snow", "heavy_snow", "sleet", "fog", "haze", "wind"}


def kind_for(label):
    c = (label or "").lower()
    if "thunder" in c or "storm" in c:
        return "thunder"
    if "sleet" in c or "freezing" in c or "wintry" in c:
        return "sleet"
    if "heavy snow" in c or "blizzard" in c:
        return "heavy_snow"
    if "snow" in c:
        return "snow"
    if "drizzle" in c:
        return "drizzle"
    if "heavy" in c and ("rain" in c or "shower" in c):
        return "heavy_rain"
    if "rain" in c or "shower" in c:
        return "rain"
    if "fog" in c or "mist" in c:
        return "fog"
    if "haze" in c or "smoke" in c or "dust" in c:
        return "haze"
    if "wind" in c or "breez" in c:
        return "wind"
    if "overcast" in c or ("cloud" in c and "partly" not in c):
        return "cloudy"
    if "partly" in c or "mostly clear" in c:
        return "partly"
    return "clear"


PACK = {"thunder": 0, "rain": 1, "heavy_rain": 1, "drizzle": 1, "snow": 2, "heavy_snow": 2, "clear": 3, "partly": 4}
_SHEET = {"img": None, "tried": False}


def _pack(cv, cx, cy, size, idx):
    import os
    import vo_cards
    if not _SHEET["tried"]:
        _SHEET["tried"] = True
        _SHEET["img"] = vo_cards.sheet(os.path.join(os.path.dirname(os.path.abspath(__file__)), "orb", "weather_pack.png"))
    if not _SHEET["img"]:
        return False
    vo_cards.draw_cell(cv, _SHEET["img"], idx, 5, 256, 0, 256, cx - size / 2.0, cy - size / 2.0, size)
    return True


def draw(cv, cx, cy, size, label, night=False):
    k = kind_for(label)
    s = float(size)
    if k in PACK and not (night and k in ("clear", "partly")) and _pack(cv, cx, cy, s * 1.1, PACK[k]):
        return
    blue = A(84, 170, 255, 1.0)
    if k == "clear":
        moon(cv, cx, cy, s, True) if night else sun(cv, cx, cy, s)
    elif k == "partly":
        if night:
            moon(cv, cx - 0.1 * s, cy - 0.12 * s, s * 0.85)
        else:
            sun(cv, cx - 0.14 * s, cy - 0.14 * s, s * 0.85)
        cloud(cv, cx + 0.03 * s, cy + 0.08 * s, s * 0.9, 0)
    elif k == "cloudy":
        cloud(cv, cx - 0.1 * s, cy - 0.14 * s, s * 0.72, 3)
        cloud(cv, cx + 0.04 * s, cy + 0.06 * s, s * 0.95, 0)
    elif k in ("drizzle", "rain", "heavy_rain", "sleet", "thunder", "snow", "heavy_snow"):
        if night and k in ("drizzle", "rain"):
            moon(cv, cx - 0.16 * s, cy - 0.2 * s, s * 0.7)
        cloud(cv, cx, cy - 0.12 * s, s, 1 if k in ("rain", "heavy_rain", "thunder", "sleet") else 0)
        y = cy + 0.14 * s
        if k == "drizzle":
            _drops(cv, cx, y, s, 3, 0.08 * s, max(1.3, 0.05 * s), blue)
        elif k == "rain":
            _drops(cv, cx, y, s, 3, 0.2 * s, max(1.6, 0.065 * s), blue)
        elif k == "heavy_rain":
            _drops(cv, cx, y, s, 5, 0.22 * s, max(1.6, 0.065 * s), blue)
        elif k == "thunder":
            _bolt(cv, cx, cy + 0.03 * s, s)
        elif k == "sleet":
            _drops(cv, cx - 0.1 * s, y, s * 0.6, 2, 0.18 * s, max(1.6, 0.06 * s), blue)
            _flake(cv, cx + 0.15 * s, y + 0.1 * s, 0.05 * s, A(230, 240, 255, 1.0))
        elif k == "snow":
            for i, dx in enumerate((-0.18, 0.0, 0.18)):
                _flake(cv, cx + dx * s, y + 0.07 * s + (0.05 * s if i % 2 else 0), 0.05 * s, A(235, 244, 255, 1.0))
        else:
            for i, dx in enumerate((-0.24, -0.08, 0.08, 0.24)):
                _flake(cv, cx + dx * s, y + 0.06 * s + (0.08 * s if i % 2 else 0), 0.05 * s, A(235, 244, 255, 1.0))
    elif k == "fog":
        cloud(cv, cx, cy - 0.16 * s, s * 0.85, 2)
        _bars(cv, cx, cy + 0.1 * s, s, A(200, 208, 222, 1.0))
    elif k == "haze":
        sun(cv, cx, cy - 0.12 * s, s * 0.8, True, 0.85)
        _bars(cv, cx, cy + 0.16 * s, s, A(214, 196, 150, 1.0), 2)
    else:
        _wind(cv, cx, cy, s)

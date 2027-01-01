"""The record player on the bar (the music itself is vo_music.py): a card with the record, the song and the other records to choose from,
and a small one that stays on the resting bar while something plays. Only the record turns."""
import math
import os
import time

import vo_cards as cards
import vo_gfx as gfx
import vo_music
import vo_win as w

SEG, SEMI = cards.SEG, cards.SEMI
W = cards.W
BLUE = (10, 132, 255)                  # the one accent colour
DOCK_H = 64                            # the small player under the resting bar
TURN = 1.8                             # seconds for one turn: a record at 33 1/3
_PICTURES = {}
_DISCS = {}                             # the black discs already worked out, by size
_SPIN = [0.0, 0.0, 0.0]                # how far round the record is, when it was last drawn, how fast it is turning
_SLIDE = 0.3                           # seconds to change one record for the next, or to come to a stop
_SWAP = {"id": None, "cover": "", "old": "", "at": 0.0, "seen": 0.0}
_GLOWS = {}                            # the soft colours behind the record, by picture
SEEKS = 48                             # how many places along the bar you can click


ROW, ROWS = 32, 3                       # your songs: how tall a line is, and how many show at once


def height(cv, c):
    return (152 if vo_music.now() else 48) + 156


def _angle(playing):
    """A record takes a moment to get going and to stop; paused, it stays where it came to rest."""
    t = time.monotonic()
    dt, _SPIN[1] = min(0.1, max(0.0, t - _SPIN[1])), t
    if w.reduce_motion():
        _SPIN[2] = 0.0
        return _SPIN[0]
    want, step = (360.0 / TURN if playing else 0.0), dt * 360.0 / TURN / _SLIDE
    _SPIN[2] = min(want, _SPIN[2] + step) if _SPIN[2] < want else max(want, _SPIN[2] - step)
    _SPIN[0] = (_SPIN[0] + _SPIN[2] * dt) % 360.0
    return _SPIN[0]


def busy(song):
    """Is something still moving that needs smooth frames: getting going, slowing down, or changing records?"""
    want = 0.0 if song["paused"] or w.reduce_motion() else 360.0 / TURN
    return abs(_SPIN[2] - want) > 0.5 or time.monotonic() - _SWAP["at"] < _SLIDE + 0.05


def _swap(song):
    """-> (which picture's record to draw, how far to the left of its place it is, 0 to 1). The old one slides out, then the new one in."""
    t = time.monotonic()
    if song["id"] != _SWAP["id"]:
        fresh = _SWAP["id"] is not None and t - _SWAP["seen"] < 1.0 and not w.reduce_motion()      # only if you were watching
        _SWAP.update({"id": song["id"], "old": _SWAP["cover"], "at": t if fresh else 0.0})
    _SWAP.update(cover=song["cover"], seen=t)
    p = (t - _SWAP["at"]) / _SLIDE
    if p >= 1.0:
        return song["cover"], 0.0
    if p < 0.5:
        return _SWAP["old"], (p * 2.0) ** 2
    return song["cover"], (1.0 - (p - 0.5) * 2.0) ** 2


def _picture(path):
    """The song's picture, loaded once: (image, width, height). None while it isn't there."""
    if path not in _PICTURES:
        if not os.path.isfile(path):
            return None
        img = cards._image(path)
        wd, ht = gfx.c_uint(), gfx.c_uint()
        if img:
            gfx.gp.GdipGetImageWidth(img, gfx.ctypes.byref(wd))
            gfx.gp.GdipGetImageHeight(img, gfx.ctypes.byref(ht))
        _PICTURES[path] = (img, float(wd.value), float(ht.value)) if wd.value and ht.value else None
    return _PICTURES[path]


def _label(cv, path, cx, cy, r, angle):
    """The song's picture cut into a circle and turned: the middle of the record."""
    found = _picture(path) if path else None
    if not found:
        cv.fill_ellipse(cx - r, cy - r, 2 * r, 2 * r, gfx.argb(*BLUE, 0.9))
        a = math.radians(angle)
        cv.fill_ellipse(cx + math.cos(a) * r * 0.6 - 2, cy + math.sin(a) * r * 0.6 - 2, 4, 4, W(0.9))     # so you can still see it turn
        return
    p = cv.path_ellipse(cx - r, cy - r, 2 * r, 2 * r)
    cv.clip_path(p)
    cv.turn(angle, cx, cy)
    img, sw, sh = found
    k = 2 * r / min(sw, sh)                        # the middle of the picture fills the circle
    cards._draw_image(cv, img, cx - sw * k / 2.0, cy - sh * k / 2.0, sw * k, sh * k, sw, sh)
    cv.turn_back()
    cv.clip_reset()
    cv.del_path(p)


def _bitmap(dots):
    """Worked-out dots (rows of blue, green, red, how solid) -> (picture, the dots, which must stay alive with it), or None."""
    tall, wide = dots.shape[:2]
    raw = (gfx.ctypes.c_ubyte * (wide * tall * 4)).from_buffer_copy(dots.tobytes())
    img = gfx.c_void_p()
    gfx.gp.GdipCreateBitmapFromScan0(wide, tall, wide * 4, gfx.PixelFormat32bppPARGB, gfx.ctypes.addressof(raw), gfx.ctypes.byref(img))
    return (img, raw) if img.value else None


def _glow(path, wide, tall):
    """A soft wash of the cover's own colours, strongest round the record and gone before the bottom. Kept dim so the writing stays clear."""
    key = (path, wide, tall)
    if key not in _GLOWS:
        if not os.path.isfile(path):
            return None
        if len(_GLOWS) > 40:
            _GLOWS.clear()
        try:
            import numpy as np
            from PIL import Image
            with Image.open(path) as im:
                few = im.convert("RGB").resize((4, 4), Image.BOX)                    # the picture as sixteen colours
            few = np.asarray(few, dtype=np.float32)
            grey = few.mean(axis=2, keepdims=True)
            few = np.clip(grey + (few - grey) * 1.6, 0, 255)                         # a little richer than the average makes them
            few *= 105.0 / max(60.0, float(few.max()))                               # never bright
            big = np.asarray(Image.fromarray(few.astype(np.uint8)).resize((wide, tall), Image.BICUBIC), dtype=np.float32)
            yy, xx = np.mgrid[0:tall, 0:wide]
            far = np.hypot(xx - wide * 0.18, yy - tall * 0.5) / (wide * 0.82)
            solid = np.clip(1.0 - far, 0.0, 1.0) ** 1.2 * np.clip((tall - yy) / (tall * 0.3), 0.0, 1.0)
            rgb = big * solid[..., None]
            dots = np.dstack([rgb[..., 2], rgb[..., 1], rgb[..., 0], solid * 255]).astype(np.uint8)
            _GLOWS[key] = _bitmap(dots)
        except (ImportError, OSError, ValueError):
            _GLOWS[key] = None
    return _GLOWS[key]


def _square(cv, path, x, y, size):
    """A record sleeve: the cover, square with softened corners."""
    found = _picture(path) if path else None
    p = cv.path_round_rect(x, y, size, size, 8)
    if found:
        img, sw, sh = found
        k = size / min(sw, sh)
        cv.clip_path(p)
        cards._draw_image(cv, img, x + (size - sw * k) / 2.0, y + (size - sh * k) / 2.0, sw * k, sh * k, sw, sh)
        cv.clip_reset()
    else:
        cv.fill_path(p, gfx.argb(62, 62, 68, 1.0))
    cv.stroke_path(p, W(0.22), 1.0)
    cv.del_path(p)


def _vinyl(px, label):
    """The black disc, worked out dot by dot and kept: fine grooves, the gaps between tracks, and two fans of light that stand still while the
    record turns. px: how wide, in screen dots. label: how much of it the picture in the middle covers. None if it can't be made."""
    key = (px, label)
    if key not in _DISCS:
        try:
            import numpy as np
            half = px / 2.0
            yy, xx = np.mgrid[0:px, 0:px]
            dx, dy = xx + 0.5 - half, yy + 0.5 - half
            d = np.hypot(dx, dy)
            rr = d / half
            turn = np.degrees(np.arctan2(dy, dx))

            def fan(at, wide):
                off = (turn - at + 180.0) % 360.0 - 180.0
                return np.exp(-(off / wide) ** 2)

            light = (fan(-116, 11) + 0.55 * fan(-116, 32) + 0.95 * fan(64, 13) + 0.50 * fan(64, 34)
                     + 0.66 * fan(-20, 9) + 0.32 * fan(-20, 24) + 0.34 * fan(160, 15))
            ridges = np.interp(d, np.arange(px), np.random.default_rng(7).random(px))       # every ring catches the light a little differently
            level = 15.0 + (ridges - 0.5) * 5.0 + light * (0.78 + 0.44 * ridges) * 66.0
            near = np.clip((rr - 0.42) / 0.5, 0.0, 1.0)
            level = level * (0.82 + 0.18 * near)
            for gap in (0.69, 0.83):                                                        # where one track ends and the next begins
                level *= 1.0 - 0.22 * np.exp(-((d - gap * half) / (0.008 * half + 0.6)) ** 2)
            for line in (0.645, 0.76, 0.89):                                                # thin bright rings, seen even out of the light
                level += 4.0 * np.exp(-((d - line * half) / 0.75) ** 2)
            level = np.where(rr < label + 0.07, 12.0 + light * 30.0, level)                 # the smooth ring round the label
            level = np.where(rr > 0.945, 22.0 + light * 48.0, level)                        # the raised rim
            level += 42.0 * np.exp(-((d - (half - 1.6)) / 0.9) ** 2) * (0.3 + 0.7 * np.clip(light, 0, 1))
            alpha = np.clip(half - d, 0.0, 1.0)
            grey = (np.clip(level, 0, 255) * alpha).astype(np.uint8)                        # already multiplied by how solid it is
            dots = np.dstack([grey, grey, np.minimum(255, grey + (3 * alpha).astype(np.uint8)), (255 * alpha).astype(np.uint8)])
            dots[..., 0], dots[..., 2] = dots[..., 2].copy(), dots[..., 0].copy()          # stored blue first
            _DISCS[key] = _bitmap(dots)
        except ImportError:
            _DISCS[key] = None
    return _DISCS[key]


def record(cv, path, cx, cy, r, angle, platter=True):
    """A vinyl record: the black disc with its light (which stays put), and the song's picture turning in the middle."""
    label = 0.50 if r > 24 else 0.56
    rim = 4.0 if r > 24 else 2.0
    if platter:
        cv.fill_ellipse(cx - r - rim, cy - r - rim, 2 * (r + rim), 2 * (r + rim), gfx.argb(46, 46, 50, 1.0))    # the platter it lies on
        _ring(cv, cx, cy, r + rim - 0.5, W(0.14), 1.0)
    px = int(round(2 * r * cv.scale))
    disc = _vinyl(px, label)
    if disc:
        cards._draw_image(cv, disc[0], cx - r, cy - r, 2 * r, 2 * r, float(px), float(px))
    else:
        cv.fill_ellipse(cx - r, cy - r, 2 * r, 2 * r, gfx.argb(22, 22, 24, 1.0))
    _label(cv, path, cx, cy, r * label, angle)
    _ring(cv, cx, cy, r * label, gfx.argb(8, 8, 10, 0.9), 1.4)                   # smooths the picture's edge
    pin = max(2.0, r * 0.055)
    cv.fill_ellipse(cx - pin, cy - pin, 2 * pin, 2 * pin, gfx.argb(225, 225, 230, 1.0))
    cv.fill_ellipse(cx - pin * 0.4, cy - pin * 0.4, pin * 0.8, pin * 0.8, gfx.argb(40, 40, 44, 1.0))


def _ring(cv, cx, cy, r, color, width):
    p = cv.path_ellipse(cx - r, cy - r, 2 * r, 2 * r)
    cv.stroke_path(p, color, width)
    cv.del_path(p)


def _line(cv, x1, y1, x2, y2, color, width):
    p = cv.new_path()
    gfx.gp.GdipAddPathLine(p, x1, y1, x2, y2)
    cv.stroke_path(p, color, width, round_cap=True)
    cv.del_path(p)


def _fit(cv, text, size, family, room):
    if cv.measure(text, size, family)[0] <= room:
        return text
    while len(text) > 3 and cv.measure(text + "\u2026", size, family)[0] > room:
        text = text[:-1].rstrip()
    return text + "\u2026"


def _glyph(cv, kind, cx, cy, color):
    if kind == "play":
        cv.fill_polygon([(cx - 4, cy - 7), (cx - 4, cy + 7), (cx + 8, cy)], color)
    elif kind == "pause":
        cv.fill_round_rect(cx - 6, cy - 7, 4, 14, 1.5, color)
        cv.fill_round_rect(cx + 2, cy - 7, 4, 14, 1.5, color)
    elif kind == "stop":
        cv.fill_round_rect(cx - 6, cy - 6, 12, 12, 2, color)
    elif kind in ("next", "prev"):
        d = 1 if kind == "next" else -1
        cv.fill_polygon([(cx - 6 * d, cy - 6), (cx - 6 * d, cy + 6), (cx + 3 * d, cy)], color)
        cv.fill_round_rect(cx + 3 * d - (0 if d > 0 else 3), cy - 6, 3, 12, 1, color)


def _button(cv, kind, x, cy, size, action, hits, main=False, on=False):
    """Only play has a circle. A switch that is on turns blue and changes its shape too (a filled heart, a dot under the infinity)."""
    mid = x + size / 2.0
    ink = gfx.argb(*BLUE, 1.0) if on else W(0.92)
    if main:
        cv.fill_ellipse(x, cy - size / 2.0, size, size, gfx.argb(*BLUE, 1.0))
    if kind == "heart":
        _heart(cv, mid, cy, ink, on)
    elif kind == "repeat":
        _repeat(cv, mid, cy, ink, on)
        if on:
            cv.fill_ellipse(mid - 2, cy + 9, 4, 4, ink)
    else:
        _glyph(cv, kind, mid, cy, ink)
    hits.append((x, cy - size / 2.0, size, size, action))


def _curves(cv, points):
    """A smooth closed shape from (start, then control, control, end for every curve)."""
    p = cv.new_path()
    for n in range(0, len(points) - 1, 3):
        (x1, y1), (x2, y2), (x3, y3), (x4, y4) = points[n:n + 4]
        gfx.gp.GdipAddPathBezier(p, x1, y1, x2, y2, x3, y3, x4, y4)
    gfx.gp.GdipClosePathFigure(p)
    return p


def _heart(cv, cx, cy, color, full):
    half = [(0, 8), (-3.2, 5.6), (-9.5, 1.6), (-9.5, -2.9), (-9.5, -5.9), (-7.2, -7.6), (-4.8, -7.6), (-2.7, -7.6), (-0.9, -6.4), (0, -4.6)]
    other = [(-x, y) for x, y in reversed(half[:-1])]                      # the right side is the left one in a mirror
    p = _curves(cv, [(cx + x, cy + y) for x, y in half + other])
    if full:
        cv.fill_path(p, color)
    cv.stroke_path(p, color, 1.7)
    cv.del_path(p)


def _repeat(cv, cx, cy, color, on):
    """The infinity sign: it goes on for ever. Thicker while it is on, and the line under the time says so."""
    loop = [(0, 0), (2.6, -3.3), (4.0, -4.8), (5.8, -4.8), (8.4, -4.8), (10.2, -2.7), (10.2, 0), (10.2, 2.7), (8.4, 4.8), (5.8, 4.8),
            (4.0, 4.8), (2.6, 3.3), (0, 0)]
    p = _curves(cv, [(cx + x, cy + y) for x, y in loop + [(-2.6, -3.3), (-4.0, -4.8), (-5.8, -4.8), (-8.4, -4.8), (-10.2, -2.7), (-10.2, 0),
                                                        (-10.2, 2.7), (-8.4, 4.8), (-5.8, 4.8), (-4.0, 4.8), (-2.6, 3.3), (0, 0)]])
    cv.stroke_path(p, color, 2.4 if on else 1.9)
    cv.del_path(p)


def _pill(cv, x, y, label, chosen, action, hits):
    wide = cv.measure(label, 12, SEMI)[0] + 24
    if chosen:
        cv.fill_round_rect(x, y, wide, 32, 16, W(0.14))
    cv.text(x + 12, y + 8, label, 12, W(0.95) if chosen else W(0.6), SEMI)
    hits.append((x, y, wide, 32, action))
    return wide


def _clock(seconds):
    return "%d:%02d" % (seconds // 60, seconds % 60)


def _progress(cv, s, left, y, room, hits):
    """How far the song is, the time passed and its length at the two ends. A click anywhere along it jumps there."""
    done = min(1.0, s["at"] / s["dur"]) if s["dur"] > 0 else 0.0
    cv.fill_round_rect(left, y + 70, room, 4, 2, W(0.18))
    if s["dur"] <= 0:
        return
    if done > 0:
        cv.fill_round_rect(left, y + 70, max(4.0, room * done), 4, 2, gfx.argb(*BLUE, 1.0))
    cv.fill_ellipse(left + room * done - 5, y + 67, 10, 10, W(1.0))
    cv.text(left, y + 80, _clock(s["at"]), 12, W(0.65), SEG)
    cv.text(left + room - cv.measure(_clock(s["dur"]), 12, SEG)[0], y + 80, _clock(s["dur"]), 12, W(0.65), SEG)
    for n in range(SEEKS):
        hits.append((left + room * n / float(SEEKS), y + 56, room / float(SEEKS), 32, "music:seek:%.3f" % ((n + 0.5) / SEEKS)))


def _middle(cv, x, wide, y, text):
    for i, line in enumerate(text.split("\n")):
        cv.text(x + (wide - cv.measure(line, 14, SEG)[0]) / 2.0, y + 20 * i, line, 14, W(0.62), SEG)


def _ideas(cv, lib, x, y, wide, hits):
    """Songs you might like: a record each, and a plus to put it on your list."""
    ideas = lib["suggest"]
    if not ideas:
        words = "Finding songs you might like\u2026" if lib["looking"] else (
            "No ideas yet. Try again in a while." if lib["liked"] else "Press the heart on a song, or add your own,\nand I'll suggest more like them.")
        _middle(cv, x, wide, y + 28, words)
        return
    step = (wide - 32) / 4.0
    for i, one in enumerate(ideas):
        mx = x + 16 + step * i + step / 2.0
        left = mx - 34
        record(cv, one["cover"], left + 42, y + 32, 26, 0.0, platter=False)          # peeking out of its sleeve
        _square(cv, one["cover"], left, y + 4, 56)
        bx, by = left + 56, y + 8                                      # the plus, on the sleeve's corner
        cv.fill_ellipse(bx - 10, by - 10, 20, 20, gfx.argb(46, 46, 50, 1.0))
        _ring(cv, bx, by, 9.5, W(0.30), 1.0)
        _line(cv, bx - 4.5, by, bx + 4.5, by, W(1.0), 1.8)
        _line(cv, bx, by - 4.5, bx, by + 4.5, W(1.0), 1.8)
        hits.append((bx - 16, by - 16, 32, 32, "music:save:%d" % i))
        for line, size, color, below in ((one["title"], 12, W(0.9), 66), (one["artist"], 12, W(0.5), 82)):
            name = _fit(cv, line, size, SEG, step - 8)
            cv.text(mx - cv.measure(name, size, SEG)[0] / 2.0, y + below, name, size, color, SEG)
        hits.append((mx - step / 2.0 + 2, y, step - 4, 98, "music:pick:%d" % i))


def _mine(cv, c, lib, x, y, wide, hits):
    """Your own list, three lines at a time; the mouse wheel moves through it."""
    songs = lib["liked"]
    if not songs:
        _middle(cv, x, wide, y + 28, "No songs yet. Press Add songs and type or paste\nyour list, with commas between the songs.")
        c["_smax"] = 0
        return
    view = ROW * ROWS
    c["_smax"] = max(0, ROW * len(songs) - view)
    c["scroll"] = off = max(0.0, min(float(c["_smax"]), float(c.get("scroll", 0))))
    p = cv.path_round_rect(x + 8, y, wide - 16, view, 2)
    cv.clip_path(p)
    for i, one in enumerate(songs):
        ry = y + i * ROW - off
        if not -ROW < ry - y < view:
            continue
        left = x + 16
        if one["on"]:                                                   # the one that is playing: the blue mark, and brighter
            _glyph(cv, "play", left + 6, ry + 16, gfx.argb(*BLUE, 1.0))
        else:
            n = "%d" % (i + 1)
            cv.text(left + 6 - cv.measure(n, 12, SEG)[0] / 2.0, ry + 8, n, 12, W(0.45), SEG)
        title = _fit(cv, one["title"], 14, SEMI if one["on"] else SEG, wide - 190)
        cv.text(left + 24, ry + 6, title, 14, W(1.0 if one["on"] else 0.88), SEMI if one["on"] else SEG)
        used = cv.measure(title, 14, SEMI if one["on"] else SEG)[0]
        cv.text(left + 34 + used, ry + 8, _fit(cv, one["artist"], 12, SEG, wide - 100 - used), 12, W(0.5), SEG)
        cx, cy = x + wide - 28, ry + 16
        _line(cv, cx - 4, cy - 4, cx + 4, cy + 4, W(0.45), 1.4)
        _line(cv, cx + 4, cy - 4, cx - 4, cy + 4, W(0.45), 1.4)
        if ry >= y - 4 and ry + ROW <= y + view + 4:                    # only whole lines can be clicked
            hits.append((cx - 16, ry, 32, ROW, "music:drop:%d" % i))
            hits.append((x + 12, ry, wide - 60, ROW, "music:mine:%d" % i))
    cv.clip_reset()
    cv.del_path(p)
    if c["_smax"]:
        thumb = max(24.0, view * view / float(view + c["_smax"]))
        cv.fill_round_rect(x + wide - 8, y + (view - thumb) * off / c["_smax"], 3, thumb, 1.5, W(0.35))


def paint(cv, c, x, y, wide, hits):
    s = vo_music.now()
    hits.append((x + wide - 36, y + 4, 32, 32, "close"))
    cx_, cy_ = x + wide - 20, y + 20
    _line(cv, cx_ - 4, cy_ - 4, cx_ + 4, cy_ + 4, W(0.6), 1.6)
    _line(cv, cx_ + 4, cy_ - 4, cx_ - 4, cy_ + 4, W(0.6), 1.6)
    if not s:
        cv.text(x + 16, y + 16, "Nothing is playing", 14, W(0.92), SEMI)
        _below(cv, c, x, y + 48, wide, hits)
        return
    going = not s["paused"]
    path, away = _swap(s)
    card_shape = cv.path_round_rect(x, y, wide, 152, 18.5)
    cv.clip_path(card_shape)
    px, py = int(round(wide * cv.scale)), int(round(152 * cv.scale))
    glow = _glow(path, px, py)
    if glow:
        cards._draw_image(cv, glow[0], x, y, wide, 152, float(px), float(py))
    record(cv, path, x + 14 + 62 - 170 * away, y + 14 + 62, 62, _angle(going))
    cv.clip_reset()
    cv.del_path(card_shape)
    left = x + 160
    room = wide - 160 - 16
    title = _fit(cv, s["title"], 20, SEMI, room - 64)                # room for the heart beside it and the cross
    cv.text(left, y + 16, title, 20, W(1.0), SEMI)
    _button(cv, "heart", left + cv.measure(title, 20, SEMI)[0] + 4, y + 30, 32, "music:like", hits, on=s["liked"])
    by = s["artist"] or "YouTube"
    cv.text(left, y + 44, _fit(cv, "An ad is playing" if s["ad"] else by, 14, SEG, room), 14, W(0.72), SEG)
    _progress(cv, s, left, y, room, hits)
    cy, at = y + 124, left + (room - 216) / 2.0                      # the five controls, centred under the bar
    _button(cv, "repeat", at, cy, 32, "music:repeat", hits, on=s["repeat"])
    _button(cv, "prev", at + 44, cy, 32, "music:prev", hits)
    _button(cv, "play" if s["paused"] else "pause", at + 88, cy, 40, "music:toggle", hits, main=True)
    _button(cv, "next", at + 140, cy, 32, "music:next", hits)
    _button(cv, "stop", at + 184, cy, 32, "music:stop", hits)
    _below(cv, c, x, y + 152, wide, hits)


def _below(cv, c, x, y, wide, hits):
    """Under the record: songs you might like, or your own list."""
    lib = vo_music.library()
    mine = c.get("tab") == "mine"
    cv.fill_rect(x + 16, y, wide - 32, 1, W(0.10))
    used = _pill(cv, x + 12, y + 8, "Suggestions", not mine, "music:tab:suggest", hits)
    _pill(cv, x + 16 + used, y + 8, "My songs  %d" % len(lib["liked"]) if lib["liked"] else "My songs", mine, "music:tab:mine", hits)
    add = "Add songs"
    ax = x + wide - 12 - (cv.measure(add, 12, SEMI)[0] + 24)
    cv.stroke_round_rect(ax + .5, y + 8.5, x + wide - 12 - ax - 1, 31, 15.5, W(0.22), 1.0)
    cv.text(ax + 12, y + 16, add, 12, W(0.9), SEMI)
    hits.append((ax, y + 8, x + wide - 12 - ax, 32, "music:add"))
    if mine:
        _mine(cv, c, lib, x, y + 48, wide, hits)
    else:
        _ideas(cv, lib, x, y + 48, wide, hits)


def paint_dock(cv, s, x, y, wide, hits):
    """While music plays the resting bar keeps a small record: the song, pause and stop. A click anywhere else opens the whole player."""
    going = not s["paused"]
    record(cv, s["cover"], x + 8 + 24, y + 26, 24, _angle(going))
    left = x + 68
    room = wide - 68 - 88
    cv.text(left, y + 8, _fit(cv, s["title"], 14, SEMI, room), 14, W(1.0), SEMI)
    cv.text(left, y + 28, _fit(cv, "An ad is playing" if s["ad"] else (s["artist"] or "YouTube"), 12, SEG, room), 12, W(0.6), SEG)
    cy = y + 26
    _button(cv, "play" if s["paused"] else "pause", x + wide - 80, cy, 32, "music:toggle", hits, main=True)
    _button(cv, "stop", x + wide - 40, cy, 32, "music:stop", hits)
    hits.append((x, y, wide - 88, 52, "music:open"))

"""Timer card, four looks (variant 1-4). Built from the block vocabulary in docs.voiceos.com/integrations/reference/glance-blocks
(header with the timer glyph, countdown, progress ring/bar, stats, badges), drawn in our own style."""
import math
import time

import vo_gfx as gfx
from vo_cards import W, RGB, SEMI

LIGHT = "Segoe UI Light"
BLUE, GREEN, ORANGE, RED = "#2f8cff", "#34c759", "#ff9f0a", "#ff453a"


def remaining(c):
    if c.get("paused"):
        return float(c.get("left", 0))
    if c.get("end"):
        return max(0.0, c["end"] - time.time())
    return float(c.get("left", 0))


def fmt(sec, long=False):
    s = int(math.ceil(sec))
    h, r = divmod(s, 3600)
    m, s = divmod(r, 60)
    return "%d:%02d:%02d" % (h, m, s) if (h or long) else "%d:%02d" % (m, s)


def height(cv, c):
    return {3: 78, 5: 124}.get(int(c.get("variant", 3)), 78)


def _fresh(c):
    """Running timers draw from the saved timer (so pause / +1 min show at once)."""
    if c.get("id") and int(c.get("variant", 1)) != 5:
        try:
            import vo_user
            st = vo_user.timer_state(c["id"])
        except Exception:
            st = None
        if st:
            d = dict(c)
            d.update(st)
            return d
    return c


def _arc(cv, cx, cy, r, frac, col, wd):
    if frac <= 0:
        return
    p = cv.new_path()
    gfx.gp.GdipAddPathArc(p, cx - r, cy - r, 2 * r, 2 * r, -90.0, min(359.9, 360.0 * frac))
    cv.stroke_path(p, col, wd)
    cv.del_path(p)


def _ring(cv, cx, cy, r, frac, col, wd=7):
    cv.stroke_ellipse(cx - r, cy - r, 2 * r, 2 * r, W(0.12), wd)
    _arc(cv, cx, cy, r, frac, col, wd)
    a = math.radians(-90 + 360.0 * min(frac, 0.9999))
    if frac > 0.01:                                           # round end cap
        cv.fill_ellipse(cx + r * math.cos(a) - wd / 2.0, cy + r * math.sin(a) - wd / 2.0, wd, wd, col)
    cv.fill_ellipse(cx - wd / 2.0, cy - r - wd / 2.0, wd, wd, col)


def _glyph(cv, x, y, s, col):
    """Stopwatch glyph: stroked circle, top button and a hand."""
    r = s * 0.42
    cx, cy = x + s / 2.0, y + s * 0.58
    cv.stroke_ellipse(cx - r, cy - r, 2 * r, 2 * r, col, max(1.4, s * 0.09))
    cv.fill_round_rect(cx - s * 0.1, y + s * 0.02, s * 0.2, s * 0.09, 1.5, col)
    p = cv.new_path()
    gfx.gp.GdipStartPathFigure(p)
    gfx.gp.GdipAddPathLine(p, cx, cy, cx + r * 0.55, cy - r * 0.45)
    cv.stroke_path(p, col, max(1.4, s * 0.09))
    cv.del_path(p)


def _btn(cv, x, y, w, h, label, hits, act, fill=None, ink=None):
    cv.fill_round_rect(x, y, w, h, h / 2.0, fill or W(0.10))
    tw = cv.measure(label, 12.5, SEMI)[0]
    cv.text(x + (w - tw) / 2.0, y + (h - 17) / 2.0, label, 12.5, ink or W(0.95), SEMI)
    hits.append((x, y, w, h, act))


def _pause_icon(cv, cx, cy, s, col, paused):
    if paused:
        p = cv.new_path()
        gfx.gp.GdipStartPathFigure(p)
        gfx.gp.GdipAddPathLine(p, cx - s * 0.3, cy - s * 0.5, cx - s * 0.3, cy + s * 0.5)
        gfx.gp.GdipAddPathLine(p, cx - s * 0.3, cy + s * 0.5, cx + s * 0.5, cy)
        gfx.gp.GdipClosePathFigure(p)
        cv.fill_path(p, col)
        cv.del_path(p)
    else:
        cv.fill_round_rect(cx - s * 0.4, cy - s * 0.5, s * 0.28, s, 1.5, col)
        cv.fill_round_rect(cx + s * 0.12, cy - s * 0.5, s * 0.28, s, 1.5, col)


def _chip(cv, x, y, text, tone):
    col = {"good": GREEN, "bad": RED, "warn": ORANGE}.get(tone, "#8e8e93")
    tw = cv.measure(text, 11, SEMI)[0] + 18
    cv.fill_round_rect(x, y, tw, 20, 10, RGB(col, 0.18))
    cv.text(x + 9, y + 2.5, text, 11, RGB(col), SEMI)
    return tw


def paint(cv, c, x, y, w, hits):
    c = _fresh(c)
    tid = c.get("id", "")
    v = int(c.get("variant", 3))
    if v == 5:
        return _paint_up(cv, c, x, y, w, hits)
    h = height(cv, c)
    rem = remaining(c)
    total = float(c.get("total") or rem or 1)
    frac = max(0.0, min(1.0, rem / total))
    done = rem <= 0
    paused = bool(c.get("paused"))
    tone = GREEN if done else (ORANGE if paused else BLUE)
    label = c.get("label") or "Timer"
    ends = time.strftime("%I:%M %p", time.localtime(c.get("end") or time.time() + rem)).lstrip("0")
    state = "Done" if done else ("Paused" if paused else "Running")
    stone = "good" if done else ("warn" if paused else "neutral")
    if v == 3:                                              # ---- 3  Compact: the smallest card (ring + one line)
        cv.fill_rect(x, y, w, h, RGB("#0d0d10"))
        cx, cy = x + 16 + 22, y + h / 2.0
        _ring(cv, cx, cy, 19, frac, RGB(tone), 4.5)
        _glyph(cv, cx - 7, cy - 8, 14, W(0.8))
        cv.text(x + 72, y + 14, label, 14, W(0.92), SEMI)
        cv.text(x + 72, y + 36, ("Done" if done else ("Paused  -  " if paused else "")) + fmt(rem) + ("" if done else "  left"), 13, W(0.6))
        t = fmt(rem)
        bx = x + w - 16 - 36
        cv.fill_ellipse(bx, cy - 18, 36, 36, W(0.10))
        hits.append((bx, cy - 18, 36, 36, "timer:cancel:" + tid))
        for d in (-1, 1):
            p = cv.new_path()
            gfx.gp.GdipStartPathFigure(p)
            gfx.gp.GdipAddPathLine(p, bx + 18 - 5 * d, cy - 5, bx + 18 + 5 * d, cy + 5)
            cv.stroke_path(p, W(0.9), 1.8)
            cv.del_path(p)
        bx2 = bx - 44
        cv.fill_ellipse(bx2, cy - 18, 36, 36, W(0.10))
        _pause_icon(cv, bx2 + 18, cy, 12, W(0.95), paused)
        hits.append((bx2, cy - 18, 36, 36, "timer:pause:" + tid))


def _paint_up(cv, c, x, y, w, hits):
    """Time's up: same dark card as the running timer, with a full green ring and a check."""
    h = height(cv, c)
    cv.fill_rect(x, y, w, h, RGB("#0d0d10"))
    cx, cy = x + 16 + 26, y + 16 + 26
    cv.fill_ellipse(cx - 26, cy - 26, 52, 52, RGB(GREEN, 0.14))
    cv.stroke_ellipse(cx - 24, cy - 24, 48, 48, RGB(GREEN), 4)
    q = cv.new_path()
    gfx.gp.GdipStartPathFigure(q)
    gfx.gp.GdipAddPathLine(q, cx - 10, cy + 1, cx - 2, cy + 9)
    gfx.gp.GdipAddPathLine(q, cx - 2, cy + 9, cx + 11, cy - 8)
    cv.stroke_path(q, RGB(GREEN), 3.6)
    cv.del_path(q)
    cv.text(x + 84, y + 15, "Time's up", 21, W(), SEMI)
    cv.text(x + 84, y + 45, "%s  -  finished %s" % (c.get("label") or "Timer", time.strftime("%I:%M %p").lstrip("0")), 12.5, W(0.55))
    by = y + h - 16 - 32
    lab = str(c.get("label", ""))
    cv.fill_round_rect(x + 16, by, w - 32 - 2 * 92, 32, 16, W(0.96))
    sw = w - 32 - 2 * 92
    tw = cv.measure("Stop", 13, SEMI)[0]
    cv.text(x + 16 + (sw - tw) / 2.0, by + 6.5, "Stop", 13, RGB("#0d0d10"), SEMI)
    hits.append((x + 16, by, sw, 32, "timer:stop"))
    _btn(cv, x + w - 16 - 84 - 8 - 84, by, 84, 32, "+1 min", hits, "timer:again:60:" + lab)
    _btn(cv, x + w - 16 - 84, by, 84, 32, "+5 min", hits, "timer:again:300:" + lab)

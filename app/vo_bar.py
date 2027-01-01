"""The bar ("Agent Notch"): drawing code and the layered, never-activating Win32 window.

All sizes are logical pixels taken from the original program's renderer (see MECHANICS.md):
body width 440, shoulder (flare / corner radius) 31, top band 37, composer row 38 (22 line + 16
padding), 2px above and 8px below it -> height 85.  The canvas adds a margin for the soft shadow.
"""
import ctypes
import threading
import os
import math
import time
from ctypes import wintypes as wt

HERE = os.path.dirname(os.path.abspath(__file__))
import vo_agent
import vo_gfx as gfx
import vo_win as w
import vo_blur

BODY_W = 440
BAR_H = 85
SHOULDER = 31
BAND_H = 37
COMPOSER_TOP = BAND_H + 2
COMPOSER_H = 38
MARGIN = 14
CANVAS_W = BODY_W + 2 * SHOULDER + 2 * MARGIN   # 530
PEEK_W, PEEK_H, PEEK_SH = 166, 11, 5                         # hover: the strip widens 16 px and grows 6 px (the original's hover affordance); a click opens the bar
DOCK_REST_H, DOCK_OPEN_H = 94, 192                           # a running timer docked on the resting bar / opened on hover
REC_W, REC_H, REC_SH = 352, 40, 13                           # recording a conversation: a slim pill that stays while the bar rests
MUSIC_W, MUSIC_H = REC_W, 56                  # the small record player that stays on the resting bar while music plays
CANVAS_H = BAR_H + 16                           # 101
ORB = 18
NAME = "EDITH"
ORB_CX = MARGIN + SHOULDER + 9 + 14             # centre of the 28px voice-control slot
ORB_CY = BAND_H / 2.0
TEXT_X = MARGIN + SHOULDER + 12 + 16
TEXT_CY = COMPOSER_TOP + COMPOSER_H / 2.0
FONT = "Segoe UI"       # one typeface for everything on the bar, the same as the cards (the original's stack fell back to Arial on Windows)
FONT_SEMI = "Segoe UI Semibold"
TEXT_COLOR = (236, 239, 247, 0.62)
ERROR_TEXT = (255, 178, 178, 0.96)
WAVE_BARS = 26
WAVE_BAR_W = 2.5
WAVE_PITCH = 5.5
WAVE_MIN_H = 2.0
WAVE_MAX_H = 26.0

BLUE_GLOW = (56, 189, 248)
RED_GLOW = (255, 69, 58)


def _c(rgb, a=1.0):
    return gfx.argb(rgb[0], rgb[1], rgb[2], a)


def _tri(x):
    """0..1..0 triangle wave of x (period 1)."""
    x = x - math.floor(x)
    return 1 - abs(2 * x - 1)


def _bounce(p):
    if p < 0.4:
        return 1 - (1 - p / 0.4) ** 3
    if p < 0.52:
        return 1.0
    if p < 0.92:
        return 1 - ((p - 0.52) / 0.40) ** 3
    return 0.0


def draw_copy(cv, card, hits):
    """Two small buttons at the right of the header, Copy and Wrong?: they take no extra height."""
    def pill(right, label, action):
        tw, th = cv.measure(label, 12, FONT_SEMI, True)
        wd = tw + 18
        x, y = right - wd, BAND_H / 2.0 - 11
        quiet = label in ("Copy", "Wrong?", "Replace")      # words only: they wait there without asking to be looked at
        cv.text(x + 9, y + 11 - th / 2.0, label, 12, gfx.argb(255, 255, 255, 0.5 if quiet else 0.9), FONT_SEMI, True)
        hits.append((x - 3, y - 6, wd + 6, 34, action))
        return x

    left = pill(MARGIN + SHOULDER + BODY_W - 22, "Copied" if time.monotonic() - card.get("copied", -9.0) < 1.6 else "Copy", "copy")
    left = pill(left - 8, "Noted" if card.get("noted") else "Wrong?", "problem")
    if card.get("replace") or card.get("replaced"):
        pill(left - 8, card.get("replaced") or "Replace", "replace")


def say_fit(cv, view):
    """A message or an error: (width of the slim pill, the name's width, the text as it fits on one line)."""
    text = " ".join((view.get("text") or "").split())
    name = cv.text_width_spaced(NAME, 12, 1.8, bold=True)
    dot = 20 if view.get("recording") else 0
    room = BODY_W - 40 - 12 - name - dot
    if cv.measure(text, 14, FONT)[0] > room:
        while len(text) > 4 and cv.measure(text + "\u2026", 14, FONT)[0] > room:
            text = text[:-1].rstrip()
        text += "\u2026"
    return int(round(max(270, min(BODY_W, name + 12 + cv.measure(text, 14, FONT)[0] + 40 + dot)))), name, text


def draw_said(cv, left, pw, view, t):
    """The name and the message on one line in the middle of the slim pill."""
    _w, name, text = say_fit(cv, view)
    tw, th = cv.measure(text or "Ag", 14, FONT)
    fade = min(1.0, max(0.0, t - view.get("since", 0)) / 0.16)
    if view.get("recording"):
        draw_red_dot(cv, left + 16, 16.0, 3.5, t)
    x = left + pw / 2.0 - (name + 12 + tw) / 2.0
    draw_name(cv, x, 8.0, 12, 0.5 * fade, spacing=1.8)
    col = ERROR_TEXT if view["mode"] == "error" else (255, 255, 255, 0.82)
    cv.text(x + name + 12, 16.0 - th / 2.0, text, 14, _c(col[:3], col[3] * fade), FONT)


def draw_live_wave(cv, cx, cy, view, t):
    """Listening: your voice as a waveform across the middle of the pill, newest on the right, fading out at both ends."""
    f = min(1.0, max(0.0, t - view.get("since", 0)) / 0.2)
    hs = list(view.get("wave") or [])[-WAVE_BARS:]
    hs = [WAVE_MIN_H] * (WAVE_BARS - len(hs)) + hs
    left = cx - (WAVE_BARS * WAVE_PITCH - (WAVE_PITCH - WAVE_BAR_W)) / 2.0
    for i, h in enumerate(hs):
        tb = max(0.0, min(1.0, (h - WAVE_MIN_H) / (WAVE_MAX_H - WAVE_MIN_H)))
        edge = min(1.0, (min(i, WAVE_BARS - 1 - i) + 1) / 6.0)
        g = int(round(150 + (tb ** 1.2) * 105))
        h = max(WAVE_BAR_W, h * 0.8)
        cv.fill_round_rect(left + i * WAVE_PITCH, cy - h / 2.0, WAVE_BAR_W, h, WAVE_BAR_W / 2.0, gfx.argb(g, g, g, f * edge))


def draw_red_dot(cv, cx, cy, r, t):
    """EDITH is recording: a red dot that breathes slowly."""
    a = 1.0 if w.reduce_motion() else 0.72 + 0.28 * math.cos(t * 2 * math.pi / 2.4)
    cv.fill_ellipse(cx - r, cy - r, 2 * r, 2 * r, gfx.argb(255, 69, 58, a))


def draw_recording(cv, px, pw, view, t, hits):
    """The recording pill: the dot, what it is doing, the time, your voices as they come in, and Stop."""
    rec, cy = view["rec"], REC_H / 2.0
    draw_red_dot(cv, px + 16, cy, 4.0, t)
    label = "Listening" if rec["hears"] else "No sound"
    tw, th = cv.measure(label, 13, FONT_SEMI)
    cv.text(px + 28, cy - th / 2.0, label, 13, gfx.argb(255, 255, 255, 0.92), FONT_SEMI)
    cv.text(px + 28 + 62, cy - th / 2.0, rec["time"], 13, gfx.argb(255, 255, 255, 0.6), FONT_SEMI)
    n = 18
    hs = ([WAVE_MIN_H] * n + list(view.get("wave") or []))[-n:]
    left = px + 146
    for i, h in enumerate(hs):
        tb = max(0.0, min(1.0, (h - WAVE_MIN_H) / (WAVE_MAX_H - WAVE_MIN_H)))
        g, h = int(round(130 + tb * 125)), max(WAVE_BAR_W, h * 0.8)
        cv.fill_round_rect(left + i * WAVE_PITCH, cy - h / 2.0, WAVE_BAR_W, h, WAVE_BAR_W / 2.0, gfx.argb(g, g, g, min(1.0, (min(i, n - 1 - i) + 1) / 4.0)))
    sw, sx = 68, px + pw - 68 - 7
    cv.fill_round_rect(sx, cy - 13, sw, 26, 13, gfx.argb(255, 255, 255, 0.14))
    cv.fill_round_rect(sx + 13, cy - 4.5, 9, 9, 2, gfx.argb(255, 69, 58, 1.0))
    cv.text(sx + 28, cy - th / 2.0, "Stop", 13, gfx.argb(255, 255, 255, 0.95), FONT_SEMI)
    hits.append((sx - 6, 0, sw + 13, REC_H, "rec:stop"))


def draw_left_indicator(cv, ocx, ocy, mode, view, t):
    """Compact band (listening / loading): the orb morphs into 4 volume bars, or 4 bouncing dots.
    Constants from MorphingOrbWaveform: 4 bars, 2.5px wide, 1.5px gap each side, heights 2..17, grey 110 -> white."""
    age = max(0.0, t - view.get("since", 0))
    left = ocx - 11.0 + 1.5
    if mode == "listening":
        f = min(1.0, age / 0.28)
        if f < 1.0:   # orb shrinks to 0.75 and fades while the bars fade in (280ms)
            draw_orb(cv, ocx, ocy, ORB, t, False, 1.0 - 0.25 * f)
            cv.fill_ellipse(ocx - 9, ocy - 9, 18, 18, gfx.argb(0, 0, 0, f))
        hs = view.get("wave") or []
        for i in range(4):
            h = hs[-1 - i] if len(hs) > i else WAVE_MIN_H
            tb = max(0.0, min(1.0, (h - WAVE_MIN_H) / (WAVE_MAX_H - WAVE_MIN_H)))
            g = int(round(110 + (tb ** 1.5) * 145))
            col = gfx.argb(g, g, g, f)
            bx = left + i * 5.5
            if h <= 2.5:
                cv.fill_ellipse(bx, ocy - h / 2.0, 2.5, h, col)
            else:
                cv.fill_round_rect(bx, ocy - h / 2.0, 2.5, h, 1.25, col)
    else:   # loading: bars collapse to dots that hop one after another (period 1150ms, stagger 0.13)
        env = min(1.0, age / 0.18)
        for i in range(4):
            ph = (t / 1.15 - i * 0.13) % 1.0
            h2 = _bounce(ph)
            dp = 1e-3
            speed = (_bounce((ph + dp) % 1.0) - _bounce((ph - dp) % 1.0)) / (2 * dp)
            stretch = min(1.0, abs(speed) / 7.5)
            squash = math.exp(-((ph - 0.94) ** 2) / (2 * 0.05 * 0.05))
            sy = 1 + 0.16 * stretch - 0.14 * squash
            sx = 1 - 0.16 * stretch * 0.6 + 0.14 * squash * 0.85
            sy, sx = 1 + (sy - 1) * env, 1 + (sx - 1) * env
            ty = -0.24 * ORB * h2 * env
            if w.reduce_motion():
                ty, sy, sx = 0.0, 1.0, 1.0                        # the dots glow in turn but no longer hop
            g = int(round(110 + h2 * env * 145))
            cx = left + i * 5.5 + 1.25
            cy = ocy + ty
            if h2 * env > 0.04:
                for k, (gr, a) in enumerate(((1.25 + 1.5 * h2 * env, 0.05), (1.25 + 0.8 * h2 * env, 0.07))):
                    cv.fill_ellipse(cx - gr, cy - gr, 2 * gr, 2 * gr, gfx.argb(255, 255, 255, a * h2 * env))
            cv.fill_ellipse(cx - 1.25 * sx, cy - 1.25 * sy, 2.5 * sx, 2.5 * sy, gfx.argb(g, g, g, 1.0))


_ORB_CLOCK = {"t": None, "phase": 0.0}
_ORB_FRAMES, _ORB_COLS, _ORB_CELL, _ORB_TURN = 240, 16, 72, 12.0      # frames in orb/orb_sky.png and seconds for one round of the drift


def draw_orb(cv, cx, cy, size, t, spin, scale=1.0):
    """EDITH's orb: evening clouds drifting behind a glass lens, faster while it works (built by orb/make_sky_orb.py)."""
    import vo_cards
    d = size * scale
    last = _ORB_CLOCK["t"]
    if last is None or t != last:                      # its own clock, so a change of speed never makes the clouds jump
        step = 0.0 if last is None else max(0.0, min(0.1, t - last))
        _ORB_CLOCK["phase"] += step * (2.5 if spin else 1.0)
        _ORB_CLOCK["t"] = t
    frame = 0 if w.reduce_motion() else int(_ORB_CLOCK["phase"] / _ORB_TURN * _ORB_FRAMES) % _ORB_FRAMES
    img = vo_cards.sheet(os.path.join(os.path.dirname(os.path.abspath(__file__)), "orb", "orb_sky.png"))
    if img:
        vo_cards.draw_cell(cv, img, frame, _ORB_COLS, _ORB_CELL, 1, _ORB_CELL - 2, cx - d / 2.0, cy - d / 2.0, d)
    else:
        cv.fill_ellipse(cx - d / 2.0, cy - d / 2.0, d, d, gfx.argb(150, 128, 196))


def draw_glow(cv, cx, cy, size, rgb, alpha_mul, pulse):
    """Soft coloured halo behind the orb (pulses while listening, red on errors)."""
    rad = (size / 2.0 + 9) * (0.96 + 0.08 * pulse)
    a = alpha_mul * (0.65 + 0.35 * pulse)
    cv.radial_fill_ellipse(cx, cy, rad, rad,
                           [(0.0, gfx.argb(rgb[0], rgb[1], rgb[2], 0.0)),
                            (0.22, gfx.argb(rgb[0], rgb[1], rgb[2], 0.04 * a)),
                            (0.45, gfx.argb(rgb[0], rgb[1], rgb[2], 0.11 * a)),
                            (0.7, gfx.argb(rgb[0], rgb[1], rgb[2], 0.2 * a)),
                            (1.0, gfx.argb(rgb[0], rgb[1], rgb[2], 0.26 * a))])


def draw_key_chip(cv, x, cy, label):
    """Dark 'keyboard key' chip: 10px semibold text, 6/2px padding, 8px radius, white 12% fill."""
    tw, th = cv.measure(label, 10, FONT_SEMI, True)
    wd = tw + 12 + 2
    ht = 13.33 + 4 + 2
    y = cy - ht / 2.0
    cv.fill_round_rect(x, y, wd, ht, 8, gfx.argb(255, 255, 255, 0.12))
    cv.stroke_round_rect(x + 0.5, y + 0.5, wd - 1, ht - 1, 7.5, gfx.argb(255, 255, 255, 0.02), 1.0)
    cv.text(x + 1 + 6, cy - th / 2.0 + 0.5, label, 10, gfx.argb(255, 255, 255, 0.7), FONT_SEMI, True)
    return x + wd


def draw_shadow(cv, path):
    """A soft edge from three wide strokes (nine looked the same and took twice as long, every frame)."""
    for pen_w in (15.3, 9.6, 4.0):
        cv.stroke_path(path, gfx.argb(0, 0, 0, 0.038), pen_w)


def _bezier(x1, y1, x2, y2, x):
    """CSS cubic-bezier(x1, y1, x2, y2) evaluated at time fraction x."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(24):
        m = (lo + hi) / 2.0
        bx = 3 * (1 - m) ** 2 * m * x1 + 3 * (1 - m) * m * m * x2 + m ** 3
        if bx < x:
            lo = m
        else:
            hi = m
    m = (lo + hi) / 2.0
    return 3 * (1 - m) ** 2 * m * y1 + 3 * (1 - m) * m * m * y2 + m ** 3


OPEN_MS, OPEN_BEZ = 280, (0.2, 0.8, 0.2, 1.0)      # original openingTiming
CLOSE_MS, CLOSE_BEZ = 200, (0.45, 0.0, 0.55, 1.0)  # original closingTiming


def paint(cv, view, t):
    _paint(cv, view, t)
    cv.clear_base_clip()
    cv.clip_reset()
    v = view.get("_veil")
    cf = view.get("cfade", 1.0)
    if v and cf < 1.0:      # content eases in from the black surface while the shape grows
        body = cv.path_notch(v[0], 0, v[1], v[2], v[3])
        cv.fill_path(body, gfx.argb(0, 0, 2, (1.0 - cf) * 0.98))
        cv.del_path(body)


def vo_cards_max_lines():
    import vo_cards
    return vo_cards.MAX_TEXT_LINES


def draw_name(cv, x, y, size, alpha, right=False, spacing=2.4):
    """The EDITH wordmark (always on the bar). x is the left edge, or the right edge when right=True."""
    if alpha <= 0.01:
        return
    wd = cv.text_width_spaced(NAME, size, spacing, bold=True)
    cv.text_spaced(x - wd if right else x, y, NAME, size, gfx.argb(255, 255, 255, alpha), spacing, bold=True)


def docked_size(dock, song):
    """The resting bar while something stays on it (a timer, a record, or both): (width, height, shoulder)."""
    if dock:
        return float(BODY_W), float(DOCK_REST_H + (MUSIC_H if song else 0)), float(SHOULDER)
    return float(MUSIC_W), float(MUSIC_H), float(REC_SH)


def _paint(cv, view, t):
    """Draw one frame of the bar into canvas `cv` (logical units)."""
    cv.clear()
    mode = view["mode"]
    x0 = MARGIN
    compact = mode in ("listening", "transcribing", "thinking")
    said = mode in ("message", "error")
    e = 1.0
    card = view.get("card") if mode == "card" else None
    bar_h = BAR_H
    if card:
        bar_h = BAND_H + 6 + vo_agent.card_height(cv, card) + vo_agent.card_gap(card)
    # shadow (shifted down a little), then the black silhouette
    cv.new_path  # noqa
    if compact:   # NOTCH_COMPACT_BAND_WIDTH_PX 270, NOTCH_RECORDING_BAND_HEIGHT_PX 32, NOTCH_COMPACT_CORNER_RADIUS_PX 13
        px0, pw, ph_, psh = (CANVAS_W - (270 + 26)) / 2.0, 270, 32, 13
    elif said:
        pw, ph_, psh = say_fit(cv, view)[0], 32, 13
        px0 = (CANVAS_W - (pw + 2 * psh)) / 2.0
    else:
        px0, pw, ph_, psh = x0, BODY_W, bar_h, SHOULDER
        e = view.get("hover", 0.0) if mode == "idle" else 1.0
        if mode == "idle" and view.get("drop"):          # a file is being dragged over the top: a pill to drop it on
            e = 1.0
            px0, pw, ph_, psh = (CANVAS_W - (300 + 26)) / 2.0, 300, 46, 13
        elif mode == "idle":     # resting strip (150 x 4-5 px in the original) growing into a medium rectangle on hover
            ee = e * e * (3 - 2 * e)
            pw = 150 + (PEEK_W - 150) * ee
            ph_ = 5 + (PEEK_H - 5) * ee
            psh = 4 + (PEEK_SH - 4) * ee
            px0 = (CANVAS_W - (pw + 2 * psh)) / 2.0
    dock = view.get("dock") if mode == "idle" else None
    rec = view.get("rec") if mode == "idle" and not view.get("drop") else None
    song = view.get("music") if mode == "idle" and not view.get("drop") and not view.get("rec") else None
    if rec:
        dock, e = None, 1.0
        pw, ph_, psh = float(REC_W), float(REC_H), float(REC_SH)
        px0 = (CANVAS_W - (pw + 2 * psh)) / 2.0
    if dock or song:
        pw, ph_, psh = docked_size(dock, song)
        px0 = (CANVAS_W - (pw + 2 * psh)) / 2.0
        e = 1.0
    sz = view.get("size")        # animated silhouette (open / close transitions): (width, height, shoulder)
    if sz:
        pw, ph_, psh = sz
        px0 = (CANVAS_W - (pw + 2 * psh)) / 2.0
        view["_veil"] = (px0, pw, ph_, psh)
    only = view.get("_content_only")             # just what is on the card, for the picture reused while it opens
    # no shadow under the bar: flat black against the top of the screen reads as part of the screen, not a thing lying on it
    body = cv.path_notch(px0, 0, pw, ph_, psh)
    bd = None if only else view.get("_backdrop")
    if bd is not None and (mode != "idle" or sz or dock):        # frosted desktop under the see-through parts
        cv.clip_path(body)
        cv.draw_backdrop(bd, 0, 0, CANVAS_W, ph_ + 14)
        cv.clip_reset()
    if only:
        pass
    elif card and card.get("kind") in ("email", "calendar", "slack", "discord", "jira"):
        # tall panels only. original: linear-gradient(180deg, rgba(0,0,2,.98) 0%, same 48%, rgba(0,0,0,0) 100%) - solid, then fades out at the bottom
        stop = ph_ * 0.48
        top = cv.path_round_rect(0, -20, CANVAS_W, stop + 20, 0.5)
        cv.clip_path(top)
        cv.fill_path(body, gfx.argb(0, 0, 2, 0.98))
        cv.del_path(top)
        low = cv.path_round_rect(0, stop, CANVAS_W, ph_ - stop + 40, 0.5)
        cv.clip_path(low)
        cv.linear_fill_path(body, (0, stop), (0, ph_), gfx.argb(0, 0, 2, 0.98), gfx.argb(0, 0, 0, 0.0))
        cv.del_path(low)
        cv.clip_reset()
    else:
        cv.fill_path(body, gfx.argb(0, 0, 0, 1.0))
    if sz:
        cv.set_base_clip(body)      # content may not spill outside the growing / shrinking shape
    cv.del_path(body)
    layer = view.get("_layer")
    if layer is not None:
        cv.draw_canvas(layer)
        return
    if mode == "idle" and view.get("drop"):
        label = "Drop a file to summarise and file it"
        tw = cv.measure(label, 14, FONT)[0]
        cv.text(CANVAS_W / 2.0 - tw / 2.0 + 10, 14, label, 14, _c(TEXT_COLOR[:3], 0.92), FONT)
        cv.fill_round_rect(CANVAS_W / 2.0 - tw / 2.0 - 14, 17, 11, 12, 2, _c(TEXT_COLOR[:3], 0.8))      # a small file glyph
        return
    if rec:
        hits = view["_hits"]
        del hits[:]
        draw_recording(cv, (CANVAS_W - REC_W) / 2.0, REC_W, view, t, hits)
        return
    if dock or song:
        hits = view["_hits"]
        del hits[:]
        if dock:
            c = dict(dock)
            c["variant"] = 3
            vo_agent.paint_card(cv, c, MARGIN + SHOULDER + 12, 6, hits)
        if song:                                  # the record that is on: under the timer, or on its own
            import vo_player
            if dock:
                cv.fill_rect(MARGIN + SHOULDER + 12, DOCK_REST_H - 4, BODY_W - 24, 1, gfx.argb(255, 255, 255, 0.10))
                vo_player.paint_dock(cv, song, MARGIN + SHOULDER + 12, DOCK_REST_H - 1, BODY_W - 24, hits)
            else:
                vo_player.paint_dock(cv, song, (CANVAS_W - MUSIC_W) / 2.0, 2, MUSIC_W, hits)
        return
    if mode == "idle":
        return

    if said:
        draw_said(cv, px0 + psh, pw, view, t)
        return

    if compact:
        if view.get("recording"):                 # still recording while you ask something
            draw_red_dot(cv, px0 + psh + 16, 16.0, 3.5, t)
        if mode == "listening":
            draw_live_wave(cv, px0 + psh + pw / 2.0, 16.0, view, t)
        else:                                   # the hopping dots, with what it is busy doing beside them
            mid = px0 + psh + pw / 2.0
            label = view.get("status") or ""
            if label:
                if cv.measure(label, 12, FONT_SEMI, True)[0] > 200:
                    while len(label) > 4 and cv.measure(label + "\u2026", 12, FONT_SEMI, True)[0] > 200:
                        label = label[:-1].rstrip()
                    label += "\u2026"
                tw, th = cv.measure(label, 12, FONT_SEMI, True)
                left = mid - (tw + 32) / 2.0
                cv.text(left + 32, 16.0 - th / 2.0, label, 12, gfx.argb(255, 255, 255, 0.7), FONT_SEMI, True)
                mid = left + 11
            draw_left_indicator(cv, mid, 16.0, "loading", view, t)
        return


    # fade-in of changing content
    age = max(0.0, t - view.get("since", 0))
    fade = min(1.0, age / 0.16)

    # ---- row 1: orb (and waveform / dots) ----
    orb_scale = 1.0
    if mode == "listening":                       # the orb only breathes a little; no halo around it
        pulse = 0.5 + 0.5 * math.sin(t * 2 * math.pi / 1.3)
        orb_scale = 1.0 + 0.05 * pulse
    draw_orb(cv, ORB_CX, ORB_CY, ORB, t, spin=mode in ("transcribing", "listening", "thinking"), scale=orb_scale)

    if view.get("recording"):
        cv.fill_ellipse(ORB_CX + 2.5, ORB_CY - 11.5, 11, 11, gfx.argb(0, 0, 0, 1.0))
        draw_red_dot(cv, ORB_CX + 8, ORB_CY - 6, 3.5, t)

    if not (card and view.get("text")):
        draw_name(cv, ORB_CX + 22, BAND_H / 2.0 - 8, 12, 0.55)

    cx_mid = MARGIN + SHOULDER + BODY_W / 2.0
    if mode == "listening":
        heights = view.get("wave") or []
        n = WAVE_BARS
        left = cx_mid - (n * WAVE_PITCH - (WAVE_PITCH - WAVE_BAR_W)) / 2.0
        pad = [WAVE_MIN_H] * (n - len(heights)) + list(heights[-n:])
        for i, hgt in enumerate(pad):
            tb = max(0.0, min(1.0, (hgt - WAVE_MIN_H) / (WAVE_MAX_H - WAVE_MIN_H)))
            lvl = tb ** 1.5
            g = 110 + lvl * (255 - 110)
            bx = left + i * WAVE_PITCH
            cv.fill_round_rect(bx, BAND_H / 2.0 - hgt / 2.0, WAVE_BAR_W, hgt, WAVE_BAR_W / 2.0,
                               gfx.argb(g, g, g, min(1.0, fade * 1.2)))
    elif mode in ("transcribing", "thinking"):
        # four dots hopping one after another (the original's "loading" morph)
        for i in range(4):
            ph = (t / 1.15 - i * 0.13)
            ph -= math.floor(ph)
            if ph < 0.4:
                hh = 1 - (1 - ph / 0.4) ** 3
            elif ph < 0.52:
                hh = 1.0
            elif ph < 0.92:
                u = (ph - 0.52) / 0.4
                hh = 1 - u ** 3
            else:
                hh = 0.0
            g = 110 + hh * 145
            dx = cx_mid + (i - 1.5) * 9
            cy = BAND_H / 2.0 + 3 - (0.0 if w.reduce_motion() else 5.5 * hh)
            cv.fill_ellipse(dx - 1.75, cy - 1.75, 3.5, 3.5, gfx.argb(g, g, g, 1.0))

    # ---- answer card ----
    if card:
        hits = view["_hits"]
        del hits[:]
        q = view.get("text") or ""
        room = 225 if card.get("kind") == "answer" and card.get("text") else 285     # the two buttons need the space
        if card.get("replace") or card.get("replaced"):
            room = 150
        if cv.measure(q, 14, FONT)[0] > room:
            while len(q) > 4 and cv.measure(q + "\u2026", 14, FONT)[0] > room:
                q = q[:-1].rstrip()
            q += "\u2026"
        cv.text(ORB_CX + 22, BAND_H / 2.0 - 9, q, 14, _c(TEXT_COLOR[:3], 0.6), FONT)
        vo_agent.paint_card(cv, card, MARGIN + SHOULDER + 12, BAND_H + 6, hits)
        if card.get("kind") == "answer" and card.get("text") and not card.get("streaming"):
            draw_copy(cv, card, hits)
        return

    # ---- row 2: text line ----
    if mode == "compose" and (view.get("text") or ""):
        txt = view["text"]
        if cv.measure(txt, 15, FONT)[0] > 330:                  # show the end of a long line (binary search for where to start)
            lo, hi = 0, len(txt) - 1
            while lo < hi:
                mid = (lo + hi) // 2
                if cv.measure(txt[mid:], 15, FONT)[0] > 330:
                    lo = mid + 1
                else:
                    hi = mid
            txt = txt[lo:]
        _, th = cv.measure(txt, 15, FONT)
        endx = cv.text_spaced(TEXT_X, TEXT_CY - th / 2.0 + 1.0, txt, 15, _c(TEXT_COLOR[:3], 0.95), 0.2, FONT)
        if int(t / 0.53) % 2 == 0:
            cv.fill_rect(endx - 2, TEXT_CY - 9, 1.5, 18, _c(TEXT_COLOR[:3], 0.9))
    elif mode in ("idle", "compose"):
        a = TEXT_COLOR[3]
        x = TEXT_X
        _, th = cv.measure("Type or hold", 15, FONT)
        x = cv.text_spaced(x, TEXT_CY - th / 2.0 + 1.0, "Type or hold", 15, _c(TEXT_COLOR[:3], a), 0.2, FONT)
        x += 5 - 0.2
        for label in view["keys"]:
            x = draw_key_chip(cv, x, TEXT_CY, label) + 5
        cv.text_spaced(x, TEXT_CY - th / 2.0 + 1.0, "to speak", 15, _c(TEXT_COLOR[:3], a), 0.2, FONT)
        if mode == "compose" and int(t / 0.53) % 2 == 0:
            cv.fill_rect(TEXT_X - 3, TEXT_CY - 9, 1.5, 18, _c(TEXT_COLOR[:3], 0.9))
    else:
        txt = view.get("text") or ""
        col = ERROR_TEXT if mode == "error" else TEXT_COLOR
        _, th = cv.measure(txt or "Ag", 15, FONT)
        cv.text_spaced(TEXT_X, TEXT_CY - th / 2.0, txt, 15, _c(col[:3], col[3] * fade), 0.2, FONT)


# --------------------------------------------------------------------------------------
class BarWindow:
    CLASS = "VoiceNotchBar"
    ID_HISTORY, ID_DASH, ID_QUIT = 1001, 1002, 1003
    TIMER_ID = 1

    def __init__(self, controller):
        self.ctl = controller
        self.hwnd = None
        self.scale = w.system_scale()
        self.frost = vo_blur.Frost()
        self.frost.log = controller.log
        self._dc = None
        self._bmp = None
        self._old = None
        self._cv = None
        self._bits = ctypes.c_void_p()
        self._wndproc = w.WNDPROC(self._proc)
        self._last_top = 0.0
        self._ch = CANVAS_H

    # window creation --------------------------------------------------------
    def create(self):
        gfx.start()
        hinst = w.kernel32.GetModuleHandleW(None)
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(w.WNDCLASSEXW)
        wc.style = w.CS_DBLCLKS
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.hCursor = w.user32.LoadCursorW(None, ctypes.cast(32512, wt.LPCWSTR))
        wc.lpszClassName = self.CLASS
        w.user32.RegisterClassExW(ctypes.byref(wc))
        ex = w.WS_EX_LAYERED | w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE
        self.hwnd = w.user32.CreateWindowExW(ex, self.CLASS, "Voice Notch bar", w.WS_POPUP, 0, 0, 10, 10,
                                             None, None, hinst, None)
        self.ctl.log("frosted backdrop: %s" % ("on" if vo_blur.exclude_from_capture(self.hwnd) and vo_blur.Image else "off"))
        vo_blur.exclude_from_capture(self.hwnd)                          # so the frosted copy of the desktop never contains the bar itself
        self._make_surface()
        self.render()
        w.user32.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE)
        self.render()
        w.user32.SetTimer(self.hwnd, self.TIMER_ID, 16, None)
        self._go, self._frame_due, self._last_top = threading.Event(), False, getattr(self, "_last_top", 0.0)
        threading.Thread(target=self._pacer, name="frames", daemon=True).start()
        ctypes.windll.shell32.DragAcceptFiles(self.hwnd, True)          # drop a file on the bar to have it summarised
        self._taskbar_msg = w.user32.RegisterWindowMessageW("TaskbarCreated")
        w.tray_add(self.hwnd, os.path.join(HERE, "orb", "tray.ico"), "EDITH")

    def _make_surface(self):
        if self._cv:
            self._cv.close()
            w.gdi32.SelectObject(self._dc, self._old)
            w.gdi32.DeleteObject(self._bmp)
            w.gdi32.DeleteDC(self._dc)
        self.pw = int(round(CANVAS_W * self.scale))
        self.ph = int(round(self._ch * self.scale))
        screen = w.user32.GetDC(None)
        self._dc = w.gdi32.CreateCompatibleDC(screen)
        bi = w.BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(w.BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = self.pw
        bi.bmiHeader.biHeight = -self.ph
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = w.BI_RGB
        self._bmp = w.gdi32.CreateDIBSection(screen, ctypes.byref(bi), w.DIB_RGB_COLORS,
                                             ctypes.byref(self._bits), None, 0)
        w.user32.ReleaseDC(None, screen)
        self._old = w.gdi32.SelectObject(self._dc, self._bmp)
        self._cv = gfx.Canvas(self.pw, self.ph, self.scale, scan0=self._bits.value)
        sw = w.user32.GetSystemMetrics(w.SM_CXSCREEN)
        self.x = int((sw - self.pw) / 2)
        self.y = 0

    def _animate(self, view, now):
        """Open/close transitions with the original's timing: grow 280 ms cubic-bezier(.2,.8,.2,1), shrink 200 ms (.45,0,.55,1).
        Returns ((w, h, shoulder), content_fade) while a transition runs, else (None, 1)."""
        mode = view["mode"]
        card = view.get("card") if mode == "card" else None
        bar_h = BAR_H
        if card:
            bar_h = BAND_H + 6 + vo_agent.card_height(self._cv, card) + vo_agent.card_gap(card)
        if mode in ("listening", "transcribing", "thinking"):
            key, tgt = ("compact",), (270.0, 32.0, 13.0)
        elif mode in ("message", "error"):
            pw = say_fit(self._cv, view)[0]
            key, tgt = ("say", pw), (float(pw), 32.0, 13.0)
        elif mode == "idle" and view.get("rec") and not view.get("drop"):
            key, tgt = ("rec",), (float(REC_W), float(REC_H), float(REC_SH))
        elif mode == "idle" and (view.get("dock") or view.get("music")) and not view.get("drop"):
            tgt = docked_size(view.get("dock"), view.get("music"))
            key = ("idle", "dock", tgt[0], tgt[1])
        elif mode == "idle":
            e = view.get("hover", 0.0)
            ee = e * e * (3 - 2 * e)
            tgt = (150 + (PEEK_W - 150) * ee, 5 + (PEEK_H - 5) * ee, 4 + (PEEK_SH - 4) * ee)
            key = ("idle",)
        elif card and card.get("streaming"):
            key, tgt = ("stream",), (float(BODY_W), float(bar_h), float(SHOULDER))       # typing: the lower edge follows the text, no new animation per line
        else:
            key, tgt = ("full", int(round(bar_h))), (float(BODY_W), float(bar_h), float(SHOULDER))
        streaming = bool(card and card.get("streaming"))
        cur = getattr(self, "_cur", None)
        if cur is None:
            self._cur, self._key, self._anim = tgt, key, False
            return None, 1.0
        if key != self._key:
            grow = tgt[1] > cur[1] + 0.5 or tgt[0] > cur[0] + 0.5
            self._from, self._t0, self._grow = cur, now, grow
            self._dur = (OPEN_MS if grow else CLOSE_MS) / 1000.0
            if w.reduce_motion():
                self._dur = 0.14                                  # reduced motion: a short fade instead of the springy growth
            self._bez = OPEN_BEZ if grow else CLOSE_BEZ
            self._key, self._anim = key, True
        dt, self._glide_t = min(0.05, max(0.0, now - getattr(self, "_glide_t", now))), now
        self._gliding = False
        if not self._anim:
            if streaming and not w.reduce_motion() and abs(tgt[1] - cur[1]) > 0.4:
                h = cur[1] + (tgt[1] - cur[1]) * (1.0 - math.exp(-dt / 0.07))       # a new line slides open instead of jumping
                self._gliding = True
                self._cur = (tgt[0], h, tgt[2])
                return self._cur, 1.0
            self._cur = tgt
            return (tgt, 1.0) if streaming else (None, 1.0)         # (the shape is passed on while typing so the text is clipped to the stretching edge)
        p = min(1.0, (now - self._t0) / self._dur)
        self._p = p
        k = _bezier(*self._bez, p)
        f = self._from
        self._cur = tuple(f[i] + (tgt[i] - f[i]) * k for i in range(3))
        if p >= 1.0:
            self._anim = False
            self._cur = tgt
            return (tgt, 1.0) if streaming else (None, 1.0)
        cf = min(1.0, max(0.0, (p - 0.3) / 0.5)) if self._grow else min(1.0, p / 0.6)
        return self._cur, cf

    def render(self):
        if not self.hwnd:
            return
        t = time.monotonic()
        view = dict(self.ctl.view())
        if view["mode"] in ("listening", "transcribing") and getattr(self.ctl, "listen_kind", "") == "dictation":
            view["mode"] = "idle"                          # dictation shows the small pill at the bottom of the screen instead
        need = CANVAS_H
        if view["mode"] == "card" and view.get("card"):
            need = int(BAND_H + 6 + vo_agent.card_height(self._cv, view["card"]) + vo_agent.card_gap(view["card"]) + 16)
            self.vis_h = need - 16                       # the card's real height; the window itself is wider and taller than what you see
            if view["card"].get("kind") == "recap":
                import vo_recap
                need = max(need, int(BAND_H + 6 + vo_recap.full_height(self._cv, view["card"]) + vo_agent.card_gap(view["card"]) + 16))
            elif view["card"].get("streaming"):            # typing: the surface is made big enough once, so it isn't rebuilt every time a line is added
                need = max(need, int(BAND_H + 6 + 18 + 22 * vo_cards_max_lines() + 14 + (46 if view["card"].get("buttons") else 0) + vo_agent.card_gap(view["card"]) + 16))
        if view["mode"] == "idle" and (view.get("dock") or view.get("music")) and not view.get("rec"):
            need = int(docked_size(view.get("dock"), view.get("music"))[1]) + 16
        size, cf = self._animate(view, t)
        if size and not self._grow and view["mode"] == "idle" and getattr(self, "_lastview", None):
            view = dict(self._lastview)                  # closing: keep drawing what was on screen and fade it out
            cf = max(0.0, 1.0 - self._p / 0.55)
            need = CANVAS_H
        elif view["mode"] != "idle" or view.get("rec") or view.get("dock") or view.get("music"):
            self._lastview = view
        if size:
            view["size"], view["cfade"] = size, cf
            need = max(need, int(size[1]) + 18)          # keep the surface tall enough for the closing shape
        if need > self._ch or (not size and need != self._ch):
            self._ch = need
            self._make_surface()
        opening = size and self._anim and self._grow and view["mode"] == "card" and view.get("card") and not view["card"].get("streaming")
        fr = self.frost
        shown = view.get("card") if view["mode"] == "card" else None
        if fr.enabled and shown and shown.get("kind") in ("email", "calendar", "slack", "discord", "jira"):    # only these fade out: elsewhere the black hides it
            cur = fr.current
            if cur is None or cur.w != self.pw or (not self._anim and time.monotonic() - fr.stamp > 2.0):      # never a new capture mid-movement
                fr.request(self.x, self.y, self.pw, self.ph)
            view["_backdrop"] = cur
        elif fr.current is not None and view["mode"] != "card":
            fr.drop()
        if view["mode"] == "idle" and view.get("rec") and not size and not view.get("drop"):
            if t - getattr(self, "_rec_drawn", 0.0) < 0.05:
                return                                   # 20 pictures a second are plenty for the small wave, for as long as the talk lasts
            self._rec_drawn = t
        song = view.get("music") if view["mode"] == "idle" else None
        if view["mode"] == "card" and view.get("card") and view["card"].get("kind") == "music":
            import vo_music
            song = vo_music.now()
        if song and not size and not view.get("drop"):
            import vo_player
            if t - getattr(self, "_spun", 0.0) < (0.2 if song["paused"] and not vo_player.busy(song) else 0.031):
                return                                   # 30 pictures a second turn the record smoothly; a paused one hardly needs any
            self._spun = t
        resting = view["mode"] == "idle" and not view.get("rec") and not view.get("dock") and not view.get("music") and not size and not view.get("hover", 0.0) and not view.get("drop")
        if resting and getattr(self, "_rest_drawn", None) == self._ch:
            return                                       # the thin resting strip hasn't changed: don't repaint and recomposite it 60 times a second
        self._rest_drawn = self._ch if resting else None
        if opening:
            view["_layer"] = self._content_layer(view, t)
        paint(self._cv, view, t)
        pos = w.POINT(self.x, self.y)
        size = w.SIZE(self.pw, self.ph)
        src = w.POINT(0, 0)
        bf = w.BLENDFUNCTION(w.AC_SRC_OVER, 0, 255, w.AC_SRC_ALPHA)
        w.user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self._dc,
                                     ctypes.byref(src), 0, ctypes.byref(bf), w.ULW_ALPHA)

    def _content_layer(self, view, t):
        """The card's contents drawn once per opening: drawing a full card takes 10-35 ms, copying it about 2."""
        layer = getattr(self, "_layer", None)
        if layer is None or layer.w != self.pw or layer.h != self.ph:
            if layer is not None:
                layer.close()
            layer = self._layer = gfx.Canvas(self.pw, self.ph, self.scale)
            self._layer_key = None
        if (id(view["card"]), self._key, self._t0) != self._layer_key:      # a new opening
            v = dict(view, _content_only=True)
            v.pop("size", None)
            v.pop("_veil", None)
            v.pop("cfade", None)
            paint(layer, v, t)
            self._t0 = time.monotonic()            # start the clock after the slow first drawing, so the opening doesn't begin half way
            self._layer_key = (id(view["card"]), self._key, self._t0)
        return layer

    # -- frames at the screen's own speed, only while something is moving ----------
    WM_FRAME = 0x8000 + 7                          # WM_APP + 7

    def _moving(self):
        mode = self.ctl.view()["mode"]
        hover = getattr(self.ctl, "hover_e", 0.0)
        return bool(getattr(self, "_anim", False) or getattr(self, "_gliding", False) or 0.001 < hover < 0.999
                    or mode in ("listening", "transcribing", "thinking"))

    def _pacer(self):
        flush = ctypes.windll.dwmapi.DwmFlush      # returns at the next screen refresh
        while self.hwnd:
            self._go.wait(0.5)
            if not self._go.is_set() or not self.hwnd:
                continue
            start = time.perf_counter()
            flush()
            if time.perf_counter() - start < 0.002:
                time.sleep(0.006)                  # no composition to wait for (screen off): don't spin
            if not self._frame_due:
                self._frame_due = True
                w.user32.PostMessageW(self.hwnd, self.WM_FRAME, 0, 0)

    def _frame(self, ticking):
        now = time.monotonic()
        if ticking or now - getattr(self, "_tick_t", 0.0) >= 0.016:
            self._tick_t = now
            self.ctl.tick()
        else:
            self.ctl._update_hover(now)
        self.render()
        if self._moving():
            self._go.set()
        else:
            self._go.clear()
        if now - self._last_top > 2.0:
            self._last_top = now
            self.keep_on_top()

    def visible_rect(self):
        """Screen rectangle of the card you can actually see (the window around it is transparent and clicks pass through)."""
        half = (BODY_W / 2.0 + SHOULDER) * self.scale
        cx = self.x + self.pw / 2.0
        h = getattr(self, "vis_h", BAR_H) * self.scale
        return int(cx - half), self.y, int(cx + half), int(self.y + h)

    def take_focus(self):
        self._prev_fg = w.grab_focus(self.hwnd)
        return self._prev_fg

    def release_focus(self):
        w.give_focus_back(self.hwnd, getattr(self, "_prev_fg", None))

    def keep_on_top(self):
        w.user32.SetWindowPos(self.hwnd, w.HWND_TOPMOST, 0, 0, 0, 0,
                              w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE)

    # window procedure ---------------------------------------------------------
    def _proc(self, hwnd, msg, wp, lp):
        try:
            if msg == w.WM_TIMER and wp == self.TIMER_ID:
                if not self._go.is_set():          # while something moves, the frame pacer drives instead
                    self._frame(True)
                elif time.monotonic() - getattr(self, "_tick_t", 0.0) > 0.05:
                    self._go.clear()               # the pacer stalled: fall back to the timer
                return 0
            if msg == self.WM_FRAME:
                self._frame_due = False
                self._frame(False)
                return 0
            if msg == w.WM_TRAY:
                ev = lp & 0xFFFF
                if ev == 0x0202:                       # left click on the tray icon: show the window
                    self.ctl.open_dashboard("home")
                elif ev == 0x0205:                     # right click: the tray menu
                    self._tray_menu()
                return 0
            if msg == getattr(self, "_taskbar_msg", -1):
                w.tray_add(self.hwnd, os.path.join(HERE, "orb", "tray.ico"), "EDITH")
                return 0
            if msg == w.WM_CHAR:
                self.ctl.compose_input(chr(wp))
                return 0
            if msg == w.WM_ACTIVATE and (wp & 0xFFFF) == 0:
                self.ctl.compose_lost_focus()
                return 0
            if msg == 0x0233:                              # WM_DROPFILES
                try:
                    sh = ctypes.windll.shell32
                    sh.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
                    n = sh.DragQueryFileW(wp, 0, None, 0)
                    buf = ctypes.create_unicode_buffer(n + 1)
                    sh.DragQueryFileW(wp, 0, buf, n + 1)
                    sh.DragFinish(ctypes.c_void_p(wp))
                    self.ctl.file_dropped(buf.value)
                except Exception as exc:
                    self.ctl.log("drop failed: %r" % (exc,))
                return 0
            if msg == 0x020A:                              # mouse wheel: scroll a long answer
                self.ctl.card_scroll(ctypes.c_short((wp >> 16) & 0xFFFF).value)
                return 0
            if msg == w.WM_MOUSEACTIVATE:
                return w.MA_NOACTIVATE
            if msg == 0x0202 and self.ctl.mode == "idle" and not getattr(self.ctl, "dock_on", False) and self.ctl.hover_e > 0.5:
                self.ctl.open_composer()                      # click the hover rectangle: the full bar opens, ready to type
                return 0
            if msg == 0x0202 and (self.ctl.mode == "card" or (self.ctl.mode == "idle" and getattr(self.ctl, "dock_on", False))):   # left button up: card buttons / close
                cx = (lp & 0xFFFF) / self.scale
                cy = ((lp >> 16) & 0xFFFF) / self.scale
                for (hx, hy, hw, hh, act) in list(self.ctl.hits):
                    if hx <= cx <= hx + hw and hy <= cy <= hy + hh:
                        self.ctl.card_action(act)
                        return 0
                if self.ctl.mode == "idle" and self.ctl.notes:
                    self.ctl.open_composer()                  # anywhere else on the recording pill: ask something meanwhile
                    return 0
                if cy < BAND_H and self.ctl.mode == "card":
                    self.ctl.card_action("close")
                return 0
            if msg == w.WM_RBUTTONUP:
                self._context_menu()
                return 0
            if msg in (w.WM_DPICHANGED, w.WM_DISPLAYCHANGE):
                self.scale = w.system_scale()
                self._make_surface()
                return 0
            if msg == w.WM_DESTROY:
                w.user32.KillTimer(hwnd, self.TIMER_ID)
                w.user32.PostMessageW(None, w.WM_QUIT, 0, 0)
                return 0
        except Exception as exc:  # never let an exception escape into native code
            self.ctl.log("bar proc error: %r" % (exc,))
        return w.user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _tray_menu(self):
        pt = w.POINT()
        w.user32.GetCursorPos(ctypes.byref(pt))
        menu = w.user32.CreatePopupMenu()
        w.user32.AppendMenuW(menu, w.MF_STRING, 2001, "Settings")
        w.user32.AppendMenuW(menu, w.MF_STRING, 2002, "Show history")
        w.user32.AppendMenuW(menu, w.MF_SEPARATOR, 0, None)
        w.user32.AppendMenuW(menu, w.MF_STRING, 2003, "Paste last transcription")
        w.user32.AppendMenuW(menu, w.MF_SEPARATOR, 0, None)
        w.user32.AppendMenuW(menu, w.MF_STRING, 2004, "Restart")
        w.user32.AppendMenuW(menu, w.MF_STRING, 2005, "Quit")
        prev = w.user32.GetForegroundWindow()
        w.user32.SetForegroundWindow(self.hwnd)
        cmd = w.user32.TrackPopupMenu(menu, w.TPM_RETURNCMD | w.TPM_NONOTIFY | w.TPM_RIGHTBUTTON,
                                      pt.x, pt.y, 0, self.hwnd, None)
        w.user32.PostMessageW(self.hwnd, w.WM_NULL, 0, 0)
        w.user32.DestroyMenu(menu)
        if prev and prev != self.hwnd and cmd not in (2001, 2002):
            w.user32.SetForegroundWindow(prev)
        if cmd == 2001:
            self.ctl.open_dashboard("settings")
        elif cmd == 2002:
            self.ctl.open_dashboard("history")
        elif cmd == 2003:
            self.ctl.paste_last()
        elif cmd == 2004:
            self.ctl.restart()
        elif cmd == 2005:
            self.ctl.quit()

    def _context_menu(self):
        pt = w.POINT()
        w.user32.GetCursorPos(ctypes.byref(pt))
        menu = w.user32.CreatePopupMenu()
        w.user32.AppendMenuW(menu, w.MF_STRING, self.ID_HISTORY, "Open history")
        w.user32.AppendMenuW(menu, w.MF_STRING, self.ID_DASH, "Open dashboard")
        w.user32.AppendMenuW(menu, w.MF_SEPARATOR, 0, None)
        w.user32.AppendMenuW(menu, w.MF_STRING, self.ID_QUIT, "Quit")
        prev = w.user32.GetForegroundWindow()
        # a popup menu needs the foreground; hand focus back to the previous window afterwards
        w.user32.SetForegroundWindow(self.hwnd)
        cmd = w.user32.TrackPopupMenu(menu, w.TPM_RETURNCMD | w.TPM_NONOTIFY | w.TPM_RIGHTBUTTON,
                                      pt.x, pt.y, 0, self.hwnd, None)
        w.user32.PostMessageW(self.hwnd, w.WM_NULL, 0, 0)
        w.user32.DestroyMenu(menu)
        if prev and prev != self.hwnd:
            w.user32.SetForegroundWindow(prev)
        if cmd == self.ID_HISTORY:
            self.ctl.open_dashboard("history")
        elif cmd == self.ID_DASH:
            self.ctl.open_dashboard("home")
        elif cmd == self.ID_QUIT:
            self.ctl.quit()

    def run(self):
        msg = w.MSG()
        while w.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            w.user32.TranslateMessage(ctypes.byref(msg))
            w.user32.DispatchMessageW(ctypes.byref(msg))

    def destroy(self):
        if self.hwnd:
            w.tray_remove(self.hwnd)
            w.user32.DestroyWindow(self.hwnd)
            self.hwnd = None


def render_png(view, path, scale=2.0, t=1.0):
    """Offscreen render of a bar state to a PNG (used for the check pictures)."""
    gfx.start()
    ch = CANVAS_H
    if view.get("card"):
        tmp = gfx.Canvas(10, 10, 1.0)
        ch = int(BAND_H + 6 + vo_agent.card_height(tmp, view["card"]) + 30)
        tmp.close()
    view = dict(view, _hits=[])
    cv = gfx.Canvas(int(CANVAS_W * scale), int(ch * scale), scale)
    paint(cv, view, t)
    rc = cv.save_png(path)
    cv.close()
    return rc == 0

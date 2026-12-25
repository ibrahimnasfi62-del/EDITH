"""The history bar: a thin sliver on the left edge of the screen that opens into a panel of old chats.

Sizes come from the original program (see ..\\VoiceOS-Reference\\HISTORY-BAR.md): sliver 16 px wide (18 on hover),
5 status dots 6 px / 8 px apart, open panel 232 x 580 with 31 px right corners, search pill in a 91 px header,
rows 42 px / 12 px radius, day separators, 180 ms cubic-bezier(.4, 0, .2, 1) open and close.
Open it by hovering or clicking the sliver, or hold Alt and press ` (Shift+` goes back); release Alt to open the chat.
"""
import ctypes
import os
import re
import time
from ctypes import wintypes as wt
from datetime import datetime, timedelta

import vo_gfx as gfx
import vo_win as w
import vo_bar

HERE = os.path.dirname(os.path.abspath(__file__))
PANEL_W, PANEL_H = 232, 580
SLIVER_W, SLIVER_HOVER_W = 7, 11
SLIVER_H = 64
PEEK_W, PEEK_H = 16, 80                                      # hover: the sliver widens a little (the original: 16 px, 18 on hover); a click opens the panel
FOOT_H = 60
MORE_H = 34
FIRST_N = 5
BLACK = (0, 0, 2)
WIN_W, WIN_H = PANEL_W + 28, 640
SHOULDER = 31
HEAD_PAD = 14                       # space above the search box: the same as at its sides
HEADER_H = HEAD_PAD + 36 + 6
ROW_H, ROW_GAP = 38, 2
SEP_H = 28
FONT = "Segoe UI"
FONT_SEMI = "Segoe UI Semibold"
DOT = {"idle": (56, 59, 66), "working": (255, 255, 255), "waiting": (244, 198, 78), "error": (241, 108, 112), "completed": (95, 170, 255)}
OPEN_MS = 180
BEZ = (0.4, 0.0, 0.2, 1.0)
VK_BACKTICK = 0xC0
VK_ESCAPE = 0x1B
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_MOUSEWHEEL, WM_CHAR, WM_KEYDOWN, WM_ACTIVATE = 0x0200, 0x0201, 0x020A, 0x0102, 0x0100, 0x0006


def _c(rgb, a=1.0):
    return gfx.argb(rgb[0], rgb[1], rgb[2], a)


def day_label(iso, now=None):
    try:
        t = datetime.fromisoformat(iso).astimezone()
    except Exception:
        return ""
    now = (now or datetime.now().astimezone()).date()
    if t.date() == now:
        return "Today"
    if t.date() == now - timedelta(days=1):
        return "Yesterday"
    return t.strftime("%b %d").replace(" 0", " ")


def split_entry(item):
    """History entries are stored as 'question  ->  reply'. Returns (title, reply) or None for non-agent entries."""
    text = (item.get("text") or "")
    if "  ->  " not in text:
        return None
    q, r = text.split("  ->  ", 1)
    return q.strip(), r.strip()


def build_rows(items, seen, query=""):
    """Rows for the panel: ('sep', label) and ('row', entry-dict) in order, newest first."""
    rows, last = [], None
    q = query.strip().lower()
    for it in items:
        sp = split_entry(it)
        if not sp:
            continue
        title, reply = sp
        if q and q not in title.lower() and q not in reply.lower() and q not in (it.get("app") or "").lower():
            continue
        lab = day_label(it.get("time", ""))
        if lab != last:
            rows.append(("sep", lab))
            last = lab
        state = "error" if reply.lower().startswith(("couldn't", "could not", "i couldn't")) else ("idle" if it["id"] in seen else "completed")
        rows.append(("row", {"id": it["id"], "title": title, "reply": reply, "app": it.get("app", ""), "state": state}))
    return rows


_KINDS = (
    ("mail", r"\binbox\b|\bimbox\b|e-?mails?\b|gmail|\bmail\b|reply to"),
    ("weather", r"weather|forecast|\brain|temperature|sunny|snow|storm"),
    ("calendar", r"calendar|meeting|schedule|appointment|\bevents?\b"),
    ("timer", r"\btimer|\balarm|countdown|remind me"),
    ("file", r"summari[sz]e|this file|\bpdf\b|document|spreadsheet"),
    ("map", r"directions|where is|near me|\bmap\b|nearest|route to|how far"),
    ("pictures", r"pictures?|photos?|images?|look like|show me"),
    ("stock", r"\bstock|share price|bitcoin|nasdaq"),
    ("calc", r"calculate|how much power|torque|how long would|convert|percent|\d+\s*(?:volts?|amps?|kg|rpm|watts?)"),
    ("search", r"research|search|price of|\bnews\b|latest"),
)
KIND_COLORS = {"mail": ((31, 58, 95), (156, 196, 255)), "weather": ((58, 48, 16), (255, 205, 110)), "calendar": ((44, 31, 74), (201, 179, 255)),
               "timer": ((74, 42, 26), (255, 185, 138)), "file": ((24, 58, 52), (127, 224, 180)), "map": ((20, 58, 44), (127, 224, 180)),
               "pictures": ((74, 31, 51), (255, 159, 196)), "stock": ((20, 58, 36), (140, 230, 150)), "calc": ((40, 44, 70), (170, 180, 255)),
               "search": ((34, 52, 70), (150, 205, 240))}


def icon_kind(title, reply=""):
    """What a chat was about, from its question: picks the little icon in front of its row ('chat' = the plain orb)."""
    t = (title or "").lower()
    for kind, pat in _KINDS:
        if re.search(pat, t):
            return kind
    return "chat"


def _glyph(cv, kind, cx, cy, col):
    """A small line icon (about 13 px) centred on cx, cy."""
    def line(x1, y1, x2, y2, wd=1.5):
        p = cv.new_path()
        gfx.gp.GdipStartPathFigure(p)
        gfx.gp.GdipAddPathLine(p, cx + x1, cy + y1, cx + x2, cy + y2)
        cv.stroke_path(p, col, wd, True)
        cv.del_path(p)
    if kind == "mail":
        cv.stroke_round_rect(cx - 6.5, cy - 4.5, 13, 9, 1.8, col, 1.4)
        line(-6, -3.5, 0, 1); line(0, 1, 6, -3.5)
    elif kind == "weather":
        cv.stroke_ellipse(cx - 3.2, cy - 3.2, 6.4, 6.4, col, 1.4)
        for dx, dy in ((0, -6.2), (0, 6.2), (-6.2, 0), (6.2, 0)):
            line(dx * .75, dy * .75, dx * 1.05, dy * 1.05)
    elif kind == "calendar":
        cv.stroke_round_rect(cx - 6, cy - 5.5, 12, 11, 2, col, 1.4)
        line(-6, -2, 6, -2); line(-2.5, -7, -2.5, -4); line(2.5, -7, 2.5, -4)
    elif kind == "timer":
        cv.stroke_ellipse(cx - 6, cy - 5.2, 12, 12, col, 1.4)
        line(0, 0.8, 0, -3); line(0, 0.8, 2.6, 2.2); line(-2, -7.2, 2, -7.2)
    elif kind == "file":
        cv.stroke_round_rect(cx - 4.8, cy - 6.5, 9.6, 13, 1.8, col, 1.4)
        line(-2, -1.5, 2, -1.5, 1.2); line(-2, 1.5, 2, 1.5, 1.2)
    elif kind == "map":
        cv.stroke_ellipse(cx - 4.5, cy - 6.5, 9, 9, col, 1.4)
        line(-3.2, 1.2, 0, 6.5); line(3.2, 1.2, 0, 6.5)
    elif kind == "pictures":
        cv.stroke_round_rect(cx - 6.5, cy - 5, 13, 10, 2, col, 1.4)
        line(-6, 3, -2, -0.5); line(-2, -0.5, 1, 2); line(1, 2, 3, 0.2); line(3, 0.2, 6, 3)
    elif kind == "stock":
        line(-6, 4, -2, 0); line(-2, 0, 1, 2.5); line(1, 2.5, 6, -4); line(2.5, -4, 6, -4); line(6, -4, 6, -0.5)
    elif kind == "calc":
        line(-5, -2.5, 5, -2.5); line(0, -7, 0, 2); line(-5, 5, 5, 5); line(-5, 2.2, 5, 2.2, 1.2)
    elif kind == "search":
        cv.stroke_ellipse(cx - 6, cy - 6, 10, 10, col, 1.5)
        line(2, 2, 6.2, 6.2, 1.7)


def count_rows(rows):
    return sum(1 for k, _ in rows if k == "row")


def limit_rows(rows, n, expanded):
    if expanded:
        return rows
    out, c = [], 0
    for k, d in rows:
        if k == "row":
            if c >= n:
                break
            c += 1
        out.append((k, d))
    while out and out[-1][0] == "sep":
        out.pop()
    return out


def _trim(cv, text, size, maxw, family=FONT_SEMI, bold=True):
    if cv.measure(text, size, family, bold)[0] <= maxw:
        return text
    while len(text) > 1 and cv.measure(text + "...", size, family, bold)[0] > maxw:
        text = text[:-1]
    return text.rstrip() + "..."


def paint(cv, v, t):
    """v: e (0 closed .. 1 open), hover, rows, sel, scroll, query, search_focus, pinned, working, dots(list of states)."""
    cv.clear()
    e = v["e"]
    ee = e
    cy = WIN_H / 2.0
    sw = SLIVER_HOVER_W if v.get("hover") else SLIVER_W
    pw = sw + (PANEL_W - sw) * ee
    PH = v.get("panel_h", PANEL_H)
    ph = SLIVER_H + (PH - SLIVER_H) * ee
    r = 3.5 + (SHOULDER - 3.5) * ee
    pk = v.get("peek", 0.0) if e < 0.02 else 0.0
    if pk > 0.0:                                                     # the hover rectangle between the sliver and the full panel
        pkk = pk * pk * (3 - 2 * pk)
        pw = sw + (PEEK_W - sw) * pkk
        ph = SLIVER_H + (PEEK_H - SLIVER_H) * pkk
        r = 3.5 + (6 - 3.5) * pkk
    top = cy - ph / 2.0
    body = cv.path_side_notch(top, ph, pw, r)
    if e > 0.02:
        for i in range(8, 0, -1):          # soft shadow, shifted down a little
            sh = cv.path_side_notch(top + 3, ph, pw, r)
            cv.stroke_path(sh, gfx.argb(0, 0, 0, 0.012 * e), i * 1.6)
            cv.del_path(sh)
    cv.fill_path(body, gfx.argb(0, 0, 2, 0.98 + 0.02 * min(1.0, e * 2)))
    cv.del_path(body)
    if e < 0.35:
        return
    cf = min(1.0, max(0.0, (e - 0.55) / 0.45))
    if cf <= 0:
        return
    clip = cv.path_side_notch(top, ph, pw, r)
    cv.set_base_clip(clip)
    cv.del_path(clip)
    y_off = top
    # header: search pill + lock button
    px, py, pwid, phei = 14, y_off + HEAD_PAD, PANEL_W - 14 - 20 - 30 - 8, 36
    cv.fill_round_rect(px, py, pwid, phei, 18, _c((255, 255, 255), (0.13 if v.get("search_focus") else 0.07) * cf))      # no outline, only a soft fill
    cv.stroke_ellipse(px + 15, py + 11, 11, 11, _c((255, 255, 255), 0.55 * cf), 1.6)
    ln = cv.new_path()
    gfx.gp.GdipStartPathFigure(ln)
    gfx.gp.GdipAddPathLine(ln, px + 24, py + 22, px + 28.5, py + 26.5)
    cv.stroke_path(ln, _c((255, 255, 255), 0.55 * cf), 1.6)
    cv.del_path(ln)
    q = v.get("query") or ""
    if q:
        txt = _trim(cv, q, 13.5, pwid - 52, FONT, False)
        _, th = cv.measure(txt, 13.5, FONT)
        cv.text(px + 36, py + phei / 2 - th / 2, txt, 13.5, _c((255, 255, 255), 0.94 * cf), FONT)
        if v.get("search_focus") and int(t / 0.53) % 2 == 0:
            cv.fill_rect(px + 36 + cv.measure(txt, 13.5, FONT)[0] + 1, py + 9, 1.5, 18, _c((255, 255, 255), 0.9 * cf))
    else:
        _, th = cv.measure("Search", 13.5, FONT)
        cv.text(px + 36, py + phei / 2 - th / 2, "Search", 13.5, _c((255, 255, 255), 0.42 * cf), FONT)
        if v.get("search_focus") and int(t / 0.53) % 2 == 0:
            cv.fill_rect(px + 35, py + 9, 1.5, 18, _c((255, 255, 255), 0.9 * cf))
    lx, ly = PANEL_W - 20 - 30, py + 3
    pinned = v.get("pinned")
    cv.fill_ellipse(lx, ly, 30, 30, _c((255, 255, 255), (0.92 if pinned else 0.06) * cf))
    ic = _c((16, 17, 22) if pinned else (255, 255, 255), (1.0 if pinned else 0.7) * cf)
    cv.stroke_round_rect(lx + 9, ly + 14, 12, 8.5, 2, ic, 1.6)
    cv.stroke_round_rect(lx + 11.5, ly + 7.5, 7, 8, 3.5, ic, 1.6) if pinned else cv.stroke_round_rect(lx + 11.5, ly + 6, 7, 8, 3.5, ic, 1.6)
    # list
    list_top = y_off + HEADER_H + 4
    list_bot = y_off + PH - FOOT_H - 4
    lc = cv.path_round_rect(0, list_top, PANEL_W, list_bot - list_top, 0.5)
    cv.clip_path(lc)
    cv.del_path(lc)
    yy = list_top - v.get("scroll", 0)
    rows = limit_rows(v.get("rows") or [], FIRST_N, v.get("expanded"))
    hidden = count_rows(v.get("rows") or []) - count_rows(rows)
    v["_row_boxes"] = []
    v["_more_box"] = None
    v["_new_box"] = None
    first_sep = True
    if not rows:
        msg = "No matching replies." if (v.get("query") or "").strip() else "No agent conversations yet."
        _, th = cv.measure(msg, 13, FONT)
        cv.text(PANEL_W / 2 - cv.measure(msg, 13, FONT)[0] / 2, list_top + 40, msg, 13, _c((255, 255, 255), 0.45 * cf), FONT)
    for kind, data in rows:
        if kind == "sep":
            if list_top - SEP_H < yy < list_bot:
                cv.text(19, yy + 11, data, 10.5, _c((255, 255, 255), 0.42 * cf), FONT_SEMI, True)
                if first_sep and data == "Today":                  # "+ New chat": starts another chat today
                    nw = cv.measure("New chat", 11.5, FONT_SEMI, True)[0] + 34
                    nx = PANEL_W - 13 - nw
                    hot = v.get("hover_new")
                    cv.fill_round_rect(nx, yy + 7, nw, 22, 11, _c((255, 255, 255), (0.14 if hot else 0.07) * cf))
                    pcx, pcy = nx + 13, yy + 18
                    for (x1, y1, x2, y2) in ((-3.5, 0, 3.5, 0), (0, -3.5, 0, 3.5)):
                        pl_ = cv.new_path()
                        gfx.gp.GdipStartPathFigure(pl_)
                        gfx.gp.GdipAddPathLine(pl_, pcx + x1, pcy + y1, pcx + x2, pcy + y2)
                        cv.stroke_path(pl_, _c((255, 255, 255), 0.85 * cf), 1.5, True)
                        cv.del_path(pl_)
                    cv.text(nx + 22, yy + 11, "New chat", 11.5, _c((255, 255, 255), (0.95 if hot else 0.8) * cf), FONT_SEMI, True)
                    v["_new_box"] = (yy + 7, yy + 29, nx, nx + nw)
                first_sep = False
            yy += SEP_H
            continue
        if list_top - ROW_H < yy < list_bot:
            sel = v.get("sel") == data["id"]
            if sel:
                cv.fill_round_rect(7, yy, PANEL_W - 20, ROW_H, 12, _c((255, 255, 255), 0.10 * cf))
                if v.get("switching"):
                    cv.stroke_round_rect(7.5, yy + .5, PANEL_W - 21, ROW_H - 1, 11.5, _c((185, 194, 220), 0.2 * cf), 1.0)
            kind = icon_kind(data["title"])
            if kind == "chat":
                vo_bar.draw_orb(cv, 7 + 10 + 9, yy + ROW_H / 2.0, 18, t, False, 1.0)
            else:                                                          # the chat's topic: a tinted circle with a small line icon
                bgc, fgc = KIND_COLORS[kind]
                icx, icy = 7 + 10 + 9, yy + ROW_H / 2.0
                cv.fill_ellipse(icx - 12, icy - 12, 24, 24, _c(bgc, cf))
                _glyph(cv, kind, icx, icy, _c(fgc, cf))
            tx = 7 + 10 + 18 + 10
            maxw = PANEL_W - 20 + 7 - tx - 14
            face, heavy = (FONT_SEMI, True) if sel else (FONT, False)
            txt = _trim(cv, data["title"], 13.5, maxw, face, heavy)
            _, th = cv.measure(txt, 13.5, face, heavy)
            cv.text(tx, yy + ROW_H / 2.0 - th / 2, txt, 13.5, _c((255, 255, 255), (0.97 if sel else 0.86) * cf), face, heavy)
            if data["state"] == "error":                                   # no blue 'done' dots; only a red dot when a chat failed
                cv.fill_ellipse(PANEL_W - 13 - 6 - 8, yy + ROW_H / 2.0 - 3.5, 7, 7, _c(DOT["error"], cf))
            v["_row_boxes"].append((yy, yy + ROW_H, data["id"]))
        yy += ROW_H + ROW_GAP
    if hidden > 0 or (v.get("expanded") and count_rows(rows) > FIRST_N):
        lab = "Show more" if hidden > 0 else "Show less"
        mw = cv.measure(lab, 13, FONT_SEMI, True)[0]
        mx = PANEL_W / 2.0 - mw / 2.0 - 8
        hot = v.get("hover_more")
        cv.fill_round_rect(mx, yy + 4, mw + 16, 26, 13, _c((255, 255, 255), (0.10 if hot else 0.05) * cf))
        cv.text(mx + 8, yy + 8, lab, 13, _c((255, 255, 255), 0.78 * cf), FONT_SEMI, True)
        v["_more_box"] = (yy + 4, yy + 30, mx, mx + mw + 16)
        yy += MORE_H + 6
    v["_content_h"] = yy + v.get("scroll", 0) - list_top
    cv.clip_reset()
    # footer: Settings + Quit (no divider line; two soft pill buttons)
    fy = y_off + PH - FOOT_H
    bx, by, bh = 14, fy + 8, 38
    sw_ = PANEL_W - 14 - 20 - bh - 8
    hs, hq = v.get("hover_btn") == "settings", v.get("hover_btn") == "quit"
    cv.fill_round_rect(bx, by, sw_, bh, bh / 2.0, _c((255, 255, 255), (0.14 if hs else 0.08) * cf))           # flat fill, no gradient
    gx, gy = bx + 23, by + bh / 2.0
    gc = _c((255, 255, 255), (0.95 if hs else 0.82) * cf)
    for yy_, kx in ((-4.2, 3.2), (4.2, -3.2)):                               # settings icon: two sliders, each a line with a round knob
        ln_ = cv.new_path()
        gfx.gp.GdipStartPathFigure(ln_)
        gfx.gp.GdipAddPathLine(ln_, gx - 8.0, gy + yy_, gx + 8.0, gy + yy_)
        cv.stroke_path(ln_, gc, 1.8, True)
        cv.del_path(ln_)
        cv.fill_ellipse(gx + kx - 3.2, gy + yy_ - 3.2, 6.4, 6.4, _c((0, 0, 2), cf))
        cv.stroke_ellipse(gx + kx - 3.0, gy + yy_ - 3.0, 6.0, 6.0, gc, 1.8)
    if v.get("quit_armed"):
        _, th = cv.measure("Click again to quit", 13, FONT_SEMI, True)
        cv.text(bx + 22, by + bh / 2.0 - th / 2, "Click again to quit", 13, _c((255, 150, 154), 1.0 * cf), FONT_SEMI, True)
    else:
        _, th = cv.measure("Settings", 14, FONT_SEMI, True)
        cv.text(bx + 43, by + bh / 2.0 - th / 2, "Settings", 14, _c((255, 255, 255), (1.0 if hs else 0.9) * cf), FONT_SEMI, True)
    qx = PANEL_W - 20 - bh
    cv.fill_ellipse(qx, by, bh, bh, _c((236, 96, 102), (0.34 if hq else 0.17) * cf))
    qc = _c((255, 150, 154), (1.0 if hq else 0.92) * cf)
    qcx, qcy = qx + bh / 2.0, by + bh / 2.0
    pa = cv.new_path()                                                       # power symbol: a ring open at the top and a short bar through the gap
    gfx.gp.GdipAddPathArc(pa, qcx - 6.2, qcy - 5.2, 12.4, 12.4, 310, 280)
    cv.stroke_path(pa, qc, 1.9, True)
    cv.del_path(pa)
    pl = cv.new_path()
    gfx.gp.GdipStartPathFigure(pl)
    gfx.gp.GdipAddPathLine(pl, qcx, qcy - 8.2, qcx, qcy - 1.4)
    cv.stroke_path(pl, qc, 1.9, True)
    cv.del_path(pl)
    cv.clip_reset()
    # keyboard switcher hint
    if v.get("switching"):
        hy = y_off + PH - FOOT_H - 62
        cv.fill_round_rect(10, hy, PANEL_W - 20, 54, 12, _c((30, 33, 44), 0.97 * cf))
        cv.text(22, hy + 8, "Hold Alt to switch chats", 11.5, _c((255, 255, 255), 0.9 * cf), FONT_SEMI, True)
        cv.text(22, hy + 26, "`  next      Shift+`  previous", 11, _c((255, 255, 255), 0.6 * cf), FONT)
    cv.clear_base_clip()
    cv.clip_reset()


def _bezier(x1, y1, x2, y2, x):
    return vo_bar._bezier(x1, y1, x2, y2, x)


class HistoryWindow:
    CLASS = "VoiceNotchHistory"
    TIMER_ID = 2

    def __init__(self, ctl):
        self.ctl = ctl
        self.hwnd = None
        self.scale = w.system_scale()
        self._wndproc = w.WNDPROC(self._proc)
        self.e = 0.0
        self._e_from = 0.0
        self._e_to = 0.0
        self._t0 = 0.0
        self.pinned = False
        self.switching = False
        self.sel = None
        self.scroll = 0.0
        self.query = ""
        self.expanded = False
        self.panel_h = 300.0
        self.hover_btn = None
        self.hover_more = False
        self.hover_new = False
        self.search_focus = False
        self.seen = set()
        self.hover = False
        self.peek = 0.0
        self.peek_to = 0.0
        self._peek_t = time.monotonic()
        self._leave_at = None
        self._rows = []
        self._rows_at = 0.0
        self._v = {}
        self._tick_prev = {"bt": False, "alt": False}
        self._last_top = 0.0
        self._last_sig = None
        self._dc = self._bmp = self._old = self._cv = None
        self._bits = ctypes.c_void_p()
        self._prev_fg = None

    # -- window ---------------------------------------------------------------
    def create(self):
        hinst = w.kernel32.GetModuleHandleW(None)
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(w.WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.hCursor = w.user32.LoadCursorW(None, ctypes.cast(32512, wt.LPCWSTR))
        wc.lpszClassName = self.CLASS
        w.user32.RegisterClassExW(ctypes.byref(wc))
        ex = w.WS_EX_LAYERED | w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE
        self.hwnd = w.user32.CreateWindowExW(ex, self.CLASS, "EDITH history", w.WS_POPUP, 0, 0, 10, 10, None, None, hinst, None)
        self._make_surface()
        self.render(force=True)
        w.user32.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE)
        self.render(force=True)
        w.user32.SetTimer(self.hwnd, self.TIMER_ID, 16, None)

    def _make_surface(self):
        if self._cv:
            self._cv.close()
            w.gdi32.SelectObject(self._dc, self._old)
            w.gdi32.DeleteObject(self._bmp)
            w.gdi32.DeleteDC(self._dc)
        self.pw = int(round(WIN_W * self.scale))
        self.ph = int(round(WIN_H * self.scale))
        screen = w.user32.GetDC(None)
        self._dc = w.gdi32.CreateCompatibleDC(screen)
        bi = w.BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(w.BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = self.pw
        bi.bmiHeader.biHeight = -self.ph
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = w.BI_RGB
        self._bmp = w.gdi32.CreateDIBSection(screen, ctypes.byref(bi), w.DIB_RGB_COLORS, ctypes.byref(self._bits), None, 0)
        w.user32.ReleaseDC(None, screen)
        self._old = w.gdi32.SelectObject(self._dc, self._bmp)
        self._cv = gfx.Canvas(self.pw, self.ph, self.scale, scan0=self._bits.value)
        sh = w.user32.GetSystemMetrics(w.SM_CYSCREEN)
        self.x = 0
        self.y = int((sh - self.ph) / 2)
        self._last_sig = None

    def destroy(self):
        if self.hwnd:
            w.user32.KillTimer(self.hwnd, self.TIMER_ID)
            w.user32.DestroyWindow(self.hwnd)
            self.hwnd = None

    # -- data -----------------------------------------------------------------
    def _refresh_rows(self, force=False):
        now = time.monotonic()
        if not force and now - self._rows_at < 1.0:
            return
        self._rows_at = now
        try:
            items = self.ctl.store.history()
        except Exception:
            items = []
        self._items = items
        self._rows = build_rows(items, self.seen, self.query)

    def _dots(self):
        dots = []
        if getattr(self.ctl, "mode", "") in ("thinking", "transcribing"):
            dots.append("working")
        for kind, d in self._rows:
            if kind == "row":
                dots.append(d["state"])
            if len(dots) >= 5:
                break
        return dots

    def row_ids(self):
        return [d["id"] for k, d in limit_rows(self._rows, FIRST_N, self.expanded) if k == "row"]

    # -- open / close ---------------------------------------------------------
    def set_open(self, want):
        want = 1.0 if want else 0.0
        if want == self._e_to:
            return
        self._e_from, self._e_to, self._t0 = self.e, want, time.monotonic()
        if want:
            self._refresh_rows(True)
        else:
            self.query = ""
            self.expanded = False
            self.scroll = 0.0
            self.search_focus = False
            self.switching = False
            self._release_focus()

    def is_open(self):
        return self._e_to > 0.5

    def open_entry(self, entry_id):
        for it in getattr(self, "_items", []):
            if it["id"] == entry_id:
                sp = split_entry(it)
                if sp:
                    self.seen.add(entry_id)
                    self.ctl.show_history_entry(sp[0], sp[1], it.get("app", ""))
                break
        self.set_open(False)

    # -- focus for the search box ---------------------------------------------
    def _take_focus(self):
        self.search_focus = True
        self._prev_fg = w.grab_focus(self.hwnd)

    def _release_focus(self):
        if self.search_focus or self._prev_fg:
            self.search_focus = False
            try:
                w.give_focus_back(self.hwnd, self._prev_fg)
            except Exception:
                pass
            self._prev_fg = None

    # -- per-frame ------------------------------------------------------------
    def _cursor(self):
        pt = w.POINT()
        w.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x / self.scale - self.x / self.scale, (pt.y - self.y) / self.scale

    def tick(self):
        now = time.monotonic()
        cx, cy = self._cursor()
        mid = WIN_H / 2.0
        open_ = self.is_open()
        # hover the sliver or the open panel
        if open_:
            inside = 0 <= cx <= PANEL_W + 10 and abs(cy - mid) <= self.panel_h / 2.0 + 10
            self.hover = False
            if inside or self.pinned or self.switching or self.search_focus:
                self._leave_at = None
            elif self._leave_at is None:
                self._leave_at = now
            elif now - self._leave_at > 0.25:
                self.set_open(False)
        else:
            nw = (PEEK_W + 6) if self.peek > 0.3 else (SLIVER_HOVER_W + 6)
            nh = ((PEEK_H if self.peek > 0.3 else SLIVER_H) / 2.0) + 8
            self.hover = 0 <= cx <= nw and abs(cy - mid) <= nh
            want = 1.0 if (self.hover and getattr(self.ctl, "mode", "idle") != "listening") else 0.0
            self.peek_to = want
        if open_:
            self.peek_to = 0.0
        dtp = min(0.1, now - self._peek_t)
        self._peek_t = now
        if self.peek < self.peek_to:
            self.peek = min(self.peek_to, self.peek + dtp / 0.2)
        elif self.peek > self.peek_to:
            self.peek = max(self.peek_to, self.peek - dtp / 0.16)
        # footer / show-more hover, and the panel height following its content
        self.hover_btn = self.hover_more = None
        if open_ and self._v:
            top = mid - self.panel_h / 2.0
            fy = top + self.panel_h - FOOT_H
            if fy + 8 <= cy <= fy + 46:
                self.hover_btn = "quit" if cx >= PANEL_W - 62 else ("settings" if 14 <= cx < PANEL_W - 68 else None)
            mb = self._v.get("_more_box")
            self.hover_more = bool(mb and mb[0] <= cy <= mb[1] and mb[2] <= cx <= mb[3])
            nb = self._v.get("_new_box")
            self.hover_new = bool(nb and nb[0] <= cy <= nb[1] and nb[2] <= cx <= nb[3])
        rows = limit_rows(self._rows, FIRST_N, self.expanded)
        content = sum(SEP_H if k == "sep" else ROW_H + ROW_GAP for k, _ in rows) or 70
        if count_rows(self._rows) > FIRST_N:
            content += MORE_H + 6
        want = PANEL_H if self.expanded else max(250.0, min(PANEL_H, HEADER_H + 4 + content + FOOT_H + 10))
        if abs(self.panel_h - want) > 0.5:
            self.panel_h += (want - self.panel_h) * 0.35
        else:
            self.panel_h = want
        # keyboard switcher: hold Alt, press ` (Shift+` for previous)
        alt = w.key_down(w.VK_MENU)
        bt = w.key_down(VK_BACKTICK)
        if alt and bt and not self._tick_prev["bt"]:
            self._switch(-1 if w.key_down(w.VK_SHIFT) else 1)
        if self.switching and not alt:
            sel = self.sel
            self.switching = False
            if sel:
                self.open_entry(sel)
            else:
                self.set_open(False)
        if self.switching and w.key_down(VK_ESCAPE):
            self.switching = False
            self.set_open(False)
        self._tick_prev = {"bt": bt, "alt": alt}
        # animation
        if self.e != self._e_to:
            p = min(1.0, (now - self._t0) / (OPEN_MS / 1000.0))
            self.e = self._e_from + (self._e_to - self._e_from) * _bezier(*BEZ, p)
            if p >= 1.0:
                self.e = self._e_to
        if self.is_open() or self.e > 0:
            self._refresh_rows()
        elif now - self._rows_at > 2.0:
            self._refresh_rows(True)
        self.render()

    def _switch(self, step):
        self._refresh_rows(True)
        ids = self.row_ids()
        if not ids:
            return
        if not self.switching:
            self.switching = True
            self.set_open(True)
            self.sel = ids[0] if step > 0 else ids[-1]
        else:
            i = ids.index(self.sel) if self.sel in ids else -1
            self.sel = ids[(i + step) % len(ids)]
        self._scroll_to(self.sel)

    def _scroll_to(self, entry_id):
        y = 0
        for kind, d in self._rows:
            if kind == "sep":
                y += SEP_H
            else:
                if d["id"] == entry_id:
                    view_h = self.panel_h - HEADER_H - FOOT_H - 14
                    if y < self.scroll:
                        self.scroll = y
                    elif y + ROW_H > self.scroll + view_h:
                        self.scroll = y + ROW_H - view_h
                    return
                y += ROW_H + ROW_GAP

    def render(self, force=False):
        if not self.hwnd:
            return
        t = time.monotonic()
        v = {"e": self.e, "hover": self.hover, "peek": self.peek, "rows": self._rows, "sel": self.sel, "scroll": self.scroll, "query": self.query,
             "quit_armed": time.monotonic() - getattr(self, "_quit_armed", -9.0) < 3.0, "panel_h": self.panel_h, "expanded": self.expanded, "hover_btn": self.hover_btn, "hover_more": self.hover_more, "hover_new": self.hover_new,
             "search_focus": self.search_focus, "pinned": self.pinned, "switching": self.switching, "dots": self._dots()}
        animating = self.e != self._e_to or self.peek != self.peek_to or abs(self.panel_h - (PANEL_H if self.expanded else self.panel_h)) > 0.5 and self.e > 0.02
        working = "working" in v["dots"]
        sig = (time.monotonic() - getattr(self, "_quit_armed", -9.0) < 3.0, round(self.peek, 3), round(self.e, 4), round(self.panel_h), self.expanded, self.hover_btn, self.hover_more, self.hover_new, self.hover, self.sel, round(self.scroll), self.query, self.search_focus, self.pinned,
               self.switching, tuple(v["dots"]), len(self._rows),
               int(t * 6) if (working and self.e < 0.35) else 0, int(t / 0.53) if (self.search_focus and self.e > 0.5) else 0)
        if not force and not animating and sig == self._last_sig:
            return
        self._last_sig = sig
        paint(self._cv, v, t)
        self._v = v
        pos = w.POINT(self.x, self.y)
        size = w.SIZE(self.pw, self.ph)
        src = w.POINT(0, 0)
        bf = w.BLENDFUNCTION(w.AC_SRC_OVER, 0, 255, w.AC_SRC_ALPHA)
        w.user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self._dc, ctypes.byref(src), 0,
                                     ctypes.byref(bf), w.ULW_ALPHA)
        if t - self._last_top > 2.0:
            self._last_top = t
            w.user32.SetWindowPos(self.hwnd, w.HWND_TOPMOST, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE)

    # -- messages -------------------------------------------------------------
    def _proc(self, hwnd, msg, wp, lp):
        try:
            if msg == w.WM_TIMER and wp == self.TIMER_ID:
                self.tick()
                return 0
            if msg == w.WM_MOUSEACTIVATE:
                return w.MA_NOACTIVATE
            if msg == WM_LBUTTONDOWN:
                self._click((lp & 0xFFFF) / self.scale, ((lp >> 16) & 0xFFFF) / self.scale)
                return 0
            if msg == WM_MOUSEWHEEL:
                delta = ctypes.c_short((wp >> 16) & 0xFFFF).value
                if self.is_open():
                    view_h = self.panel_h - HEADER_H - FOOT_H - 14
                    mx = max(0, self._v.get("_content_h", 0) - view_h)
                    self.scroll = max(0.0, min(float(mx), self.scroll - delta / 120.0 * 46))
                return 0
            if msg == WM_CHAR and self.search_focus:
                ch = chr(wp)
                if ch == "\b":
                    self.query = self.query[:-1]
                elif ch == "\x1b":
                    self.query = ""
                    self._release_focus()
                elif ch.isprintable() and len(self.query) < 60:
                    self.query += ch
                self.scroll = 0.0
                self._refresh_rows(True)
                return 0
            if msg == WM_ACTIVATE and (wp & 0xFFFF) == 0 and self.search_focus:
                self.search_focus = False
                return 0
            if msg in (w.WM_DPICHANGED, w.WM_DISPLAYCHANGE):
                self.scale = w.system_scale()
                self._make_surface()
                return 0
        except Exception as exc:
            self.ctl.log("history proc error: %r" % (exc,))
        return w.user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _click(self, x, y):
        if not self.is_open():
            self.set_open(True)
            return
        top = WIN_H / 2.0 - self.panel_h / 2.0
        fy = top + self.panel_h - FOOT_H
        if fy + 8 <= y <= fy + 46:
            if x >= PANEL_W - 62:
                if time.monotonic() - getattr(self, "_quit_armed", -9.0) < 3.0:
                    self.ctl.quit_all()                          # second click within three seconds: really quit
                else:
                    self._quit_armed = time.monotonic()          # first click only asks "Click again to quit"
                    self._last_sig = None
            elif 14 <= x < PANEL_W - 68:
                self.set_open(False)
                self.ctl.open_dashboard("settings")
            return
        nb = self._v.get("_new_box")
        if nb and nb[0] <= y <= nb[1] and nb[2] <= x <= nb[3]:
            self.ctl.new_chat()                                  # a fresh chat for today
            self.sel = None
            self._last_sig = None
            return
        mb = self._v.get("_more_box")
        if mb and mb[0] <= y <= mb[1] and mb[2] <= x <= mb[3]:
            self.expanded = not self.expanded
            self.scroll = 0.0
            return
        # lock button
        lx, ly = PANEL_W - 20 - 30, top + HEAD_PAD + 3
        if lx <= x <= lx + 30 and ly <= y <= ly + 30:
            self.pinned = not self.pinned
            return
        # search pill
        px, py = 14, top + HEAD_PAD
        if px <= x <= px + (PANEL_W - 14 - 20 - 30 - 8) and py <= y <= py + 36:
            if not self.search_focus:
                self._take_focus()
            return
        for (y0, y1, eid) in self._v.get("_row_boxes", []):
            if y0 <= y <= y1 and 7 <= x <= PANEL_W - 13:
                self.open_entry(eid)
                return

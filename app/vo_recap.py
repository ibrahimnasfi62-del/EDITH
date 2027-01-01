"""The card you get when a recording ends: the subject, a short summary, the key points, what was decided and what there is to do."""
import time

from vo_cards import SEG, SEMI, W, _answer_buttons, _draw_answer_line, _wrap

VIEW_H = 330                                                 # taller than this and it scrolls with the mouse wheel
BUTTONS_H = 46
WIDE = 384


def _rtl(s):
    return any("\u0590" <= ch <= "\u08ff" for ch in s)


def _layout(cv, c):
    """[(what, text, y)] and the whole height; worked out once for each card."""
    if c.get("_lay"):
        return c["_lay"]
    out, y = [], 0
    for ln in _wrap(cv, c["title"], 20, WIDE, SEMI, 2):
        out.append(("title", ln, y))
        y += 27
    out.append(("meta", c.get("meta", ""), y + 1))
    y += 30
    for ln in _wrap(cv, c.get("summary", ""), 15, WIDE, SEG, 40) if c.get("summary") else []:
        out.append(("summary", ln, y))
        y += 22
    top = y
    for head, key in (("Key points", "points"), ("Decided", "decided"), ("To do", "todo")):
        if not c.get(key):
            continue
        y += 16
        out.append(("head", head, y))
        y += 23
        for p in c[key]:
            for i, ln in enumerate(_wrap(cv, p, 15, WIDE - 22, SEG, 12)):
                out.append((key if i == 0 else "more", ln, y))
                y += 21
            y += 4
    c["_lay"] = (out, y + 4, top)
    return c["_lay"]


def _shown(cv, c):
    """While the summary is being said: how much of the card is there, and its height."""
    out, whole, top = _layout(cv, c)
    n = c.get("reveal")
    if n is None:
        return out, min(VIEW_H, whole)
    rows, acc, h = [], 0, 0.0
    for what, ln, y in out:
        if what in ("title", "meta"):
            rows.append((what, ln, y))
            h = y + 29.0
        elif what == "summary" and acc < n:
            part = min(len(ln), n - acc)
            rows.append((what, ln[:part], y))
            h = y + 22.0 * part / max(1, len(ln)) + 4
            acc += len(ln) + 1
    return rows, h


def height(cv, c):
    return _shown(cv, c)[1] + (BUTTONS_H if c.get("buttons") and c.get("reveal") is None else 0) + 8


def full_height(cv, c):
    return min(VIEW_H, _layout(cv, c)[1]) + BUTTONS_H + 8


def paint(cv, c, x, y, w, hits):
    rows, h = _shown(cv, c)
    typing = c.get("reveal") is not None
    whole = _layout(cv, c)[1]
    more = 0 if typing else max(0, whole - VIEW_H)
    c["_smax"] = more
    off = max(0.0, min(float(more), float(c.get("scroll") or 0)))
    if more:
        c["scroll"] = off
        p = cv.path_round_rect(x + 4, y, 412, VIEW_H, 2)
        cv.clip_path(p)
    last = max([i for i, r in enumerate(rows) if r[0] == "summary"], default=-1)
    for i, (what, ln, ry) in enumerate(rows):
        yy = y + ry - off
        if more and not -30 < yy - y < VIEW_H + 4:
            continue
        rtl = _rtl(ln)
        if rtl and what != "summary":                       # the marks keep full stops and brackets on the correct side (summary lines get theirs below)
            ln = "\u200f" + ln + "\u200f"
        if what == "title":
            cv.text(x + (16 + WIDE - cv.measure(ln, 20, SEMI)[0] if rtl else 16), yy, ln, 20, W(1.0), SEMI)
        elif what == "meta":
            cv.text(x + 16, yy, ln, 13, W(0.55), SEG)
        elif what == "head":
            cv.text(x + 16, yy, ln, 13, W(0.55), SEMI)
        elif what == "summary":
            _draw_answer_line(cv, x + 16, yy, ln, typing and i == last)
        else:
            cv.text(x + (16 + WIDE - 22 - cv.measure(ln, 15, SEG)[0] if rtl else 38), yy, ln, 15, W(0.92), SEG)
            mx = x + (16 + WIDE - 8 if rtl else 23)
            if what != "more":
                cv.fill_ellipse(mx - 2, yy + 9, 4, 4, W(0.6))
    if more:
        cv.clip_reset()
        cv.del_path(p)
        thumb = max(24.0, VIEW_H * VIEW_H / float(whole))
        cv.fill_round_rect(x + 412, y + (VIEW_H - thumb) * off / more, 3, thumb, 1.5, W(0.35))
    if not typing and c.get("buttons"):
        now = dict(c, buttons=[("Copied", a) if a == "copy" and time.monotonic() - c.get("copied", -9.0) < 1.6 else (label, a) for label, a in c["buttons"]])
        _answer_buttons(cv, now, x, y + h, hits)
    return height(cv, c)

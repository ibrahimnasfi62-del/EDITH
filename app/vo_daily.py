"""Two things that make EDITH worth using every day:
routines (one sentence opens everything you need for a job) and a list of what didn't work, so it can be fixed."""
import json
import os
import re
import subprocess
import time
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTINES = os.path.join(HERE, "data", "routines.json")
PROBLEMS = os.path.join(HERE, "data", "problems.json")
LAST = [None]                                   # (question, answer) of the last thing you asked, for "that didn't work"


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def _say(title, text, **extra):
    c = {"kind": "answer", "title": title, "text": text, "reply": text, "live": True}
    c.update(extra)
    return c


# ------------------------------------------------------------------ routines ---
# files that run commands are never opened from a routine
_BLOCKED = {".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msp", ".reg", ".scr", ".com", ".pif", ".cpl", ".jar"}
_FILLER = {"my", "the", "a", "routine", "setup", "session", "work", "stuff", "mode"}


def routines():
    return [r for r in _load(ROUTINES) if isinstance(r, dict) and r.get("name") and r.get("items")]


def _key(name):
    words = re.findall(r"\w+", (name or "").lower())
    return tuple(w for w in words if w not in _FILLER) or tuple(words)


def resolve(item):
    """What one line of a routine stands for: (kind, target), or None when nothing on this PC matches it."""
    import vo_agent
    raw = (item or "").strip().strip('"').strip()
    low = raw.lower()
    if not raw:
        return None
    if re.fullmatch(r"(?:my )?(?:to[- ]?do(?: list)?|tasks)", low):
        return ("todo", "")
    if re.match(r"https?://\S+$", low):
        return ("web", raw)
    if re.match(r"[a-z]:[\\/]|~[\\/]", low):
        path = os.path.normpath(os.path.expanduser(raw))
        if not os.path.exists(path):
            return None
        if os.path.isfile(path) and os.path.splitext(path.rstrip(". "))[1].lower() in _BLOCKED:
            return None
        return ("path", path)
    if low in vo_agent.SITES:
        return ("web", vo_agent.SITES[low])
    if low in vo_agent.APPS:
        return ("app", vo_agent.APPS[low])
    lnk = vo_agent._start_menu_app(low)
    if lnk:
        return ("path", lnk)
    if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/\S*)?", low):
        return ("web", "https://" + raw)
    return None


def _launch(kind, target):
    if kind == "web":
        webbrowser.open(target)
    elif kind == "path":
        os.startfile(target)
    elif kind == "app":                          # only the fixed names in vo_agent.APPS reach this
        subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=0x08000000)


def save_routine(name, items):
    """Add or replace a routine. Returns the lines that matched nothing (they are kept, so you can correct them)."""
    name = " ".join(str(name or "").split())[:60]
    items = [str(i).strip().strip('"')[:400] for i in items if str(i).strip()][:12]
    if not name or not items:
        return None
    rest = [r for r in routines() if _key(r["name"]) != _key(name)]
    _save(ROUTINES, rest + [{"name": name, "items": items}])
    return [i for i in items if resolve(i) is None]


def remove_routine(name):
    _save(ROUTINES, [r for r in routines() if r["name"] != name])


def run_routine(r):
    opened, missing, todo = [], [], False
    for item in r["items"]:
        got = resolve(item)
        if not got:
            missing.append(item)
        elif got[0] == "todo":
            todo = True
        else:
            try:
                _launch(*got)
                opened.append(os.path.basename(item.rstrip("\\/")) if got[0] == "path" else item)
                time.sleep(0.25)
            except OSError:
                missing.append(item)
    said = ("Opened " + ", ".join(opened) + ".") if opened else ""
    if missing:
        said += " I couldn't open " + ", ".join(missing) + "."
    if todo:
        import vo_bench
        return vo_bench._todo_card((said + " Here is your to-do list.").strip())
    return _say(r["name"][:1].upper() + r["name"][1:], said.strip() or "Nothing in that routine could be opened.")


def routine(q):
    l = (q or "").strip().lower().rstrip("?.! ")
    if re.fullmatch(r"(?:what are|show|list)(?: me)? my routines", l):
        rs = routines()
        return _say("Routines", " | ".join("%s: %s" % (r["name"], ", ".join(r["items"])) for r in rs) if rs else
                    "You have no routines yet. Add one in the control app, under Memory and lists.")
    m = re.match(r"(?:please )?(?:start|open|begin|launch|run)\s+(.+)$", l)
    if not m:
        return None
    want = _key(m.group(1))
    hit = next((r for r in routines() if _key(r["name"]) == want), None)
    return run_routine(hit) if hit else None


# ------------------------------------------------------------------ what didn't work ---
def problems():
    return [p for p in _load(PROBLEMS) if isinstance(p, dict) and p.get("id")]


def report(question, answer, note=""):
    items = problems()
    items.append({"id": "p%d" % int(time.time() * 1000), "time": time.strftime("%Y-%m-%d %H:%M"),
                  "question": str(question or "")[:300], "answer": str(answer or "")[:500], "note": str(note or "")[:300]})
    _save(PROBLEMS, items[-200:])


def remove_problem(pid):
    _save(PROBLEMS, [p for p in problems() if p["id"] != pid])


_COMPLAINT = (r"(?:that|this|it)(?: (?:did ?n[o']?t|did not) work|(?:'s| is| was) (?:wrong|not right|not correct|not helpful|useless)|"
              r" (?:is|was)n'?t (?:right|correct|helpful))")


def feedback(q):
    t = (q or "").strip().rstrip("?.! ")
    l = t.lower()
    m = re.match(r"(?:no,? )?" + _COMPLAINT + r"(?:[,.;:]? (?:because|since) (.+))?$", l) or re.match(r"(?:note|log|save) (?:a |this )?problem[:,]? ?(.*)$", l)
    if not m:
        if re.fullmatch(r"(?:what|show me what|list what) did(?:n't| not) work", l):
            items = problems()
            return _say("Didn't work", "%d noted. Latest: %s" % (len(items), " | ".join(p["note"] or p["question"] for p in items[-3:][::-1])) if items else "Nothing noted yet.")
        return None
    note = t[m.start(1):m.end(1)] if m.group(1) else ""
    q_, a = LAST[0] or ("", "")
    if not (q_ or note):
        return _say("Didn't work", "Tell me what went wrong, for example: note a problem, the timer did not ring.")
    report(q_, a, note)
    return _say("Noted", "Noted. You can see the list in the control app, under History.", noted=True)


def local(q):
    return feedback(q) or routine(q)

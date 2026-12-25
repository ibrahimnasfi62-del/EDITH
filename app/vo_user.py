"""Your own data: dictionary, replacements, polishing, name and memories, reminders and notes.

Everything is stored in data\\user.json on this PC. Also the voice commands that use them ("remind me ...", "remember that ...",
"show my notes", "when am I free tomorrow", "what's Alex's email").
"""
import json
import os
import re
import vo_style
import threading
import time
import uuid
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "data", "user.json")
NOTES = os.path.join(os.path.expanduser("~"), "Documents", "EDITH Notes", "Notes.txt")
LOCK = threading.RLock()
DEFAULT = {"dictionary": [], "replacements": [], "polish": "light", "styles": {}, "name": "", "memories": [], "reminders": []}
FILLERS = re.compile(r"\b(?:um+|uh+|uhm+|erm+|er|ah+|hmm+|mm+|you know,?|i mean,?)\b[,.]?\s*", re.I)


_CACHE = {}


def load():
    with LOCK:
        try:
            st = os.stat(PATH)
            key = (PATH, st.st_mtime_ns, st.st_size)
            if _CACHE.get("key") != key:                       # only parse the file again when it has changed
                with open(PATH, "r", encoding="utf-8") as f:
                    _CACHE["key"], _CACHE["data"] = key, json.load(f)
            d = _CACHE["data"]
        except Exception:
            d = {}
    out = json.loads(json.dumps(DEFAULT))
    out.update({k: json.loads(json.dumps(d[k])) for k in DEFAULT if k in d})
    return out


def save(d):
    with LOCK:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        tmp = PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, PATH)


def update_profile(body):
    """Dashboard save. Only known keys, sizes limited."""
    with LOCK:
        d = load()
        if "polish" in body and body["polish"] in ("none", "light", "polished"):
            d["polish"] = body["polish"]
        if isinstance(body.get("styles"), dict):
            d["styles"] = {k: v for k, v in body["styles"].items() if k in vo_style.PLACES and v in vo_style.STYLES}
        if "name" in body:
            d["name"] = str(body["name"])[:60].strip()
        if "dictionary" in body:
            d["dictionary"] = [{"word": str(x.get("word", "")).strip()[:60], "hint": str(x.get("hint", "")).strip()[:80]}
                               for x in body["dictionary"][:300] if str(x.get("word", "")).strip()]
        if "replacements" in body:
            d["replacements"] = [{"from": str(x.get("from", "")).strip()[:60], "to": str(x.get("to", "")).strip()[:400]}
                                 for x in body["replacements"][:300] if str(x.get("from", "")).strip()]
        if "memories" in body:
            d["memories"] = [str(m).strip()[:200] for m in body["memories"][:100] if str(m).strip()]
        save(d)
        return d


# ---------------------------------------------------------------- dictation text ---
def process_dictation(text):
    d = load()
    t = text.strip()
    if d["polish"] != "none":
        t = FILLERS.sub("", t)
        t = re.sub(r"\b(\w+)(\s+\1\b)+", r"\1", t, flags=re.I)             # "so so" -> "so"
        t = re.sub(r"\s{2,}", " ", t).strip()
        t = re.sub(r"\s+([,.!?])", r"\1", t)
    for r in d["replacements"]:
        t = re.sub(r"(?<![\w])" + re.escape(r["from"]) + r"(?![\w])", lambda m, to=r["to"]: to, t, flags=re.I)
    for e in d["dictionary"]:
        w = e["word"]
        if w:
            t = re.sub(r"(?<![\w])" + re.escape(w) + r"(?![\w])", lambda m, w=w: w, t, flags=re.I)
    if d["polish"] != "none" and t:
        t = t[0].upper() + t[1:]
    return t


def whisper_prompt():
    """Words to bias the speech recogniser towards."""
    d = load()
    words = [e["word"] for e in d["dictionary"]][:60]
    return ("Vocabulary: " + ", ".join(words) + ".") if words else ""


def profile_prompt():
    d = load()
    bits = []
    if d["name"]:
        bits.append("The user's name is %s." % d["name"])
    if d["memories"]:
        bits.append("Things the user told you to remember (mention them only when they are relevant to the question, never otherwise): " + "; ".join(d["memories"][-15:]) + ".")
    return " ".join(bits)


# ---------------------------------------------------------------- reminders ---
_WORDNUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30}


def duration_seconds(text):
    """'15 seconds', '1 hour 30 minutes', 'half an hour', 'an hour and a half' -> seconds, or None."""
    l = text.lower()
    words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60, "ninety": 90}
    mult = {"s": 1, "m": 60, "h": 3600}
    total, found = 0.0, False
    if re.search(r"\bhalf (?:an|a) hour\b", l):
        total, found = total + 1800, True
        l = re.sub(r"\bhalf (?:an|a) hour\b", " ", l)
    if re.search(r"\b(?:an|one) hour and a half\b", l):
        return 5400.0
    for m in re.finditer(r"(\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty-five|forty|sixty|ninety)\s*-?\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b", l):
        n = float(m.group(1)) if m.group(1)[0].isdigit() else float(words[m.group(1)])
        total += n * mult[m.group(2)[0]]
        found = True
    return total if found and total > 0 else None


def parse_when(text, now=None):
    """-> (due datetime, text with the time phrase removed) or (None, text)."""
    now = now or datetime.now()
    l = text
    m = re.search(r"\b(?:in|after)\s+(\d+(?:\.\d+)?|an?|one|two|three|four|five|ten|fifteen|twenty|thirty)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)\b", l, re.I)
    if m:
        n = float(_WORDNUM.get(m.group(1).lower(), m.group(1)) if not m.group(1).replace(".", "").isdigit() else m.group(1))
        u = m.group(2).lower()
        delta = timedelta(seconds=n) if u.startswith("sec") else timedelta(minutes=n) if u.startswith("min") else \
            timedelta(hours=n) if u.startswith(("hour", "hr")) else timedelta(days=n)
        return now + delta, (l[:m.start()] + l[m.end():]).strip(" ,.")
    day = None
    dm = re.search(r"\b(today|tonight|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", l, re.I)
    if dm:
        w = dm.group(1).lower()
        if w in ("today", "tonight"):
            day = now.date()
        elif w == "tomorrow":
            day = (now + timedelta(days=1)).date()
        else:
            idx = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"].index(w)
            day = (now + timedelta(days=(idx - now.weekday()) % 7 or 7)).date()
    tm = re.search(r"\bat\s+(\d{1,2})(?::(\d\d))?\s*(am|pm|a\.m\.|p\.m\.)?", l, re.I) or re.search(r"\b(\d{1,2})(?::(\d\d))?\s*(am|pm)\b", l, re.I)
    noon = re.search(r"\b(noon|midnight)\b", l, re.I)
    if tm or noon:
        if noon:
            hh, mm = (12, 0) if noon.group(1).lower() == "noon" else (0, 0)
            span = noon.span()
        else:
            hh, mm = int(tm.group(1)), int(tm.group(2) or 0)
            ap = (tm.group(3) or "").lower().replace(".", "")
            if ap == "pm" and hh < 12:
                hh += 12
            if ap == "am" and hh == 12:
                hh = 0
            if not ap and hh <= 7 and not day:
                hh += 12 if now.hour >= hh else 0
            span = tm.span()
        if hh > 23 or mm > 59:
            return None, text
        due = datetime.combine(day or now.date(), datetime.min.time()).replace(hour=hh, minute=mm)
        if due <= now and not day:
            due += timedelta(days=1)
        rest = l[:span[0]] + l[span[1]:]
        if dm:
            rest = re.sub(r"\b" + dm.group(1) + r"\b", "", rest, flags=re.I)
        return due, re.sub(r"\s+", " ", rest).strip(" ,.")
    if day:
        due = datetime.combine(day, datetime.min.time()).replace(hour=9)
        return due, re.sub(r"\s+", " ", re.sub(r"\b" + dm.group(1) + r"\b", "", l, flags=re.I)).strip(" ,.")
    return None, text


def add_reminder(what, due, kind="reminder"):
    with LOCK:
        d = load()
        r = {"id": uuid.uuid4().hex[:8], "text": what[:120], "due": due.timestamp(), "paused": False, "kind": kind}
        d["reminders"].append(r)
        save(d)
        return r


def add_timer(label, secs):
    """A countdown timer. Stored like a reminder (kind 'timer') with its total length so the card can draw progress."""
    with LOCK:
        d = load()
        r = {"id": uuid.uuid4().hex[:8], "text": label[:60], "due": time.time() + secs, "paused": False, "kind": "timer",
             "total": float(secs), "left": float(secs)}
        d["reminders"].append(r)
        save(d)
        return r


_TS = {"t": 0.0, "v": []}


def timers():
    """Running timers (cached for a moment - the bar asks every frame)."""
    now = time.monotonic()
    if now - _TS["t"] > 0.4:
        _TS["t"] = now
        _TS["v"] = sorted([r for r in load()["reminders"] if r.get("kind") == "timer"], key=lambda r: r["due"])
    return _TS["v"]


def timer_state(rid=None):
    ts = timers()
    for r in ts:
        if rid is None or r["id"] == rid:
            return {"kind": "timer", "id": r["id"], "label": r["text"], "total": r.get("total") or max(1.0, r["due"] - time.time()),
                    "end": r["due"], "paused": bool(r.get("paused")), "left": r.get("left", 0), "live": True}
    return None


def timer_op(rid, op):
    with LOCK:
        d = load()
        for r in d["reminders"]:
            if r["id"] != rid:
                continue
            if op == "pause" and not r.get("paused"):
                r["left"] = max(0.0, r["due"] - time.time())
                r["paused"] = True
            elif op == "pause":
                r["due"] = time.time() + r.get("left", 0)
                r["paused"] = False
            elif op == "add":
                if r.get("paused"):
                    r["left"] = r.get("left", 0) + 60
                else:
                    r["due"] += 60
                r["total"] = (r.get("total") or 0) + 60
            elif op == "cancel":
                d["reminders"] = [x for x in d["reminders"] if x["id"] != rid]
            break
        save(d)
    _TS["t"] = 0.0


def pending_reminders():
    return sorted([r for r in load()["reminders"]], key=lambda r: r["due"])


def delete_reminder(rid):
    with LOCK:
        d = load()
        n = len(d["reminders"])
        d["reminders"] = [r for r in d["reminders"] if r["id"] != rid]
        save(d)
        return len(d["reminders"]) < n


def due_reminders(now=None):
    """Reminders whose time has come (and not paused). They are removed from the list. -> [reminder]"""
    now = now or time.time()
    with LOCK:
        d = load()
        due = [r for r in d["reminders"] if r["due"] <= now and not r.get("paused")]
        if due:
            d["reminders"] = [r for r in d["reminders"] if r not in due]
            save(d)
        return due


def when_label(ts):
    t = datetime.fromtimestamp(ts)
    now = datetime.now()
    if t.date() == now.date():
        return "today " + t.strftime("%I:%M %p").lstrip("0")
    if t.date() == now.date() + timedelta(days=1):
        return "tomorrow " + t.strftime("%I:%M %p").lstrip("0")
    return t.strftime("%a %b %d ").replace(" 0", " ") + t.strftime("%I:%M %p").lstrip("0")


# ---------------------------------------------------------------- notes ---
def read_notes():
    try:
        with open(NOTES, "r", encoding="utf-8") as f:
            return [ln.rstrip("\n") for ln in f if ln.strip()]
    except OSError:
        return []


def write_notes(lines):
    os.makedirs(os.path.dirname(NOTES), exist_ok=True)
    with open(NOTES, "w", encoding="utf-8") as f:
        f.write("".join(ln + "\n" for ln in lines))


# ---------------------------------------------------------------- voice commands ---
def handle(q, say):
    """Returns a card (via say(title, text)) for commands about your own data, or None."""
    l = q.lower().strip().rstrip("?.! ")
    # reminders: create (clock time or relative), list, cancel, pause, resume
    if re.match(r"(?:what|which|show|list|read)\b.*\b(?:reminders?|timers?)\b|^(?:do i have|any) (?:any )?(?:reminders?|timers?)", l):
        rs = pending_reminders()
        if not rs:
            return say("Reminders", "You have no reminders.")
        lines = ["%s: %s%s" % (when_label(r["due"]), r["text"], " (paused)" if r.get("paused") else "") for r in rs[:4]]
        return say("Reminders", "%d reminder%s. " % (len(rs), "" if len(rs) == 1 else "s") + " ".join(lines))
    m = re.match(r"(cancel|delete|remove|clear|pause|resume|unpause)\s+(?:all\s+)?(?:my\s+)?(?:the\s+)?(?:(all)\s+)?(?:reminders?|timers?)(?:\s+(?:about|for|to)\s+(.+))?$", l)
    if m:
        verb, term = m.group(1), (m.group(3) or "").strip()
        rs = pending_reminders()
        pick = [r for r in rs if not term or term in r["text"].lower()]
        if not pick:
            return say("Reminders", "I couldn't find a matching reminder.")
        if verb in ("cancel", "delete", "remove", "clear"):
            for r in (pick if (term or "all" in l) else pick[:1]):
                delete_reminder(r["id"])
            n = len(pick) if (term or "all" in l) else 1
            return say("Reminder cancelled", "Cancelled %d reminder%s." % (n, "" if n == 1 else "s"))
        with LOCK:
            d = load()
            for r in d["reminders"]:
                if r["id"] in {p["id"] for p in pick}:
                    r["paused"] = verb == "pause"
            save(d)
        return say("Reminders", "%s %d reminder%s." % ("Paused" if verb == "pause" else "Resumed", len(pick), "" if len(pick) == 1 else "s"))
    if re.match(r"remind me\s+(?:what|of what|who|where|how|which|when|why)\b|remind me about (?:what|the (?:thing|question|conversation))\b|remind me (?:about|of) (?:what )?(?:i|we)\b", q, re.I):
        return None                      # "remind me what I asked you about Japan" is a question for the AI, not a reminder
    m = re.match(r"(?:set\s+(?:a\s+)?)?remind(?:er)?(?:\s+me)?\s*(?:to|that|about)?\s+(.+)|set\s+(?:a\s+)?reminder\s+(?:to\s+|for\s+)?(.+)", q, re.I)
    if m:
        body = m.group(1) or m.group(2)
        due, what = parse_when(body)
        if due:
            what = re.sub(r"^(?:to|that|about)\s+", "", what, flags=re.I).strip() or "Reminder"
            add_reminder(what, due)
            return say("Reminder set", "I'll remind you to %s %s." % (what, when_label(due.timestamp())))
        return say("When?", "Tell me when, for example: remind me to call Sam at 5 pm, or in 20 minutes.")
    # notes
    if re.match(r"(?:show|read|open|list|what(?:'s| are))\s+(?:me\s+)?(?:all\s+)?(?:my\s+)?(?:last\s+|latest\s+|recent\s+)?notes?\b", l):
        notes = read_notes()
        if not notes:
            return say("Notes", "You have no notes yet.")
        if re.search(r"\b(last|latest|recent)\b", l) and not l.endswith("notes"):
            return say("Latest note", notes[-1])
        return say("Notes", "%d notes. Latest: %s" % (len(notes), " | ".join(re.sub(r"^\[[^\]]*\]\s*", "", n) for n in notes[-3:][::-1])))
    m = re.match(r"(?:search|find|look)\s+(?:through\s+|in\s+)?(?:my\s+)?notes?\s+(?:for\s+|about\s+)?(.+)", l)
    if m:
        hits = [n for n in read_notes() if m.group(1) in n.lower()]
        return say("Notes", ("%d match%s. " % (len(hits), "" if len(hits) == 1 else "es") + " | ".join(re.sub(r"^\[[^\]]*\]\s*", "", h) for h in hits[-3:][::-1])) if hits else "No notes mention " + m.group(1) + ".")
    m = re.match(r"(?:delete|remove)\s+(?:my\s+)?(last|latest)\s+note$", l)
    if m:
        notes = read_notes()
        if not notes:
            return say("Notes", "You have no notes.")
        write_notes(notes[:-1])
        return say("Note deleted", "Deleted: " + re.sub(r"^\[[^\]]*\]\s*", "", notes[-1]))
    # memories and name
    m = re.match(r"(?:please\s+)?remember\s+(?:that\s+)?(.+)", q, re.I)
    if m:
        with LOCK:
            d = load()
            d["memories"].append(m.group(1).strip().rstrip(".")[:200])
            save(d)
        return say("Remembered", "Okay, I'll remember: " + m.group(1).strip().rstrip("."))
    m = re.match(r"(?:my name is|call me|i am called)\s+([A-Za-z][\w' -]{0,40})$", q.strip().rstrip("."), re.I)
    if m:
        with LOCK:
            d = load()
            d["name"] = m.group(1).strip().title()
            save(d)
        return say("Nice to meet you", "I'll call you " + d["name"] + ".")
    if re.match(r"what do you (?:remember|know) about me|what(?:'s| is) my name|what have i told you", l):
        d = load()
        if re.search(r"my name", l):
            return say("Your name", ("Your name is %s." % d["name"]) if d["name"] else "I don't know your name yet. Say 'my name is ...'.")
        parts = (["Your name is %s." % d["name"]] if d["name"] else []) + (["I remember: " + "; ".join(d["memories"][-5:]) + "."] if d["memories"] else [])
        return say("Memories", " ".join(parts) or "I don't know anything about you yet. Say 'remember that ...'.")
    m = re.match(r"forget\s+(?:that\s+|about\s+)?(.+)", l)
    if m:
        with LOCK:
            d = load()
            keep = [x for x in d["memories"] if m.group(1) not in x.lower()]
            gone = len(d["memories"]) - len(keep)
            d["memories"] = keep
            save(d)
        return say("Forgotten", ("Forgot %d memor%s." % (gone, "y" if gone == 1 else "ies")) if gone else "I don't have a memory like that.")
    # history search
    m = re.match(r"(?:search|find|look)\s+(?:through\s+)?(?:my\s+)?(?:history|dictation|dictations|past chats?)\s+(?:for\s+|about\s+)?(.+)|what did i (?:say|ask|dictate)\s+(?:about\s+)?(.+)", l)
    if m:
        term = (m.group(1) or m.group(2)).strip()
        try:
            import vo_store
            rows = [e for e in vo_store.Store(os.path.join(HERE, "data")).history() if term in e.get("text", "").lower()]
        except Exception:
            rows = []
        if not rows:
            return say("History", "Nothing in your history mentions " + term + ".")
        return say("History", "%d match%s. Latest: %s" % (len(rows), "" if len(rows) == 1 else "es", rows[0]["text"][:120]))
    # contacts
    m = re.match(r"(?:what(?:'s| is)|find|get|look up)\s+(?:me\s+)?([a-z][\w' ]{1,30}?)(?:'s| s)\s+(?:e-?mail|email address|address)$", l)
    if m:
        try:
            import vo_connect
            found = vo_connect.find_contact(m.group(1))
        except Exception:
            found = []
        if not found:
            return say("Contacts", "I couldn't find %s in your email contacts. Connect email in Settings > Apps." % m.group(1).title())
        a, n = found[0]
        return say("Contact", "%s: %s" % (n or m.group(1).title(), a))
    # free time
    m = re.match(r"when (?:am i|are we|do i have time|is a good time).*?(free|available)(?:\s+(today|tomorrow))?|find (?:me )?(?:a )?(?:free )?(?:time|slot)s?(?:\s+(today|tomorrow))?", l)
    if m:
        off = 1 if "tomorrow" in l else 0
        try:
            import vo_connect
            if not vo_connect.connected("gcal"):
                return say("Free time", "Connect Google Calendar in Settings > Apps and I can find your free time.")
            from datetime import date
            f = vo_connect.get("gcal")["fields"]
            day = date.today() + timedelta(days=off)
            evs = [e for e in vo_connect._calendar_events(f["url"], day, day + timedelta(days=1)) if not e[3]]
            start = datetime.combine(day, datetime.min.time()).astimezone().replace(hour=9)
            end = start.replace(hour=18)
            cur = max(start, datetime.now().astimezone()) if off == 0 else start
            free = []
            for s, _t, mins, _a in sorted(evs, key=lambda e: e[0]):
                e_ = s + timedelta(minutes=mins)
                if s > cur and (s - cur) >= timedelta(minutes=30):
                    free.append((cur, s))
                cur = max(cur, e_)
            if end - cur >= timedelta(minutes=30):
                free.append((cur, end))
            fmt = lambda t: t.strftime("%I:%M %p").lstrip("0")
            lab = "tomorrow" if off else "today"
            return say("Free time", ("You're free " + ", ".join("%s to %s" % (fmt(a), fmt(b)) for a, b in free[:4]) + " " + lab + ".") if free else "You have no free 30-minute gaps " + lab + " between 9 and 6.")
        except Exception as exc:
            return say("Free time", "I couldn't read your calendar (%s)." % type(exc).__name__)
    return None

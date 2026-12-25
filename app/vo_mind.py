"""The AI's mind: a folder of Markdown notes (an Obsidian-style vault of linked notes). Before the local model answers, the
best matching note passages are looked up and given to it, so it answers from what is written there.

Vaults read: Mind\\ next to the program (the built-in engineering notes), plus your own Obsidian vault if you put its folder path
in data\\vault_path.txt. New notes ("add to my mind ...") are written to Mind\\Inbox\\."""
import math
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BUILTIN = os.path.join(HERE, "Mind")
STOP = set("a an the of to in on at is are was were be been do does did what whats how why when who which that this these those for from with and or "
           "it its my me i you your can could would should about tell explain give show please there their them as by if so not no yes "
           "much many more most some any one two get got".split())
_IDX = {"chunks": [], "df": {}, "at": 0.0, "sig": None}


def roots():
    out = [BUILTIN]
    try:
        with open(os.path.join(HERE, "data", "vault_path.txt"), encoding="utf-8") as f:
            p = f.read().strip().strip('"')
        if p and os.path.isdir(p) and os.path.abspath(p) != os.path.abspath(BUILTIN):
            out.append(p)
    except OSError:
        pass
    return out


def _words(text):
    ws = []
    for w in re.findall(r"[a-z0-9][a-z0-9\-\+\.]*[a-z0-9]|[a-z0-9]", text.lower()):
        w = w.rstrip(".-")
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if w and w not in STOP and w not in ("doe", "wa", "ha"):
            ws.append(w)
    return ws


def _files():
    out = []
    for r in roots():
        for dp, dns, fns in os.walk(r):
            dns[:] = [d for d in dns if not d.startswith(".") and d.lower() not in ("node_modules", "templates")]
            for fn in fns:
                if fn.lower().endswith(".md"):
                    fp = os.path.join(dp, fn)
                    try:
                        if os.path.getsize(fp) < 300000:
                            out.append(fp)
                    except OSError:
                        pass
            if len(out) > 4000:
                return out
    return out


def _chunks_of(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    title = os.path.splitext(os.path.basename(path))[0]
    text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)
    out, cur, head = [], [], title
    def flush():
        body = "\n".join(cur).strip()
        if len(body) > 25:
            out.append({"title": title, "head": head, "text": body, "path": path})
    for ln in text.splitlines():
        if ln.startswith("#"):
            flush()
            cur.clear()
            head = ln.lstrip("# ").strip() or title
            continue
        cur.append(ln)
        if sum(len(x) for x in cur) > 700:
            flush()
            cur.clear()
    flush()
    return out


def _build():
    files = _files()
    sig = tuple(sorted((p, int(os.path.getmtime(p))) for p in files if os.path.exists(p)))
    if sig == _IDX["sig"]:
        return
    chunks, df = [], {}
    for p in files:
        for c in _chunks_of(p):
            c["words"] = _words(c["text"])
            c["tw"] = set(_words(c["title"] + " " + c["head"]))
            for w in set(c["words"]) | c["tw"]:
                df[w] = df.get(w, 0) + 1
            chunks.append(c)
    _IDX.update(chunks=chunks, df=df, sig=sig)


def refresh():
    if time.time() - _IDX["at"] > 20:
        _IDX["at"] = time.time()
        _build()


def search(question, k=3):
    """Best passages for a question: list of (score, chunk). Empty when nothing is a real match."""
    refresh()
    qw = [w for w in dict.fromkeys(_words(question)) if not re.fullmatch(r"[\d.]+|\d[\d.]*[a-z]{0,3}", w)]   # numbers and "10mm" style words say nothing about the topic
    chunks, df = _IDX["chunks"], _IDX["df"]
    if not qw or not chunks:
        return []
    n = len(chunks)
    scored = []
    for c in chunks:
        words = set(c["words"])
        s, hit = 0.0, 0
        for w in qw:
            idf = math.log(1 + n / (1 + df.get(w, 0)))
            if w in words or w in c["tw"]:
                hit += 1
                s += idf * (2.0 if w in c["tw"] else 1.0)
        if hit:
            scored.append((s * (0.7 + 0.3 * hit / len(qw)), c))
    scored.sort(key=lambda t: -t[0])
    top = scored[0][0] if scored else 0.0
    return [t for t in scored[:k] if t[0] >= 2.4 and t[0] >= 0.45 * top]


def context(question, k=3, limit=1500):
    """Text to hand to the model, or '' when the vault has nothing relevant."""
    hits = search(question, k)
    if not hits:
        return ""
    out, used = [], 0
    for _, c in hits:
        piece = "[%s > %s] %s" % (c["title"], c["head"], re.sub(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", r"\1", c["text"]))
        if used + len(piece) > limit:
            piece = piece[:max(0, limit - used)]
        if not piece:
            break
        out.append(piece)
        used += len(piece)
    return "\n".join(out)


def add_note(text):
    os.makedirs(os.path.join(BUILTIN, "Inbox"), exist_ok=True)
    day = time.strftime("%Y-%m-%d")
    p = os.path.join(BUILTIN, "Inbox", day + ".md")
    new = not os.path.exists(p)
    with open(p, "a", encoding="utf-8") as f:
        if new:
            f.write("# Inbox %s\n" % day)
        f.write("- %s %s\n" % (time.strftime("%H:%M"), text.strip()))
    _IDX["sig"] = None
    _IDX["at"] = 0.0
    return p


def _safe_title(title):
    t = re.sub(r'[\\/:*?"<>|#^\[\]]+', " ", title).strip(" .")
    t = re.sub(r"\s+", " ", t)
    return t[:80].strip().title() if t and t == t.lower() else t[:80]


def link_known(body, own_title=""):
    """Turn the first mention of every existing note title into an Obsidian [[link]], so new notes join the graph."""
    refresh()
    titles = sorted({c["title"] for c in _IDX["chunks"] if len(c["title"]) >= 5 and not re.match(r"\d{4}-\d\d-\d\d$", c["title"])},
                    key=len, reverse=True)
    for t in titles:
        if t.lower() == own_title.lower():
            continue
        m = re.search(r"(?<![\[\w])" + re.escape(t) + r"(?![\w\]])", body, re.I)
        if m and "[[" not in body[max(0, m.start() - 2):m.start()]:
            body = body[:m.start()] + "[[" + m.group(0) + "]]" + body[m.end():]
    return body


def write_note(title, body, folder="Notes", note=""):
    """Create the note Mind/<folder>/<title>.md, or append to it when it already exists. Returns (path, created)."""
    title = _safe_title(title) or "Untitled"
    d = os.path.join(BUILTIN, folder)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, title + ".md")
    created = not os.path.exists(p)
    body = link_known(body.strip(), title)
    with open(p, "a", encoding="utf-8") as f:
        if created:
            f.write("# %s\n" % title)
            if note:
                f.write("*%s*\n\n" % note)
        else:
            f.write("\n## Added %s\n" % time.strftime("%Y-%m-%d %H:%M"))
        f.write(body + "\n")
    _IDX["sig"] = None
    _IDX["at"] = 0.0
    return p, created

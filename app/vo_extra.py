"""Five extras the AI brain can use: exact maths (a safe Python step), research with sources, summaries of a copied file, an inbox digest with
reply drafts, and a memory that learns lasting facts you tell it. Nothing here sends or deletes anything by itself."""
import vo_status
import ast
import email
import email.utils
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

import vo_files

HERE = os.path.dirname(os.path.abspath(__file__))


# ================================================================== 1. exact maths ==
_OK_MODULES = {"math", "cmath", "fractions", "decimal", "statistics"}
_BAD_NAMES = {"open", "exec", "eval", "compile", "input", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars",
              "breakpoint", "help", "memoryview", "exit", "quit"}


def check_code(code):
    """Reject anything but plain maths. -> None if fine, else the reason."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return "syntax error: %s" % exc.msg
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] not in _OK_MODULES:
                    return "import %s is not allowed" % a.name
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "").split(".")[0] not in _OK_MODULES:
                return "import from %s is not allowed" % n.module
        elif isinstance(n, ast.Name) and (n.id in _BAD_NAMES or n.id.startswith("__")):
            return "%s is not allowed" % n.id
        elif isinstance(n, ast.Attribute) and n.attr.startswith("_"):
            return "attribute %s is not allowed" % n.attr
    return None


def _python_exe():
    exe = sys.executable
    base = os.path.join(os.path.dirname(exe), "python.exe")
    return base if os.path.isfile(base) else exe


def run_code(code, timeout=6):
    """Run a short maths snippet in a separate, isolated Python. -> (ok, printed output or the error)."""
    bad = check_code(code)
    if bad:
        return False, bad
    try:
        p = subprocess.run([_python_exe(), "-I", "-c", code], capture_output=True, timeout=timeout, cwd=tempfile.gettempdir(),
                           creationflags=0x08000000, env={"SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "PATH": ""})
    except subprocess.TimeoutExpired:
        return False, "the calculation took too long"
    out = p.stdout.decode("utf-8", "replace").strip()
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()
        return False, (err[-1] if err else "it failed")[:200]
    return True, out[:2500] or "(it printed nothing)"


# ================================================================== 2. research ==
_RESEARCH = re.compile(r"^(?:please\s+)?(?:can you\s+)?(?:research|investigate|dig into|look into|do (?:some |a )?(?:deep )?research (?:on|about|into)|deep dive (?:on|into)|find out everything about)\s+(.+?)[.?!]*$", re.I)


def research_trigger(q):
    m = _RESEARCH.match((q or "").strip())
    return m.group(1).strip() if m and 1 <= len(m.group(1).split()) <= 14 else None


def shop_search(query, llm, domain):
    """Real prices for 'how much is ...' / 'find me a ...': a short answer and the pages it came from (never made-up listings)."""
    import vo_web
    res = vo_web.search("%s price" % query, 6)
    if not res:
        t = "I couldn't find any prices for %s." % query
        return {"kind": "answer", "title": "Prices", "text": t, "reply": t, "live": True}
    ctx = "\n".join("[%d] %s (%s): %s" % (i + 1, r["title"], domain(r["url"]), r["snippet"]) for i, r in enumerate(res))
    system = ("Say what this product costs, using ONLY the numbered web results below. First compare every price shown for the same item. "
              "Then answer in exactly two short sentences, under 45 words together: sentence 1 is the lowest price and which site has it; "
              "sentence 2 is what others charge. Quote prices and currencies exactly as written. If no price is shown, say so. "
              "Never invent a price or a shop. No lists, no markdown, no working out.\n\nWeb results:\n" + ctx)
    text = (llm("price of " + query, system=system, tokens=1500) or "").strip() or "I couldn't find a clear price."
    said = re.sub(r"[^a-z0-9]", "", text.lower())
    named = lambda r: re.sub(r"[^a-z0-9]", "", domain(r["url"]).lower().split(".")[0]) in said          # the shops the answer names come first
    res = sorted((r for r in res if r.get("url")), key=lambda r: not named(r))
    sources = [(r["title"][:70], domain(r["url"]), r["url"]) for r in res[:4]]
    return {"kind": "answer", "title": "Prices", "text": text, "reply": text, "sources": sources, "live": True}


def research(topic, llm, domain):
    """Several web results -> a short spoken summary, a few more sentences with [1] [2] source numbers, and a clickable source list."""
    import vo_web
    res = vo_web.search(topic, 6)
    if not res:
        t = "I couldn't find enough on the web about %s." % topic
        return {"kind": "answer", "title": "Research", "text": t, "reply": t, "live": True}
    ctx = "\n".join("[%d] %s (%s): %s" % (i + 1, r["title"], domain(r["url"]), r["snippet"]) for i, r in enumerate(res))
    system = ("Write a short research answer about the topic using ONLY the numbered web results below. First, two sentences that summarise it for someone listening. "
              "Then a blank line, then three to five sentences of detail with the source numbers in square brackets after each fact, like [1] or [2][3]. "
              "If the sources disagree, say so. If they don't cover something, don't guess. Plain English, no markdown, no lists.\n\nWeb results:\n" + ctx)
    text = (llm(topic, system=system, tokens=2500) or "").strip()
    if not text:
        text = "I couldn't put a clear answer together."
    summary = re.sub(r"\s*\[\d+\]", "", text.split("\n\n")[0]).strip()
    sources = [(r["title"][:70], domain(r["url"]), r["url"]) for r in res[:4] if r.get("url")]
    return {"kind": "answer", "title": "Research", "text": text, "reply": summary, "sources": sources, "live": True}


# ================================================================== 3. summarise a copied file ==
_FILE_WORDS = r"(?:file|document|doc|pdf|spreadsheet|sheet|presentation|slides?|report|paper|clipboard|copied|code|script)"
_FILE_VERBS = r"(?:summari[sz]e|summary of|sum up|tl;?dr|go through|review|what(?:'s| is) in|explain|read)"
_SENSITIVE = re.compile(r"(password|passwd|secret|credential|token|\.pem$|\.key$|\.pfx$|\.env$|id_rsa|api[_ -]?key|wallet|seed ?phrase)", re.I)
_TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".log", ".py", ".js", ".ts", ".html", ".htm", ".xml", ".ini", ".yaml", ".yml", ".c", ".cpp",
             ".h", ".ino", ".java", ".cs", ".rs", ".go", ".sql", ".css", ".gcode", ".nc", ".tex", ".rtf", ".cfg", ".toml", ".bat", ".ps1", ".sh"}


def file_trigger(q):
    t = (q or "").strip().lower()
    return bool(re.search(_FILE_VERBS, t) and re.search(r"\b(?:this|that|the|my|what i(?:'ve)?)\b.*\b" + _FILE_WORDS + r"\b|\b(?:copied|clipboard)\b", t)
                and len(t.split()) <= 14)


def _xml_text(data):
    data = re.sub(r"</w:p>|</a:p>|</row>", "\n", data)
    data = re.sub(r"</c>|</w:tc>|</w:tab/>", "\t", data)
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"<[^>]+>", "", data))


def read_file_text(path, limit):
    """-> (text, note). Raises ValueError with a friendly reason when it can't be read."""
    real = os.path.realpath(path)
    if real.lower().startswith(os.path.realpath(os.path.join(HERE, "data")).lower()):
        raise ValueError("I won't read files from the app's own data folder.")
    name = os.path.basename(real)
    if _SENSITIVE.search(name):
        raise ValueError("That file name looks like it holds secrets, so I won't read it.")
    if not os.path.isfile(real):
        raise ValueError("I can only summarise a single file, not a folder.")
    ext = os.path.splitext(real)[1].lower()
    plain = ext in _TEXT_EXT or ext in vo_files.MORE_TEXT or ext == ""
    most = vo_files.LIMIT.get(ext, vo_files.DOCUMENT_LIMIT)
    if not plain and os.path.getsize(real) > most:
        raise ValueError("That file is bigger than %d MB." % (most // 1_000_000))
    if ext in vo_files.KINDS:
        text = vo_files.read(real, ext)
    elif ext in _TEXT_EXT or ext in vo_files.MORE_TEXT or ext == "":
        with open(real, "rb") as f:
            text = f.read(limit * 4).decode("utf-8", "replace")
    elif ext in (".docx", ".pptx"):
        with zipfile.ZipFile(real) as z:
            names = z.namelist()
            if ext == ".docx":
                parts = ["word/document.xml"]
            else:
                parts = sorted([n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)], key=lambda n: int(re.findall(r"\d+", n)[0]))
            text = "\n\n".join(_xml_text(z.read(p).decode("utf-8", "replace")) for p in parts if p in names)
    elif ext == ".pdf":
        try:
            import pypdf
        except ImportError:
            raise ValueError("I need the small pypdf package to read PDFs. Say 'install PDF support' and I'll ask you first.")
        rd = pypdf.PdfReader(real)
        pages, have = [], 0
        for pg in rd.pages[:1000]:                      # until there is as much as will be used
            pages.append(pg.extract_text() or "")
            have += len(pages[-1])
            if have >= limit:
                break
        text = "\n".join(pages)
    else:
        raise ValueError("I can't read %s files yet." % (ext or "that kind of"))
    text = re.sub(r"[ \t]+\n", "\n", text).strip()
    if not text:
        raise ValueError("I couldn't find any text in that file.")
    return text[:limit], name


MODEL_TALK = ("You are EDITH. Someone just showed you a 3D model. Tell them in two short spoken sentences what it is, like a friend looking at it. "
              "First say what the thing is in everyday words (a robot, a car, a drone, a phone stand), worked out from its name and the names of its components. "
              "Then say how many components it has and the few main ones, like motors, wheels or a battery. If it has one component, just say what it is. "
              "Never mention faces, triangles, bodies, points, screw sizes, measurements, units, file formats, dates or the program it was made in, and don't read out odd part names. "
              "If you can't tell what it is, say what it seems to be. Plain English, no markdown, no lists, no questions.")
DROP = [None]          # a file dropped on the bar (set by the bar, used once)


@vo_status.doing("Reading file")
def summarize_clipboard(llm, limit, clip_files, clip_text, claude_complete=None):
    """Summary of the file dropped on the bar, the file you copied in Explorer, or copied text. Returns an answer card."""
    files = [DROP[0]] if DROP[0] else clip_files()
    dropped = bool(DROP[0])
    DROP[0] = None
    import vo_viewer
    if files:
        try:
            text, name = read_file_text(files[0], limit)
        except (ValueError, OSError, zipfile.BadZipFile) as exc:
            msg = str(exc) if isinstance(exc, ValueError) else "I couldn't open that file."
            return {"kind": "answer", "title": "File", "text": msg, "reply": msg, "live": True}
        title = name
    else:
        text = (clip_text() or "").strip()
        if len(text) < 80:
            msg = "I don't see a file or any longer text on the clipboard. Copy a file in Explorer (Ctrl+C) or select text and copy it, then ask again."
            return {"kind": "answer", "title": "Nothing copied", "text": msg, "reply": msg, "live": True}
        text, title = text[:limit], "the copied text"
    system = ("You are EDITH. Summarise the document below for someone listening: what it is, the main points, and any numbers, names or deadlines that matter. "
              "At most five short spoken sentences, plain English, no markdown, no lists.")
    model = bool(files) and vo_viewer.can_show(files[0])
    if model:                                                      # a 3D model: what the thing is, not what the file holds
        try:
            text = vo_files.model_outline(files[0])
        except OSError:
            pass
        system = MODEL_TALK
    out = llm("Document: %s\n\n%s" % (title, text), system=system, tokens=1500)
    out = re.sub(r"[*#`]+", "", out or "").strip() or "I couldn't summarise that."
    card = {"kind": "answer", "title": title[:40], "text": out, "reply": out, "live": True}
    if files and dropped and claude_complete:                      # a dropped file: also say where it belongs, with a button to put it there
        try:
            with_move_offer(card, organise_plan(files[0], claude_complete))
        except Exception:
            pass
    if files and vo_viewer.can_show(files[0]):                     # a 3D file: offer to look at it
        import vo_print
        card["buttons"] = [("View in 3D", "view3d:" + files[0])] + vo_print.button(files[0]) + (card.get("buttons") or [])
    return card


# ================================================================== 3b. file organiser ==
PLAN = [None]                           # the move being offered: {"src", "dest", "folder"}; nothing moves until you press the button
UNDO = [None]                           # the last move made: (now_at, was_at)
_ORG = re.compile(r"\b(?:organi[sz]e|sort|tidy|file|put|move|store|save)\b.*\b(?:this|that|it)\b.*\b(?:file|document|doc|pdf|download|away|where it belongs|right (?:place|folder))\b"
                  r"|\bwhere (?:should|does|do) (?:this|that|it)(?: file)? (?:go|belong)\b|\b(?:organi[sz]e|file|sort) (?:this|that|the copied|my copied)\b", re.I)
_BAD_DIRS = ("windows", "program files", "programdata", "appdata")


def organise_trigger(q):
    t = (q or "").strip()
    return bool(_ORG.search(t)) and len(t.split()) <= 14


def documents_dir():
    return os.path.join(os.path.expanduser("~"), "Documents")


def _clean_name(s, fallback):
    s = re.sub(r"[<>:\"/\\|?*\x00-\x1f]", "", str(s or "")).strip(" .")
    return s[:120] or fallback


def _clean_folder(s):
    parts = [re.sub(r"[^\w .&()+-]", "", p).strip(" .") for p in re.split(r"[\\/>]+", str(s or ""))]
    parts = [p[:32] for p in parts if p and p != ".."]
    return os.path.join(*parts[:2]) if parts else ""


def _free_path(path):
    base, ext = os.path.splitext(path)
    n, p = 2, path
    while os.path.exists(p):
        p = "%s (%d)%s" % (base, n, ext)
        n += 1
    return p


def _movable(path):
    real = os.path.realpath(path)
    low = real.lower()
    if low.startswith(os.path.realpath(os.path.join(HERE, "data")).lower()) or low.startswith(os.path.realpath(HERE).lower()):
        raise ValueError("I won't move files that belong to this app.")
    parts = [p.lower() for p in re.split(r"[\\/]", low)]
    if any(p in _BAD_DIRS for p in parts):
        raise ValueError("I won't move files out of system or program folders.")
    if not os.path.isfile(real):
        raise ValueError("I can only file a single file, not a folder.")
    return real


def organise_plan(path, claude_complete):
    """Asks Claude where a file belongs under Documents (an existing folder when one fits) and what to call it. Moves nothing."""
    src = _movable(path)
    name = os.path.basename(src)
    docs = documents_dir()
    try:
        have = sorted(d for d in os.listdir(docs) if os.path.isdir(os.path.join(docs, d)) and not d.startswith((".", "$")) and d.lower() not in ("my music", "my pictures", "my videos"))[:40]
    except OSError:
        have = []
    snippet = ""
    if not _SENSITIVE.search(name):
        try:
            snippet = read_file_text(src, 1500)[0]
        except Exception:
            snippet = ""
    system = ("You file documents. Reply with only a JSON object: {\"folder\": \"...\", \"name\": \"...\", \"why\": \"...\"}. "
              "folder: pick one of the existing folders when it truly fits, otherwise a short new folder name (one or two words; "
              "'Parent/Child' only when clearly useful). name: a clean, descriptive file name that keeps the same extension, no path. "
              "why: under 12 words.")
    user = "File name: %s\nSize: %d KB\nExisting folders in Documents: %s\n\nStart of the file:\n%s" % (name, os.path.getsize(src) // 1024, ", ".join(have) or "(none)", snippet[:1500] or "(no readable text)")
    out = claude_complete(system, user, max_tokens=200)
    m = re.search(r"\{.*\}", out or "", re.S)
    d = json.loads(m.group(0)) if m else {}
    folder = _clean_folder(d.get("folder")) or "Organised"
    ext = os.path.splitext(name)[1]
    new = _clean_name(d.get("name"), name)
    if ext and not new.lower().endswith(ext.lower()):
        new = os.path.splitext(new)[0] + ext
    for h in have:                                    # an existing folder spelled differently ("robotics") reuses the real one
        if h.lower() == folder.lower():
            folder = h
    dest = os.path.join(docs, folder, new)
    if os.path.normcase(os.path.dirname(dest)) == os.path.normcase(os.path.dirname(src)) and new == name:
        return {"src": src, "dest": src, "folder": folder, "name": name, "why": "", "already": True}
    return {"src": src, "dest": dest, "folder": folder, "name": new, "why": str(d.get("why") or "")[:100]}


def with_move_offer(card, plan):
    """Adds the 'Move it' offer to an answer card."""
    PLAN[0] = plan
    rel = os.path.join("Documents", plan["folder"], plan["name"]).replace("\\", " > ")
    if plan.get("already"):
        card["note"] = "This file already sits in a good place."
        return card
    card["note"] = "File it at: " + rel
    card["reply"] = (card.get("reply") or "").rstrip() + " I can file it in %s if you like." % plan["folder"].replace("\\", " ")
    card["buttons"] = [("Move it", "move:do"), ("Not now", "close")]
    return card


def do_move():
    """The Move it button. Returns a message."""
    plan = PLAN[0]
    if not plan:
        return "There is nothing to move."
    PLAN[0] = None
    try:
        src = _movable(plan["src"])
        dest = _free_path(plan["dest"])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        import shutil
        shutil.move(src, dest)
    except (OSError, ValueError) as exc:
        return "I couldn't move it: %s" % (exc if isinstance(exc, ValueError) else "the file is in use or protected.")
    UNDO[0] = (dest, src)
    return "Done. Moved to %s." % os.path.relpath(dest, os.path.dirname(documents_dir())).replace("\\", " > ")


def undo_move():
    if not UNDO[0]:
        return "There is no move to undo."
    now_at, was = UNDO[0]
    UNDO[0] = None
    try:
        if os.path.exists(was):
            return "I can't undo it: something is already at the old place."
        import shutil
        os.makedirs(os.path.dirname(was), exist_ok=True)
        shutil.move(now_at, was)
        return "Put it back where it was."
    except OSError:
        return "I couldn't put it back."


def organise_clipboard(clip_files, claude_complete):
    """'Organise this file' by voice: the dropped or copied file -> an answer card offering to move it."""
    files = [DROP[0]] if DROP[0] else clip_files()
    DROP[0] = None
    if not files:
        msg = "I don't see a file. Drop one on the bar, or copy it in Explorer (Ctrl+C), then ask again."
        return {"kind": "answer", "title": "No file", "text": msg, "reply": msg, "live": True}
    try:
        plan = organise_plan(files[0], claude_complete)
    except ValueError as exc:
        return {"kind": "answer", "title": "File", "text": str(exc), "reply": str(exc), "live": True}
    except Exception:
        msg = "I couldn't decide where that belongs."
        return {"kind": "answer", "title": "File", "text": msg, "reply": msg, "live": True}
    t = "Here's where I'd put %s." % os.path.basename(plan["src"])
    card = {"kind": "answer", "title": os.path.basename(plan["src"])[:40], "text": t, "reply": t, "live": True}
    return with_move_offer(card, plan)


# ================================================================== 3c. find a file from a description ==
_FIND_VERB = r"(?:find|locate|search for|look for|looking for|where(?:'s| is| are| did i (?:save|put|download|store))|pull up|dig up|get me|i (?:saved|downloaded|made|wrote|had) )"
_FIND_WORD = r"(?:files?|documents?|docs?|pdfs?|spreadsheets?|sheets?|presentations?|slides|photos?|pictures?|images?|screenshots?|reports?|invoices?|receipts?|resume|cv|downloads?|videos?|notes?|folder|datasheets?|manuals?|guides?|contracts?|certificates?|assignments?|essays?|drawings?|models?|designs?|projects?|tickets?|presentations?|worksheets?)"
_NOT_FILE = re.compile(r"\b(?:e-?mails?|mail|inbox|gmail|weather|forecast|stock|price|online|on the web|on google|wikipedia|calendar|slack|jira)\b", re.I)
SKIP_DIRS = {"node_modules", "__pycache__", "site-packages", "venv", ".venv", "$recycle.bin", "appdata", "obj", "bin", ".git", ".idea", ".vs"}
RISKY_EXT = {".exe", ".bat", ".cmd", ".ps1", ".msi", ".scr", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".lnk", ".com", ".pif", ".reg", ".hta", ".jar", ".cpl", ".dll"}
_INDEX = {"t": 0.0, "files": []}


def find_file_trigger(q):
    t = (q or "").strip()
    return bool(re.search(_FIND_VERB, t, re.I) and re.search(r"\b" + _FIND_WORD + r"\b", t, re.I)) and not _NOT_FILE.search(t) \
        and bool(re.search(r"\b(?:my|the|a|that|this|i|on my|about|from|called|named|with)\b", t, re.I)) and len(t.split()) <= 40


def search_roots():
    home = os.path.expanduser("~")
    out = []
    for n in ("Documents", "Downloads", "Desktop", "Pictures"):
        p = os.path.join(home, n)
        if os.path.isdir(p):
            out.append(p)
    return out


def build_index(force=False):
    """Name, folder, size and date of the files in your personal folders (kept for ten minutes). File contents are not stored."""
    if not force and _INDEX["files"] and time.time() - _INDEX["t"] < 600:
        return _INDEX["files"]
    mine = os.path.realpath(HERE).lower()
    files = []
    stack = list(search_roots())
    while stack and len(files) < 80000:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    n = e.name
                    if n.startswith((".", "~$")):
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if n.lower() not in SKIP_DIRS and os.path.realpath(e.path).lower() != mine:
                                stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            st = e.stat()
                            files.append((e.path, n, st.st_size, st.st_mtime))
                    except OSError:
                        continue
        except OSError:
            continue
    _INDEX.update(t=time.time(), files=files)
    return files


def _fmt_date(ts):
    return time.strftime("%d %b %Y", time.localtime(ts)).lstrip("0")


@vo_status.doing("Searching files")
def find_files(description, claude_complete, now=None):
    """Description in words -> up to 5 best matches [(path, score)], using Claude only to turn the wording into search terms."""
    today = time.strftime("%Y-%m-%d", time.localtime(now or time.time()))
    system = ("You turn a description of a file on someone's computer into search terms. Reply with only JSON: "
              "{\"words\": [up to 6 lowercase words likely to be in the file name or its text, most useful first], "
              "\"ext\": [file extensions like \".pdf\", only if the kind of file is clear, else empty], "
              "\"after\": \"YYYY-MM-DD or empty\", \"before\": \"YYYY-MM-DD or empty\"}. Today is %s. "
              "Use after/before only when the description gives a time (last week, in March, yesterday). Include word forms and synonyms people might use." % today)
    out = claude_complete(system, description, max_tokens=250)
    m = re.search(r"\{.*\}", out or "", re.S)
    spec = json.loads(m.group(0)) if m else {}
    words = [w.lower() for w in (spec.get("words") or []) if isinstance(w, str) and len(w) > 1][:8]
    exts = [e.lower() if e.startswith(".") else "." + e.lower() for e in (spec.get("ext") or []) if isinstance(e, str)]
    def _ts(s):
        try:
            return time.mktime(time.strptime(str(s)[:10], "%Y-%m-%d"))
        except Exception:
            return None
    after, before = _ts(spec.get("after")), _ts(spec.get("before"))
    if before:
        before += 86400
    files = build_index()
    scored = []
    for path, name, size, mt in files:
        if after and mt < after or before and mt > before:
            continue
        low = name.lower()
        stem = re.sub(r"[_\-.]+", " ", low)
        sc = sum(3 for w in words if w in stem)
        folder = os.path.dirname(path).lower()
        sc += sum(1 for w in words if w in folder)
        ext = os.path.splitext(low)[1]
        if exts:
            if ext in exts:
                sc += 2
            elif sc < 6:
                continue
        scored.append([sc, mt, path, name, size, ext])
    # contents: readable files that the name did not already settle
    readable = [r for r in scored if r[5] in _TEXT_EXT | {".docx", ".pptx", ".xlsx", ".pdf"} and r[4] < 3_000_000 and not _SENSITIVE.search(r[3])]
    named = sum(1 for r in scored if r[0] >= 3)
    if words and named < 5:
        readable.sort(key=lambda r: -r[1])
        t0 = time.time()
        for r in readable[:250]:
            if time.time() - t0 > 7:
                break
            try:
                text = read_file_text(r[2], 6000)[0].lower()
            except Exception:
                continue
            hits = sum(1 for w in words if w in text)
            if hits:
                r[0] += 2 * hits
    best = [r for r in scored if r[0] > 0]
    best.sort(key=lambda r: (-r[0], -r[1]))
    return [(r[2], r[0], r[1], r[4]) for r in best[:5]]


def find_file_card(description, claude_complete):
    try:
        res = find_files(description, claude_complete)
    except Exception:
        msg = "I couldn't search your files just now."
        return {"kind": "answer", "title": "Find a file", "text": msg, "reply": msg, "live": True}
    if not res:
        msg = "I couldn't find a file that matches that in Documents, Downloads, Desktop or Pictures. Try describing it another way."
        return {"kind": "answer", "title": "Find a file", "text": msg, "reply": msg, "live": True}
    home = os.path.expanduser("~")
    top = res[0]
    rel = os.path.dirname(os.path.relpath(top[0], home)).replace("\\", " > ")
    text = "Best match: %s, in %s (changed %s)." % (os.path.basename(top[0]), rel or "your files", _fmt_date(top[2]))
    reply = "I found %s in %s." % (os.path.splitext(os.path.basename(top[0]))[0], rel.replace(" > ", ", ") or "your files")
    srcs = []
    for p, sc, mt, size in res:
        srcs.append((os.path.basename(p), os.path.basename(os.path.dirname(p)) + " \u00b7 " + _fmt_date(mt), "openfile:" + p))
    risky = os.path.splitext(top[0])[1].lower() in RISKY_EXT
    btns = ([] if risky else [("Open", "openfile:" + top[0])]) + [("Show in folder", "showfile:" + top[0])]
    return {"kind": "answer", "title": "Found it" if len(res) == 1 else "Found %d files" % len(res), "text": text, "reply": reply, "live": True,
            "sources": srcs[1:] if len(srcs) > 1 else None, "sources_title": "Also possible", "buttons": btns}


def open_found(path, show=False):
    """Opens a file you were shown (or shows it in Explorer). Programs and scripts are never run: they are only shown."""
    real = os.path.realpath(path)
    if not os.path.isfile(real):
        return "That file isn't there any more."
    if show or os.path.splitext(real)[1].lower() in RISKY_EXT:
        subprocess.Popen(["explorer", "/select," + real])
        return "Showing it in Explorer."
    os.startfile(real)
    return "Opening it."


# ================================================================== 3d. find things in Google Drive ==
_DRIVE_WORD = re.compile(r"\b(?:google\s+drive|my\s+drive|in\s+drive|on\s+drive|from\s+drive|search\s+drive|check\s+drive)\b(?!\s*-?\s*(?:train|base|gear|shaft|motor|wheel|system|code|station|team|belt|pulley))", re.I)
_DRIVE_VERB = re.compile(r"\b(?:find|search|look|looking|locate|where|pull up|show|get|open|do i have|did i)\b", re.I)


def drive_trigger(q):
    t = (q or "").strip()
    return bool(_DRIVE_WORD.search(t) and _DRIVE_VERB.search(t)) and len(t.split()) <= 40


def drive_card(question, claude_complete, connected, search=None):
    """Words in -> Drive search -> a card with the best match, an Open button and a few more. Read only."""
    if not connected:
        msg = "Google Drive isn't connected yet. It takes about five minutes and it's free."
        return {"kind": "answer", "title": "Google Drive", "text": msg, "reply": msg, "live": True, "buttons": [("Connect Google Drive", "connect:gdrive")]}
    import vo_connect
    search = search or vo_connect.drive_search
    today = time.strftime("%Y-%m-%d")
    system = ("You turn a request to find something in Google Drive into search terms. Reply with only JSON: "
              "{\"words\": [up to 4 lowercase words likely in the file's name or text, most useful first], "
              "\"kind\": \"document|spreadsheet|presentation|pdf|image|folder|\" (only if the kind of file is clear, else empty), "
              "\"after\": \"YYYY-MM-DD or empty\", \"before\": \"YYYY-MM-DD or empty\"}. Today is %s. "
              "Leave out words like drive, google, find, my. Use after/before only when a time is given." % today)
    try:
        m = re.search(r"\{.*\}", claude_complete(system, question, max_tokens=200) or "", re.S)
        spec = json.loads(m.group(0)) if m else {}
        res = search(spec.get("words") or [], str(spec.get("kind") or ""), str(spec.get("after") or ""), str(spec.get("before") or ""))
    except Exception as exc:
        msg = "I couldn't search your Drive just now (%s). Check it's still connected in Settings > Apps." % type(exc).__name__
        return {"kind": "answer", "title": "Google Drive", "text": msg, "reply": msg, "live": True}
    if not res:
        msg = "I couldn't find anything in your Drive that matches. Try describing it another way."
        return {"kind": "answer", "title": "Google Drive", "text": msg, "reply": msg, "live": True}
    import vo_connect as vc
    top = res[0]
    kind = vc.DRIVE_LABEL.get(top["mime"], "file")
    text = "Best match: %s (%s, changed %s)." % (top["name"], kind, top["modified"] or "recently")
    reply = "I found %s in your Drive." % os.path.splitext(top["name"])[0]
    srcs = [(r["name"], vc.DRIVE_LABEL.get(r["mime"], "File") + " \u00b7 " + (r["modified"] or ""), r["url"]) for r in res[1:]]
    return {"kind": "answer", "title": "In your Drive" if len(res) > 1 else "Found it", "text": text, "reply": reply, "live": True,
            "sources": srcs or None, "sources_title": "Also possible", "buttons": [("Open in Drive", "open:" + top["url"])]}


# ================================================================== 4. inbox digest, search, replies, actions ==
_DIGEST = re.compile(r"\b(?:summari[sz]e|sum up|catch me up on|what'?s in|go through|anything (?:important )?in|check|read|brief me on)\b.*\b(?:inbox|e-?mails?|mail|unread)\b"
                     r"|\bwho needs (?:a )?repl|\bwhich e-?mails? need|\bany(?:thing|one)?\s+(?:needs|waiting for)\s+(?:a )?repl", re.I)
_REPLY = re.compile(r"^(?:please\s+)?(?:can you\s+)?reply\s+(?:to\s+)?(.+?)(?:\s+(?:saying|and say|with|that|telling (?:him|her|them)|and tell (?:him|her|them)|and (?:ask|tell))\s+(.+))?[.?!]*$", re.I)
_SEARCH = re.compile(r"\b(?:find|search|look for|look up|show|get|pull up|did)\b.*\b(?:e-?mails?|messages?|mail)\b|\bwhat did .{1,40}\b(?:e-?mail|send|write|say)\b|\bany e-?mails? (?:from|about)\b"
                     r"|\bwhen did .{1,40}\b(?:e-?mail|write|message)\b|\bdid .{1,40}\b(?:e-?mail|reply|respond|get back)\b", re.I)
_ACTION = re.compile(r"^(?:please\s+)?(?:can you\s+)?(mark|archive|clean up|clear)\b(.*)$", re.I)
_EDIT = re.compile(r"^(?:please\s+)?(?:can you\s+)?(?:make (?:it|that|the (?:reply|draft|email)) |change (?:it|that|the (?:reply|draft|email)) to |rewrite (?:it|that|the (?:reply|draft|email))\s*|"
                   r"(?:add|also say|also mention|mention|include) |remove |take out |say |tell (?:him|her|them) |shorten|lengthen|(?:more|less) (?:formal|friendly|casual|polite|direct))", re.I)
TONES = ("short", "shorter", "brief", "formal", "friendly", "casual", "polite", "firm", "direct", "warm", "longer", "detailed")
LAST = {"rows": [], "t": 0.0, "kind": ""}          # the emails just shown (digest or search): what 'them' / 'the first one' means
CURRENT = [None, 0.0]                                # the reply draft on screen: can be changed by voice


def digest_trigger(q):
    return bool(_DIGEST.search(q or ""))


def search_trigger(q):
    t = (q or "").strip()
    return bool(_SEARCH.search(t)) and not _DIGEST.search(t) and not _REPLY.match(t) and len(t.split()) <= 24


def reply_trigger(q):
    m = _REPLY.match((q or "").strip())
    if not m or len(m.group(1).split()) > 4:
        return None
    return m.group(1).strip(), (m.group(2) or "").strip()


def action_trigger(q):
    """'mark them as read', 'archive those' -> ('read'|'archive'|'unread', None) only when it refers to the emails just shown."""
    m = _ACTION.match((q or "").strip().rstrip(".!"))
    if not m:
        return None
    rest = m.group(2).lower()
    if not re.search(r"\b(?:them|those|these|that|it|all of them|the (?:first|second|third|last|newsletters?))\b|\bemails?\b", rest):
        return None
    verb = m.group(1).lower()
    if verb == "mark":
        if "unread" in rest:
            return ("unread", rest)
        return ("read", rest) if "read" in rest else None
    return ("archive", rest)


def edit_trigger(q):
    return bool(CURRENT[0] and time.time() - CURRENT[1] < 900 and CURRENT[0].get("done") in (None, "") and _EDIT.match((q or "").strip()))


def _which(rest, rows):
    """Which of the shown emails does the sentence mean? first/second/third/last, newsletters (bulk), or all of them."""
    ords = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "last": -1}
    for w_, i in ords.items():
        if re.search(r"\b%s\b" % w_, rest):
            return [rows[i]] if rows and -len(rows) <= i < len(rows) else []
    if "newsletter" in rest:
        return [r for r in rows if r.get("bulk")]
    return list(rows)


def _body_text(msg):
    """Readable text of a message: the text/plain part (or tags stripped from html), without the quoted earlier thread."""
    best, html = "", ""
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            raw = part.get_payload(decode=True) or b""
            txt = raw.decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:
            continue
        if ctype == "text/plain" and not best:
            best = txt
        elif ctype == "text/html" and not html:
            html = re.sub(r"(?is)<(?:script|style).*?</(?:script|style)>", " ", txt)
            html = re.sub(r"<br\s*/?>|</p>|</div>", "\n", html)
            html = re.sub(r"<[^>]+>", " ", html)
    txt = best or html
    txt = re.split(r"\n\s*(?:On .{5,80} wrote:|-{2,}\s*Original Message|From:\s.+\nSent:)", txt)[0]
    txt = re.sub(r"\n>.*", "", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _open_inbox(readonly=True):
    import vo_connect
    aid = "gmail" if vo_connect.connected("gmail") else "imap"
    f = vo_connect.get(aid)["fields"]
    m = vo_connect._imap(f, aid)
    m.select("INBOX", readonly=readonly)
    return vo_connect, aid, f, m


def _fetch_rows(m, uids, aid, vc, with_body=True, bulk_only=False):
    """UIDs -> rows with sender, address, subject, when, a short text, and whether it looks like bulk mail."""
    rows = []
    for uid in uids:
        spec = "(BODY.PEEK[]<0.40000>%s)" % (" X-GM-LABELS" if aid == "gmail" else "")
        data = m.uid("FETCH", uid, spec)[1]
        head = next((p for p in data if isinstance(p, tuple)), None)
        if not head:
            continue
        msg = email.message_from_bytes(head[1])
        lm = re.search(rb"X-GM-LABELS \(([^)]*)\)", head[0])
        score, bulk = vc._score(msg, lm.group(1).decode("utf-8", "replace") if lm else "")
        name, addr = email.utils.parseaddr(vc._dh(msg.get("From")))
        try:
            ts = email.utils.parsedate_to_datetime(msg.get("Date")).timestamp()
            when = time.strftime("%a %d %b", time.localtime(ts))
        except Exception:
            ts, when = 0, ""
        rows.append({"uid": uid.decode() if isinstance(uid, bytes) else str(uid), "from": (name or addr)[:40], "addr": addr, "subject": (vc._dh(msg.get("Subject")) or "(no subject)")[:90],
                     "when": when, "ts": ts, "score": score, "bulk": bulk, "text": _body_text(msg)[:700] if with_body else ""})
    return rows


def inbox_digest(n=6):
    """The important unread emails with their first lines. -> (rows, unread count, newsletters skipped)"""
    vc, aid, f, m = _open_inbox()
    try:
        unseen = m.uid("SEARCH", None, "UNSEEN")[1][0].split()
        pool = unseen[-30:]
        if not pool:
            return [], 0, 0
        rows = _fetch_rows(m, pool, aid, vc, with_body=False)
        good = [r for r in rows if r["score"] >= 1 and not r["bulk"]]
        good.sort(key=lambda r: (r["score"], r["ts"]), reverse=True)
        good = good[:n]
        for r in good:
            data = m.uid("FETCH", r["uid"], "(BODY.PEEK[]<0.40000>)")[1]
            raw = next((p[1] for p in data if isinstance(p, tuple)), b"")
            r["text"] = _body_text(email.message_from_bytes(raw))[:700]
        skipped = [r for r in rows if r["bulk"]]
        LAST.update(rows=good + skipped, t=time.time(), kind="digest")
        return good, len(unseen), len(skipped)
    finally:
        try:
            m.logout()
        except Exception:
            pass


def _json_obj(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        return None


def digest_card(llm):
    rows, unseen, skipped = inbox_digest()
    if not rows:
        t = "You have %d unread, but they look like newsletters and notifications." % unseen if unseen else "Your inbox is clear: no unread email."
        return {"kind": "email", "action": "inbox", "title": "Gmail", "inbox": [], "unread": unseen, "skipped": skipped, "reply": t, "live": True}
    ctx = "\n\n".join("%d. From %s (%s). Subject: %s\n%s" % (i + 1, r["from"], r["when"], r["subject"], r["text"]) for i, r in enumerate(rows))
    system = ("You brief a busy person on their important unread emails, for a voice assistant. Today is %s. Reply with JSON only: "
              '{"spoken": "one or two short sentences: how many need a reply and the most urgent one with any deadline", '
              '"items": [{"i": 1, "tag": "reply" or "fyi", "note": "what they want, max 7 words, with the deadline if given"}]}. '
              "One item per email, in the same order. Use only what the emails say." % time.strftime("%A %d %B"))
    d = _json_obj(llm("Emails:\n\n" + ctx, system=system, tokens=2500)) or {}
    notes = {int(i.get("i", 0)): i for i in d.get("items", []) if isinstance(i, dict) and str(i.get("i", "")).isdigit()}
    out = []
    for k, r in enumerate(rows, 1):
        it = notes.get(k, {})
        out.append({"who": r["from"], "sub": r["subject"], "when": r["when"], "tag": it.get("tag") if it.get("tag") in ("reply", "fyi") else "",
                    "note": re.sub(r"[*#`]+", "", str(it.get("note", ""))).strip()[:80] or r["subject"]})
    out.sort(key=lambda r: 0 if r["tag"] == "reply" else 1)
    need = sum(1 for r in out if r["tag"] == "reply")
    spoken = re.sub(r"[*#`]+", "", str(d.get("spoken", ""))).strip() or ("You have %d important unread emails, %d need a reply." % (len(out), need))
    return {"kind": "email", "action": "inbox", "title": "Gmail", "rows": out, "inbox": [], "unread": unseen, "skipped": skipped, "reply": spoken, "live": True}


# ---- search ----
def _gmail_query(question, claude_complete):
    """Turn a natural question into a Gmail search string, e.g. 'from:school newer_than:7d'."""
    out = claude_complete(
        "Turn the user's request into ONE Gmail search query using Gmail operators (from:, to:, subject:, newer_than:7d, older_than:, after:YYYY/MM/DD, is:unread, has:attachment, label:). "
        "Use plain keywords for topics. Today is %s. Output ONLY the query, nothing else." % time.strftime("%Y/%m/%d"), question[:300])
    q = re.sub(r"[\r\n\"`]+", " ", out or "").strip()
    return q[:160]


def email_search(question, llm, claude_complete):
    vc, aid, f, m = _open_inbox()
    try:
        if aid == "gmail" and claude_complete:
            query = _gmail_query(question, claude_complete)
            query = query.encode("ascii", "ignore").decode()
            res = m.uid("SEARCH", "X-GM-RAW", '"%s"' % query)
        else:
            words = re.findall(r"[A-Za-z0-9@._-]{3,}", question)
            key = next((w for w in words if w.lower() not in ("find", "search", "email", "emails", "show", "from", "about", "the", "did", "what")), "")
            res = m.uid("SEARCH", None, "TEXT", '"%s"' % key) if key else m.uid("SEARCH", None, "ALL")
            query = key
        uids = (res[1][0] or b"").split()[-5:][::-1]
        if not uids:
            t = "I couldn't find any email matching that."
            return {"kind": "answer", "title": "Email search", "text": t, "reply": t, "live": True}
        rows = _fetch_rows(m, uids, aid, vc)
        LAST.update(rows=rows, t=time.time(), kind="search")
    finally:
        try:
            m.logout()
        except Exception:
            pass
    ctx = "\n\n".join("%d. From %s <%s> on %s. Subject: %s\n%s" % (i + 1, r["from"], r["addr"], r["when"], r["subject"], r["text"]) for i, r in enumerate(rows))
    system = ("Answer the user's question about their emails using ONLY the emails below (newest first). First one or two short spoken sentences that answer directly with the sender and date. "
              "Then a blank line and one line per email: Sender, date - subject in a few words. Plain text, no markdown.")
    out = re.sub(r"[*#`]+", "", (llm("Question: %s\n\nEmails:\n\n%s" % (question, ctx), system=system, tokens=2500) or "")).strip()
    summary = out.split("\n\n")[0].strip() if out else "I found %d emails." % len(rows)
    shown = [{"who": r["from"], "sub": r["subject"], "when": r["when"], "tag": "", "note": r["subject"]} for r in rows]
    return {"kind": "email", "action": "inbox", "title": "Gmail", "rows": shown, "inbox": [], "unread": 0, "skipped": 0, "reply": summary, "live": True}


# ---- actions on the emails just shown ----
def apply_action(verb, rest):
    """Mark read / unread or archive the emails just shown. -> a spoken result."""
    if not LAST["rows"] or time.time() - LAST["t"] > 1800:
        return "Ask me to summarize your inbox or search your email first, then I know which emails you mean."
    rows = _which(rest or "", LAST["rows"])
    if not rows:
        return "I don't see which emails you mean."
    vc, aid, f, m = _open_inbox(readonly=False)
    try:
        for r in rows:
            if verb == "read":
                m.uid("STORE", r["uid"], "+FLAGS", "(\\Seen)")
            elif verb == "unread":
                m.uid("STORE", r["uid"], "-FLAGS", "(\\Seen)")
            elif verb == "archive":
                if aid != "gmail":
                    return "Archiving works with Gmail only. I can mark them read instead."
                m.uid("STORE", r["uid"], "-X-GM-LABELS", "(\\Inbox)")
    finally:
        try:
            m.logout()
        except Exception:
            pass
    n = len(rows)
    what = "email" if n == 1 else "emails"
    if verb == "archive":
        return "Archived %d %s. They're still in All Mail if you need them." % (n, what)
    return "Marked %d %s as %s." % (n, what, verb)


# ---- replies ----
def find_message_from(addr, who):
    """The newest message in the inbox from that address (or name). -> (from address, name, subject, text) or None"""
    vc, aid, f, m = _open_inbox()
    try:
        for key in ([addr] if addr else []) + ([who] if who else []):
            ids = m.uid("SEARCH", None, "FROM", '"%s"' % key.replace('"', ""))[1][0].split()
            if ids:
                row = _fetch_rows(m, ids[-1:], aid, vc)[0]
                row["text"] = _body_text(email.message_from_bytes(next((p[1] for p in m.uid("FETCH", ids[-1], "(BODY.PEEK[]<0.40000>)")[1] if isinstance(p, tuple)), b"")))[:1200]
                return row["addr"], row["from"], row["subject"], row["text"]
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return None


def split_tone(message):
    """'yes, keep it short and formal' -> ('yes', 'short and formal')."""
    m = re.search(r"[,;]?\s*(?:and\s+)?(?:keep it|make it|in a|be)\s+((?:very\s+)?(?:%s)(?:\s*(?:and|,)\s*(?:%s))*)\s*(?:tone|way|style)?\s*$" % ("|".join(TONES), "|".join(TONES)), message or "", re.I)
    if m:
        return (message[:m.start()].strip(), m.group(1).strip())
    return (message or "", "")


def write_reply(llm, original, instruction, sender_name, my_name, tone=""):
    """A reply body in the user's voice. -> body text."""
    first = (sender_name or "").split()[0] if sender_name else ""
    system = ("You write short email replies for the user. Write ONLY the body of a reply to the message below, %s. "
              "Do what the user's instruction says and use no facts that are not in the instruction or the original message. Answer any question the sender asked if the instruction covers it. "
              "No placeholders, no subject line. Start with %s and end with 'Best,' then %s."
              % (("tone: " + tone) if tone else "2 to 4 sentences, friendly and natural", ("'Hi %s,'" % first) if first else "a greeting", my_name or "no name"))
    prompt = "Original message:\n%s\n\nWhat the user wants to say: %s" % (original, instruction or "a polite, helpful reply")
    body = (llm(prompt, system=system, tokens=2500) or "").strip()
    return re.sub(r"\[[^\]]*\]", "", re.sub(r"^\**Subject:.*\n+", "", body, flags=re.I)).strip()


def edit_draft(card, instruction, llm):
    """Change the draft on screen by voice ('make it shorter', 'add that I'll be late'). Updates the card in place."""
    draft = card.get("draft", "")
    system = ("You edit an email draft. Apply the user's instruction to the draft and output ONLY the full new body, keeping the greeting and sign-off. "
              "Do not add facts the user did not give. No subject line, no commentary.")
    new = (llm("Draft:\n%s\n\nInstruction: %s" % (draft, instruction), system=system, tokens=2000) or "").strip()
    new = re.sub(r"^\**Subject:.*\n+", "", re.sub(r"^```\w*\n?|```$", "", new), flags=re.I).strip()
    if not new or len(new) > 3000:
        return False
    card["draft"] = new
    card["reply"] = "I updated the draft. Press Send when you're happy with it."
    CURRENT[1] = time.time()
    return True


# ================================================================== 5. memory that learns ==
_PERSONAL = re.compile(r"\b(?:my|i'm|i am|i have|i've|i use|i own|i like|i prefer|i work|i study|i live|we have|our)\b", re.I)
_SECRET = re.compile(r"(password|passcode|api[ _-]?key|token|sk-|secret|credit card|card number|ssn|social security|\b\d{9,}\b)", re.I)
_NOTES = {"About Me", "Projects", "Gear", "Preferences"}
_LEARN_LOCK = threading.Lock()


def learn(question, answer, claude_complete):
    """After an exchange: if you stated a lasting fact about yourself, your gear or your projects, save it (your Mind notes + the short memory list)."""
    if not _PERSONAL.search(question or "") or len((question or "").split()) < 4:
        return None
    try:
        out = claude_complete(
            "You decide whether a user's message states a LASTING fact worth remembering about the user: who they are, their gear and tools, their projects, "
            "their preferences or plans. Ignore questions, one-off tasks and anything temporary. Never record passwords, keys, card or ID numbers. "
            'Reply with NONE, or with JSON only: {"note": "About Me" | "Projects" | "Gear" | "Preferences", "fact": "one plain sentence starting with The user"}.',
            "User message: %s" % (question or "")[:400])
    except Exception:
        return None
    m = re.search(r"\{.*\}", out or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    fact, note = str(d.get("fact", "")).strip(), d.get("note")
    if not fact or note not in _NOTES or len(fact) > 220 or _SECRET.search(fact):
        return None
    import vo_mind
    import vo_user
    with _LEARN_LOCK:
        with vo_user.LOCK:
            data = vo_user.load()
            low = fact.lower()
            if any(low == x.lower() or low in x.lower() for x in data["memories"]):
                return None
            data["memories"].append(fact)
            del data["memories"][:-40]
            vo_user.save(data)
        vo_mind.write_note(note, "- " + fact + " (" + time.strftime("%Y-%m-%d") + ")", folder="Memory", note="Learned from your conversations. Edit or delete anything here.")
    return fact

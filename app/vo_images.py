"""Picture search for the answer card: finds a few photos on the internet, downloads small copies and hands back local files.
Sources: Tavily (your search key, when set) then Wikimedia Commons (free, no key). Off in local-only mode."""
import vo_status
import hashlib
import json
import os
import re
import threading

import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "data", "imgcache")
UA = "VoiceNotch/1.0 (desktop voice assistant)"
MAX_BYTES = 2_500_000
_TRIGGERS = [
    re.compile(r"^(?:please\s+)?(?:can you\s+)?(?:show|find|get|search|look up|pull up|display|give)\s+(?:me\s+)?(?:some\s+|a few\s+)?(?:pictures?|photos?|images?|pics?)\s+(?:of|for|about)\s+(.+?)[.?!]*$", re.I),
    re.compile(r"^(?:search|look)\s+(?:the\s+)?(?:internet|web|online|google)\s+for\s+(?:pictures?|photos?|images?|pics?)\s+(?:of|for)\s+(.+?)[.?!]*$", re.I),
    re.compile(r"^(?:pictures?|photos?|images?|pics?)\s+of\s+(.+?)[.?!]*$", re.I),
    re.compile(r"^what\s+(?:does|do|did)\s+(?:an?\s+|the\s+)?(.+?)\s+look\s+like[.?!]*$", re.I),
    re.compile(r"^show\s+me\s+what\s+(?:an?\s+|the\s+)?(.+?)\s+looks?\s+like[.?!]*$", re.I),
]


def trigger(q):
    """The subject when the question asks for pictures, else None."""
    t = (q or "").strip()
    for rx in _TRIGGERS:
        m = rx.match(t)
        if m and len(m.group(1).split()) <= 10:
            return m.group(1).strip()
    return None


_LEAD = re.compile(r"^(?:(?:please|okay|ok|so|hey)[, ]+)*(?:can you |could you )?(?:"
                   r"what(?:'s| is| are| was| were)(?: a| an| the)?|who(?:'s| is| was)|tell me (?:about|more about)|explain(?: to me)?|describe|define|"
                   r"what do you know about|give me (?:an? )?(?:overview|summary) of)\s+(.+?)[.?!]*$", re.I)
_HOW = re.compile(r"^(?:how (?:does|do|did)|what does)\s+(?:an?\s+|the\s+)?(.+?)\s+(?:work|function|do|operate|mean)[.?!]*(?:\s+(?:in simple words|simply|like i'm \w+))?$", re.I)
_BAD = re.compile(r"\b(?:it|its|that|this|these|those|they|them|he|she|his|her|my|your|our|you|i|me|we|us|difference|differences|between|versus|vs|"
                  r"better|best|worst|cheaper|why|when|where|which|how|if|whether|time|date|weather|today|tomorrow|price|cost|"
                  r"changes?|makes?|happens?|causes?|means?|differ|compare|better|good|safe|wrong|possible|true|false|"
                  r"first|last|latest|new|old|much|many|more|less|most|least|same|other|another|something|anything|everything|nothing)\b", re.I)


def subject(q):
    """The thing a knowledge question is about (a servo motor, a harmonic drive...) when it can be pictured, else None."""
    t = (q or "").strip()
    m = _HOW.match(t) or _LEAD.match(t)
    if not m:
        return None
    s = re.sub(r"^(?:an?|the)\s+", "", m.group(1).strip(" ,"), flags=re.I)
    s = re.sub(r"\s+(?:in simple words|simply|for me|please)$", "", s, flags=re.I).strip()
    words = s.split()
    if not 1 <= len(words) <= 4 or _BAD.search(s) or re.search(r"[0-9]{2,}%|[+*/=]", s):
        return None
    return s


def claude_subject(question, answer=""):
    """Is the question about ONE specific physical thing worth showing? -> what to search pictures for (1-4 words), or None."""
    import vo_claude
    if not vo_claude.available():
        return None
    try:
        out = vo_claude.complete(
            "You help a voice assistant decide whether to show pictures with an answer. If the question is about ONE specific physical thing "
            "(a product, part, machine, tool, animal, place, person or landmark) that a photo would help to show, reply with 1 to 4 words to search "
            "pictures for, including the brand or model if there is one (for example: MG90S servo). If it is about an idea, an opinion between "
            "several things, maths, weather, time, advice or anything a photo would not help, reply NONE.",
            "Question: %s\nAnswer: %s" % (question[:240], (answer or "")[:240]), max_tokens=20).strip().strip(".\"'")
    except Exception:
        return None
    if not out or re.search(r"\bNONE\b", out, re.I) or len(out.split()) > 5 or "\n" in out:
        return None
    return out


def _key(name):
    try:
        with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _tavily(query, n):
    key = _key("tavily_key.txt")
    if not key:
        return []
    body = json.dumps({"query": query, "max_results": 3, "search_depth": "basic", "include_images": True}).encode("utf-8")
    req = urllib.request.Request("https://api.tavily.com/search", data=body,
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + key, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read().decode("utf-8"))
    out = []
    for it in d.get("images", []):
        u = it.get("url") if isinstance(it, dict) else it
        if u and not re.search(r"\.(?:svg|gif|webp)(?:\?|$)", u, re.I):
            out.append(u)
    return out[:n * 2]


def _commons(query, n):
    qs = urllib.parse.urlencode({"action": "query", "generator": "search", "gsrnamespace": 6, "gsrsearch": query, "gsrlimit": n * 3,
                                 "prop": "imageinfo", "iiprop": "url|mime", "iiurlwidth": 520, "format": "json"})
    req = urllib.request.Request("https://commons.wikimedia.org/w/api.php?" + qs, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read().decode("utf-8"))
    out = []
    for p in sorted((d.get("query", {}).get("pages", {})).values(), key=lambda p: p.get("index", 0)):
        info = (p.get("imageinfo") or [{}])[0]
        if info.get("mime") in ("image/jpeg", "image/png") and info.get("thumburl"):
            out.append(info["thumburl"])
    return out[:n * 2]


def _fetch(url):
    """Download one picture (checked to really be a JPEG or PNG) into the cache. -> path or None."""
    try:
        os.makedirs(CACHE, exist_ok=True)
        path = os.path.join(CACHE, hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + ".img")
        if os.path.isfile(path):
            return path
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/jpeg,image/png"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or len(data) < 3000:
            return None
        if not (data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG")):
            return None
        with open(path, "wb") as f:
            f.write(data)
        return path
    except Exception:
        return None


def _tidy(keep=60):
    try:
        files = sorted((os.path.join(CACHE, f) for f in os.listdir(CACHE)), key=os.path.getmtime)
        for f in files[:-keep]:
            os.remove(f)
    except OSError:
        pass


def _pick(query, paths, n):
    """Claude looks at a numbered sheet of the candidates and names the ones that really show `query`. -> the chosen paths (may be empty)."""
    import base64
    import vo_cards
    import vo_claude
    sheet = os.path.join(CACHE, "_sheet%d.png" % threading.get_ident())      # two searches may run at once
    vo_cards.contact_sheet(paths, sheet)
    with open(sheet, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    try:
        os.remove(sheet)
    except OSError:
        pass
    ask = ("The picture is a sheet of numbered candidate photos. Which of them clearly and correctly show: %s? "
           "Only count a picture that is really that thing (not a different object, not a logo, not mostly text, not a screenshot of a web page). "
           "Reply with only the numbers of the best %d, best first, separated by commas. If fewer are correct, list only those. If none are correct, reply NONE." % (query, n))
    out = vo_claude.see("You check candidate pictures for a voice assistant. Be strict.", ask, b64, max_tokens=40)
    if re.search(r"\bNONE\b", out, re.I) and not re.search(r"\d", out):
        return []
    picked = []
    for d in re.findall(r"\d+", out):
        i = int(d) - 1
        if 0 <= i < len(paths) and paths[i] not in picked:
            picked.append(paths[i])
    return picked[:n]


@vo_status.doing("Finding pictures")
def find(query, n=4, verify=True, strict=False):
    """-> up to n local picture paths that really show `query`. Candidates come from your search and Wikimedia Commons, then Claude picks the
    correct ones. If Claude can't check (offline, local only) the result is empty when strict, otherwise the first candidates."""
    import vo_claude
    lists, err = [], None
    for src in (_tavily, _commons):
        try:
            lists.append(src(query, max(n, 4)))
        except Exception as exc:
            lists.append([])
            err = exc
    urls = []
    for i in range(max(len(x) for x in lists) if lists else 0):          # alternate between the sources so both are represented
        for x in lists:
            if i < len(x) and x[i] not in urls:
                urls.append(x[i])
    if not urls and err:
        raise err
    with ThreadPoolExecutor(max_workers=8) as ex:
        got = [p for p in ex.map(_fetch, urls[:10]) if p]
    seen, cand = set(), []
    for p in got:
        sig = os.path.getsize(p)
        if p not in seen and sig not in seen:
            seen.add(p)
            seen.add(sig)
            cand.append(p)
    cand = cand[:8]
    _tidy()
    if not cand:
        return []
    if verify and vo_claude.available():
        try:
            return _pick(query, cand, n)
        except Exception:
            pass
    return [] if strict else cand[:n]

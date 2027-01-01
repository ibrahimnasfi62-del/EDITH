"""Web search for questions the local AI can't know (prices, news, "google it"). Free options, each with your own key in the data folder:
  tavily_key.txt  - Tavily: 1,000 free searches every month, no credit card.
  serper_key.txt  - Serper: real Google results (and Google Shopping prices), 2,500 free searches once, no credit card.
  brave_key.txt   - Brave (needs a card on file).  google_search_key.txt + google_search_cx.txt - Google's own API (closed to new customers).
Without any key only Wikipedia and DuckDuckGo's official instant-answer API are used, which cover facts but not prices.
Nothing here scrapes a search page."""
import vo_status
import json
import os
import re
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = "VoiceNotch/1.0 (desktop voice assistant)"


def _key(name):
    try:
        with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _get(url, headers=None, timeout=12):
    h = {"User-Agent": UA}
    h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(url, body, headers, timeout=15):
    h = {"User-Agent": UA, "Content-Type": "application/json"}
    h.update(headers)
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def engine():
    """Which search is available: 'tavily', 'serper', 'brave', 'google' or 'basic' (facts only)."""
    for name, files in (("tavily", ("tavily_key.txt",)), ("serper", ("serper_key.txt",)), ("brave", ("brave_key.txt",)),
                        ("google", ("google_search_key.txt", "google_search_cx.txt"))):
        if all(_key(f) for f in files):
            return name
    return "basic"


def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


LAST = {"answer": ""}


@vo_status.doing("Searching web")
def search(q, n=5, sites=None):
    """-> list of {title, url, snippet}; sites: only look on these"""
    eng = engine()
    if sites and eng != "tavily":
        q += " site:" + sites[0]
    out = []
    LAST["answer"] = ""
    if eng == "tavily":
        d = _post("https://api.tavily.com/search", {"query": q, "max_results": n, "search_depth": "basic", "include_answer": "basic", **({"include_domains": sites} if sites else {})},
                  {"Authorization": "Bearer " + _key("tavily_key.txt")})
        LAST["answer"] = _clean(d.get("answer"))                      # Tavily writes a short answer itself, which saves a slow local-AI step
        for it in d.get("results", [])[:n]:
            out.append({"title": _clean(it.get("title")), "url": it.get("url", ""), "snippet": _clean(it.get("content"))[:450]})
    elif eng == "serper":
        hdr = {"X-API-KEY": _key("serper_key.txt")}
        if re.search(r"\b(?:price|cost|how much|buy|cheap|deal)", q, re.I):          # Google Shopping gives real prices
            try:
                d = _post("https://google.serper.dev/shopping", {"q": q, "num": n}, hdr)
                for it in d.get("shopping", [])[:n]:
                    out.append({"title": _clean(it.get("title")), "url": it.get("link", ""),
                                "snippet": "%s at %s. %s" % (it.get("price", ""), it.get("source", ""), (" Rating %s." % it["rating"]) if it.get("rating") else "")})
            except Exception:
                pass
        d = _post("https://google.serper.dev/search", {"q": q, "num": n}, hdr)
        box = d.get("answerBox") or {}
        if box:
            out.insert(0, {"title": _clean(box.get("title") or "Answer"), "url": box.get("link", ""),
                           "snippet": _clean(box.get("answer") or box.get("snippet") or "")})
        for it in d.get("organic", [])[:n]:
            out.append({"title": _clean(it.get("title")), "url": it.get("link", ""), "snippet": _clean(it.get("snippet"))})
    elif eng == "google":
        d = _get("https://www.googleapis.com/customsearch/v1?key=%s&cx=%s&num=%d&q=%s" % (
            urllib.parse.quote(_key("google_search_key.txt")), urllib.parse.quote(_key("google_search_cx.txt")), n, urllib.parse.quote(q)))
        for it in d.get("items", [])[:n]:
            snip = it.get("snippet", "")
            pm = (it.get("pagemap") or {}).get("offer") or []          # many shop pages publish a price like this
            if pm and pm[0].get("price"):
                snip += " Price: %s %s." % (pm[0].get("price"), pm[0].get("pricecurrency", ""))
            out.append({"title": _clean(it.get("title")), "url": it.get("link", ""), "snippet": _clean(snip)})
    elif eng == "brave":
        d = _get("https://api.search.brave.com/res/v1/web/search?count=%d&q=%s" % (n, urllib.parse.quote(q)),
                 {"X-Subscription-Token": _key("brave_key.txt"), "Accept": "application/json"})
        for it in (d.get("web") or {}).get("results", [])[:n]:
            out.append({"title": _clean(it.get("title")), "url": it.get("url", ""), "snippet": _clean(it.get("description"))})
    else:
        try:
            d = _get("https://api.duckduckgo.com/?format=json&no_html=1&skip_disambig=1&q=" + urllib.parse.quote(q))
            if d.get("AbstractText"):
                out.append({"title": d.get("Heading", q), "url": d.get("AbstractURL", ""), "snippet": _clean(d["AbstractText"])})
        except Exception:
            pass
        try:
            names = re.findall(r"(?:[A-Z][\w'.-]+(?:\s+(?:of|the|de|von)?\s*[A-Z][\w'.-]+)*)", q)   # "Eiffel Tower" out of "height of the Eiffel Tower"
            wq = max(names, key=len) if names else q
            s = _get("https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=%d&srsearch=%s" % (n, urllib.parse.quote(wq)))
            hits = s.get("query", {}).get("search", [])[:n]
            try:                                                           # the intro text of the best matches says far more than the search snippet
                titles = "|".join(h["title"] for h in hits[:3])
                x = _get("https://en.wikipedia.org/w/api.php?action=query&prop=extracts&exintro=1&explaintext=1&exchars=2200&format=json&titles=" + urllib.parse.quote(titles))
                intro = {p_["title"]: p_.get("extract", "") for p_ in x.get("query", {}).get("pages", {}).values()}
            except Exception:
                intro = {}
            for it in hits:
                if intro.get(it["title"]):
                    it = dict(it, snippet=intro[it["title"]])
                out.append({"title": it["title"], "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(it["title"].replace(" ", "_")),
                            "snippet": _clean(it.get("snippet"))})
        except Exception:
            pass
    return out


def _domain(u):
    m = re.match(r"https?://(?:www\.)?([^/]+)", u or "")
    return m.group(1) if m else ""


CAPACITY = re.compile(r"\b(?:how (?:much|many)\s+(?:weight|load|force|power|torque|thrust|current|pressure|voltage)|how (?:heavy|fast|far|high|long|hot|cold|strong)\b.*\b(?:can|could|will|does|is)|(?:lift|move|carry|pull|push|hold|support|drive|handle|withstand|spin)\b)", re.I)


_TORQUE = re.compile(r"(\d+(?:\.\d+)?)\s*(n\s*[·.\-\*]?\s*m\b|nm\b|mn\s*[·.\-]?\s*m\b|n\s*[·.\-]?\s*cm\b|kg\s*[·.\-\*]?\s*cm\b|kgf\s*[·.\-]?\s*cm\b|oz\s*[·.\-]?\s*in\b|g\s*[·.\-]?\s*cm\b)", re.I)
_TO_NM = (("mn", 0.001), ("n cm", 0.01), ("ncm", 0.01), ("kgf", 0.0980665), ("kg", 0.0980665), ("oz", 0.00706155), ("g", 0.0000980665), ("n", 1.0))


def _motor_estimate(res):
    """Read torque figures (holding / rated) from the results, convert to N·m, and work out the weight on a 2 cm pulley."""
    vals = []
    for r in res:
        txt = r.get("title", "") + " " + r.get("snippet", "")
        for m in _TORQUE.finditer(txt):
            unit = re.sub(r"[^a-z]", "", m.group(2).lower().replace("kgf", "kg"))
            num = float(m.group(1))
            if unit.startswith("mnm"):
                nm = num * 0.001
            elif unit == "ncm":
                nm = num * 0.01
            elif unit in ("kgcm",):
                nm = num * 0.0980665
            elif unit == "gcm":
                nm = num * 0.0000980665
            elif unit == "ozin":
                nm = num * 0.00706155
            else:
                nm = num
            if 0.005 <= nm <= 60:                                 # a believable motor torque; ignores stray numbers
                vals.append((nm, _domain(r["url"])))
    if not vals:
        return None
    vals.sort()
    nm, src = vals[len(vals) // 2]
    lo, hi = vals[0][0], vals[-1][0]
    kg = nm / (0.02 * 9.81)
    rng = "" if hi - lo < 0.05 * hi else " (figures found range from %.2f to %.2f N·m depending on the model)" % (lo, hi)
    text = ("Typical rated holding torque: about %.2f N·m%s. On a 2 cm radius pulley that lifts roughly %.1f kg (%.2f / (0.02 x 9.81)). "
            "It's an estimate: gearing, friction and the power supply change the real limit, so check the exact model's datasheet." % (nm, rng, kg, nm))
    return {"kind": "answer", "title": "Web", "text": "%s (%s)" % (text, src), "reply": text, "source": src}


def answer(q, llm, ask=None, calc=None):
    """Search, then let the local AI write a short answer from the results. Returns an answer card.
    q is what to search for; ask is what you actually asked (defaults to q). Capacity questions get the rating plus a simple worked calculation."""
    eng = engine()
    ask = ask or q
    calc = bool(CAPACITY.search(ask)) if calc is None else calc
    res = search(q, 4)
    if not res:
        text = "I couldn't find anything for that."
        if eng == "basic":
            text += " For prices and news, add a free Tavily or Serper search key in the data folder (see Search Setup.md)."
        return {"kind": "answer", "title": "Web", "text": text, "reply": "I couldn't find anything for that."}
    if LAST["answer"] and not calc:
        text = LAST["answer"]
        sents = re.split(r"(?<=[.!?])\s+", text)                     # a card and a spoken reply want two short sentences, not a paragraph
        text = " ".join(sents[:2]) if len(" ".join(sents[:2])) <= 330 else sents[0]
        return {"kind": "answer", "title": "Web", "text": "%s (%s)" % (text, _domain(res[0]["url"])), "reply": text, "source": _domain(res[0]["url"])}
    ctx = "\n".join("%d. %s (%s): %s" % (i + 1, r["title"], _domain(r["url"]), r["snippet"]) for i, r in enumerate(res))
    if calc and re.search(r"\bmotors?\b|\bservo\b|\bstepper\b", ask + " " + q, re.I):
        quick = _motor_estimate(res)                            # the numbers are read and the sum is done in code: fast and no invented figures
        if quick:
            return quick
    if calc:
        if LAST["answer"]:
            ctx = "Summary: " + LAST["answer"] + "\n" + ctx
        system = ("Answer using ONLY the numbers in the web search results below. Sentence 1: the rated figure that matters (for a motor: holding or rated torque in N·m, for a lifter: its rated load), exactly as the results say, with the model it belongs to. "
                  "Sentence 2: if asked how much it can lift, move, pull or carry, one worked calculation: weight in kg = torque / (radius in metres x 9.81), using an assumed radius such as a 2 cm shaft or pulley, shown in one line. "
                  "Never use radial or axial force limits as a lifting figure. Sentence 3: it is only an estimate because gearing, friction and the supply change the real limit. "
                  "Three sentences, one paragraph, no lists. If the results don't give a rating, say you couldn't find it instead of guessing.\n\nSearch results:\n" + ctx)
        text = llm(ask, system=system, tokens=3500) or "I couldn't find a clear answer."
        src = _domain(res[0]["url"])
        return {"kind": "answer", "title": "Web", "text": "%s (%s)" % (text, src) if src else text, "reply": text, "source": src}
    system = ("Answer the question using ONLY the web search results below, in one or two short sentences. "
              "Quote prices and numbers exactly as the results give them and name the site. If the results don't say, say you couldn't find it. "
              "No preamble.\n\nSearch results:\n" + ctx)
    text = llm(q, system=system, tokens=3500) or "I couldn't find a clear answer."
    src = _domain(res[0]["url"])
    return {"kind": "answer", "title": "Web", "text": "%s (%s)" % (text, src) if src else text, "reply": text, "source": src}


# ---- which questions go to the web ----
_EXPLICIT = re.compile(r"^(?:please\s+|can you\s+|could you\s+|hey\s+)*(?:google(?!\s+(?:drive|docs|sheets|slides|maps|calendar|classroom|chrome|is|was|has)\b)|search(?:\s+(?:google|the web|the internet|online))?(?:\s+for)?|look\s+up(?!\s+(?:is|was|are)\b)|look\s+online\s+for|find\s+online|search\s+up)\s+(.+?)[?.!]*$", re.I)
_PRICE = re.compile(r"\b(?:what(?:'s| is| are) the (?:price|cost) of|how much (?:is|are|does|do|would)\b.*?(?:cost|go for)?|price of|how much for)\s*(.*)", re.I)


# questions that need a real fact about a specific thing (a part, a product, a person, a record) rather than general knowledge
_SPEC = re.compile(
    r"\b(?:specs?|specifications?|datasheet|data sheet)\b"
    r"|\b(?:what(?:'s| is| are) the )?(?:max(?:imum)?|rated|rating|stall|peak|operating|nominal)\s+(?:torque|power|load|current|voltage|speed|rpm|pressure|temperature|weight|force)\b"
    r"|\bhow (?:much|many)\s+(?:weight|load|force|torque|thrust|power|current|watts?|volts?|amps?)\b.*\b(?:can|does|do|will|is|are)\b"
    r"|\bhow (?:heavy|fast|strong|powerful|tall|long|big|far)\b.*\b(?:is|are|can|does|did)\b.*\b(?:the|a|an|this|that|[A-Z0-9]{2,})\b"
    r"|\bwho (?:won|is the (?:ceo|president|prime minister|founder|owner)\b)"
    r"|\bwhen (?:did|was|is|does)\b.*\b(?:release[ds]?|come out|launch(?:ed)?|announced|founded|built)\b"
    r"|\b(?:current|latest|newest|today's|this year's)\s+(?:version|model|record|champion|winner|release)\b", re.I)


def local_only():
    try:
        with open(os.path.join(HERE, "data", "settings.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("localOnly"))
    except Exception:
        return False


_GIVEN = re.compile(r"\d(?:\.\d+)?\s*-?\s*(?:volts?|v|amps?|amp-?hours?|ah|mah|a|watts?|w|newton[- ]?(?:meters?|metres?)|n\s?m|n\u00b7m|kg|kilograms?|grams?|g|cm|"
                    r"centimet\w+|mm|millimet\w+|meters?|metres?|m|rpm|hz|ohms?|degrees?|\u00b0|percent|%|hours?|minutes?|seconds?|mph|kph|km|miles?|psi|bar)\b", re.I)


def trigger(q):
    """The search text for questions that clearly want the web, else None."""
    t = q.strip()
    if local_only():
        return None
    if re.search(r"\d\s*(?:plus|minus|times|multiplied|divided|over|x|\+|\*|/|×|÷|-|to the power)\s*\d", t, re.I):
        return None                                    # arithmetic belongs to the built-in calculator, not the web
    m = _EXPLICIT.match(t)
    if m:
        return m.group(1).strip()
    if len(_GIVEN.findall(t)) >= 2 and not re.search(r"\b(?:price|cost|buy|cheap|deal|review|where can)\b", t, re.I):
        return None                                    # the user gave their own numbers: that is a calculation, not a lookup
    l = t.lower()
    if re.search(r"\b(?:this|that|these|those)\s+(?:\w+\s+)?(?:motor|part|chip|board|sensor|machine|engine|pump|device|thing|one)\b", l):
        return None                                    # "this motor" with nothing drawn: there is nothing to look up (draw it with Ctrl+Alt + wheel)
    if re.search(r"\bstock|\bshares?\b|\bcrypto|\bbitcoin\b", l):
        return None
    if _SPEC.search(l) and engine() != "basic":
        return t.rstrip("?.! ")
    if re.search(r"\b(?:price|cost)s? of\b|\bhow much (?:is|are|does|do)\b|\blatest news\b|\bnews (?:about|on)\b", l) and engine() != "basic":
        return t.rstrip("?.! ")
    return None

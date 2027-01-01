"""Agent mode: ask a question, a local model (Ollama, qwen3:4b) picks a tool, the bar shows an answer card.

Live data:   weather (Open-Meteo) and places (OpenStreetMap Nominatim). Only the city / place name is sent.
Sample data: shopping, Gmail, Calendar, Slack, Jira (no accounts are connected; every such card says so).
"""
import contextlib
import vo_status
import math
import os
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import vo_gfx as gfx
import vo_lang
import vo_local
import vo_cards as cards

OLLAMA = "http://127.0.0.1:11434/api/chat"
MODEL = vo_local.model()                  # free mode's model, chosen at setup
UA = "VoiceNotch/1.0 (local desktop app)"

SYSTEM = ("You are the EDITH agent on the user's laptop. If the question is about weather, a place or directions, "
          "a stock price, shopping for a product, email, the calendar, Slack or Jira, call the matching tool. "
          "Otherwise answer directly in at most two short sentences, with no preamble and no reasoning. Never invent live data.")


def _tool(name, desc, props, req):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req}}}


S = {"type": "string"}
TOOLS = [
    _tool("calculate", "Do an exact calculation by running a few lines of Python (math only). Use it for ANY multi-step or engineering maths: torque, power, "
          "gear ratios, battery life, unit conversions, speeds, times. Write the code so it prints each result on its own line as 'label = value unit'.",
          {"code": S}, ["code"]),
    _tool("research", "Research a topic on the web from several sources and answer with a source list. Use when the user asks to research, investigate or dig into something.",
          {"topic": S}, ["topic"]),
    _tool("inbox_digest", "Summarise the user's important unread emails and say which need a reply", {}, []),
    _tool("email_search", "Find or answer a question about the user's emails, e.g. what did the school send last week, did Sam reply, find the invoice email",
          {"question": S}, ["question"]),
    _tool("email_reply", "Draft a reply to the latest email from a person (the user approves and sends it)", {"who": S, "message": S}, ["who"]),
    _tool("image_search", "Find pictures or photos of something on the internet and show them to the user", {"query": S}, ["query"]),
    _tool("get_weather", "Current weather and forecast for a city, for today or a day up to a week ahead", {"city": S, "day": {"type": "integer", "description": "0 = now/today, 1 = tomorrow, 2 = the day after, up to 7"}}, ["city"]),
    _tool("travel", "Travel time and distance to a place by car, bus, bike and on foot", {"dest": S, "origin": S}, ["dest"]),
    _tool("find_place", "Find a place, address or business on a map", {"query": S}, ["query"]),
    _tool("get_stock", "Stock price for a company or ticker", {"symbol": S}, ["symbol"]),
    _tool("shop", "Search for a product to buy", {"query": S}, ["query"]),
    _tool("email", "Read the inbox or draft an email reply", {"action": {"type": "string", "enum": ["inbox", "draft"]},
          "to": S, "subject": S}, ["action"]),
    _tool("calendar", "Show today's events or create an event", {"action": {"type": "string", "enum": ["today", "create"]},
          "title": S, "when": S}, ["action"]),
    _tool("slack", "Show recent Slack messages or draft a message", {"action": {"type": "string", "enum": ["recent", "post"]},
          "channel": S, "text": S}, ["action"]),
    _tool("jira", "List Jira issues or create an issue", {"action": {"type": "string", "enum": ["list", "create"]},
          "title": S}, ["action"]),
]

WCODE = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog", 51: "Drizzle", 53: "Drizzle",
         55: "Drizzle", 61: "Rain", 63: "Rain", 65: "Heavy rain", 71: "Snow", 73: "Snow", 75: "Heavy snow", 80: "Showers",
         81: "Showers", 82: "Heavy showers", 95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm"}


def _get(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _day_number(v):
    """Claude may send 1, "1", "tomorrow" or "today": always return a whole number of days ahead (0-7)."""
    if isinstance(v, (int, float)):
        return max(0, min(7, int(v)))
    s = str(v or "").strip().lower()
    words = {"today": 0, "now": 0, "tonight": 0, "tomorrow": 1, "day after tomorrow": 2, "the day after": 2}
    if s in words:
        return words[s]
    m = re.search(r"\d+", s)
    return max(0, min(7, int(m.group()))) if m else 0


def t_weather(city, day=0):
    g = _get("https://geocoding-api.open-meteo.com/v1/search?count=1&name=" + urllib.parse.quote(city))
    if not g.get("results"):
        return {"kind": "error", "title": "No weather found", "text": "I couldn't find a place called %s." % city}
    p = g["results"][0]
    f = _get("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&timezone=auto&forecast_days=8"
             "&current=temperature_2m,weather_code,wind_speed_10m&hourly=temperature_2m,weather_code"
             "&daily=weather_code,temperature_2m_max,temperature_2m_min" % (p["latitude"], p["longitude"]))
    cur, hr, dl = f["current"], f["hourly"], f["daily"]
    now_h = (cur.get("time") or time.strftime("%Y-%m-%dT%H:%M"))[:13] + ":00"      # the city's own clock, not this PC's
    i0 = hr["time"].index(now_h) if now_h in hr["time"] else 0
    hours = [(hr["time"][i][11:13] + ":00", round(hr["temperature_2m"][i]), hr["weather_code"][i])
             for i in range(i0 + 1, min(i0 + 13, len(hr["time"])), 2)][:6]
    days = [(time.strftime("%a", time.strptime(dl["time"][i], "%Y-%m-%d")), round(dl["temperature_2m_min"][i]),
             round(dl["temperature_2m_max"][i]), dl["weather_code"][i]) for i in range(len(dl["time"]))]
    dall, days = days, days[:5]                                           # the card strip shows 5 days; later days are looked up on request
    if day and 0 < day < len(dall):                                      # a later day: show its forecast instead of the current weather
        dn = ("Tomorrow" if day == 1 else time.strftime("%A", time.strptime(dl["time"][day], "%Y-%m-%d")))
        hrs = [(hr["time"][i][11:13] + ":00", round(hr["temperature_2m"][i]), hr["weather_code"][i]) for i in range(len(hr["time"]))
               if hr["time"][i][:10] == dl["time"][day] and hr["time"][i][11:13] in ("06", "09", "12", "15", "18", "21")]
        lab = WCODE.get(dl["weather_code"][day], "Weather")
        return {"kind": "weather", "title": "%s, %s" % (p["name"], p.get("country_code", "")), "temp": dall[day][2], "label": lab, "night": False,
                "wind": round(cur["wind_speed_10m"]), "hi": dall[day][2], "lo": dall[day][1], "hours": hrs, "days": days, "live": True,
                "reply": "%s in %s: %s, high %d, low %d." % (dn, p["name"], lab.lower(), dall[day][2], dall[day][1])}
    label = WCODE.get(cur["weather_code"], "Weather")
    return {"kind": "weather", "title": "%s, %s" % (p["name"], p.get("country_code", "")), "temp": round(cur["temperature_2m"]),
            "label": label, "night": _night_hour(int(now_h[11:13])), "wind": round(cur["wind_speed_10m"]), "hi": days[0][2], "lo": days[0][1], "hours": hours,
            "days": days, "live": True,
            "reply": "It's %d degrees and %s in %s, with a high of %d." % (round(cur["temperature_2m"]), label.lower(), p["name"], days[0][2])}


def t_place(query):
    if re.search(r"\b(nearest|closest|near me|nearby)\b", query, re.I) or (len(query.split()) == 1 and query.islower()):
        city = default_city()
        base = re.sub(r"\b(the|nearest|closest|near me|nearby|a|an)\b", "", query, flags=re.I).strip()
        if city and base and city.lower() not in base.lower():
            query = base + " " + city
    r = _get("https://nominatim.openstreetmap.org/search?format=json&limit=1&accept-language=en&q=" + urllib.parse.quote(query))
    if not r:
        return {"kind": "error", "title": "No place found", "text": "I couldn't find %s on the map." % query}
    p = r[0]
    parts = [s.strip() for s in p["display_name"].split(",")]
    lat, lon = float(p["lat"]), float(p["lon"])
    cat = (p.get("type") or p.get("class") or "place").replace("_", " ").title()
    return {"kind": "place", "title": parts[0], "address": ", ".join(parts[1:4]), "lat": lat, "lon": lon, "category": cat,
            "tiles": cards.fetch_tiles(lat, lon), "live": True, "reply": "I found %s." % parts[0]}


def _geocode(q, near=None):
    """Find a place. With a rough position, look near you first and take the closest of the matches."""
    url = "https://nominatim.openstreetmap.org/search?format=json&limit=5&accept-language=en&q=" + urllib.parse.quote(q)
    r = None
    if near and near.get("lat") is not None:
        d = 0.6
        r = _get(url + "&bounded=1&viewbox=%f,%f,%f,%f" % (near["lon"] - d, near["lat"] + d, near["lon"] + d, near["lat"] - d))
    if not r:
        r = _get(url)
    if not r:
        return None
    if near and near.get("lat") is not None and len(r) > 1:
        r.sort(key=lambda p: (float(p["lat"]) - near["lat"]) ** 2 + (float(p["lon"]) - near["lon"]) ** 2)
    parts = [x.strip() for x in r[0]["display_name"].split(",")]
    return {"name": parts[0], "addr": ", ".join(parts[1:4]), "lat": float(r[0]["lat"]), "lon": float(r[0]["lon"]),
            "cat": (r[0].get("type") or r[0].get("class") or "place").replace("_", " ").title()}


def _fmt_dur(sec):
    m = int(round(sec / 60.0))
    if m < 1:
        return "1 min"
    if m < 60:
        return "%d min" % m
    h, mm = divmod(m, 60)
    return "%d h %02d min" % (h, mm) if mm else "%d h" % h


def _osrm(kind, a, b):
    base = {"car": "routed-car", "walk": "routed-foot", "bike": "routed-bike"}[kind]
    r = _get("https://routing.openstreetmap.de/%s/route/v1/driving/%f,%f;%f,%f?overview=full&geometries=geojson" % (base, a["lon"], a["lat"], b["lon"], b["lat"]), 15)
    rt = r["routes"][0]
    pts = [(c[1], c[0]) for c in rt["geometry"]["coordinates"]]
    if len(pts) > 400:
        st = len(pts) / 400.0
        pts = [pts[int(i * st)] for i in range(400)] + [pts[-1]]
    return rt["duration"], rt["distance"], pts


def _transitous(a, b):
    """Free public-transport routing (Transitous / MOTIS, no key). Coverage depends on the open timetable data for the area.
    -> (seconds, changes) or None when there is no timetable data / no connection."""
    u = "https://api.transitous.org/api/v1/plan?fromPlace=%f,%f&toPlace=%f,%f&numItineraries=1" % (a["lat"], a["lon"], b["lat"], b["lon"])
    req = urllib.request.Request(u, headers={"User-Agent": "EDITH/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        j = json.loads(r.read().decode("utf-8"))
    its = j.get("itineraries") or []
    if not its:
        return None
    legs = [l for l in its[0].get("legs", []) if l.get("mode") not in ("WALK", "BIKE", "CAR")]
    return float(its[0]["duration"]), max(0, len(legs) - 1)


def _transit(a, b):
    """Bus / metro: Transitous first (free). A HERE key in data/transit_key.txt is used as a second source if you have one."""
    try:
        r = _transitous(a, b)
        if r:
            return r
    except Exception:
        pass
    try:
        key = open(os.path.join(HERE, "data", "transit_key.txt"), encoding="utf-8").read().strip()
    except OSError:
        return None
    if not key:
        return None
    r = _get("https://transit.router.hereapi.com/v8/routes?origin=%f,%f&destination=%f,%f&return=travelSummary&apiKey=%s" % (
        a["lat"], a["lon"], b["lat"], b["lon"], urllib.parse.quote(key)), 15)
    rt = r["routes"][0]
    from datetime import datetime as _dt
    t0 = _dt.fromisoformat(rt["sections"][0]["departure"]["time"])
    t1 = _dt.fromisoformat(rt["sections"][-1]["arrival"]["time"])
    return (t1 - t0).total_seconds(), max(0, sum(1 for x in rt["sections"] if x.get("type") == "transit") - 1)


def _view(a, b, geo):
    """Zoom and centre that fit the start, the destination and every route on the map; plus the map tiles."""
    pts = [(a["lat"], a["lon"]), (b["lat"], b["lon"])] + [p for g in geo.values() for p in g]
    la = [p[0] for p in pts]; lo = [p[1] for p in pts]
    clat, clon = (min(la) + max(la)) / 2.0, (min(lo) + max(lo)) / 2.0
    def span(z):
        n = 2.0 ** z * 256
        px = lambda lon_: (lon_ + 180.0) / 360.0 * n
        py = lambda lat_: (1 - math.log(math.tan(math.radians(lat_)) + 1 / math.cos(math.radians(lat_))) / math.pi) / 2 * n
        return px(max(lo)) - px(min(lo)), abs(py(min(la)) - py(max(la)))
    z = 16
    while z > 9:
        w_, h_ = span(z)
        if w_ <= cards.MAPW - 90 and h_ <= cards.MAPH - 90:
            break
        z -= 1
    return {"view": (clat, clon, z), "tiles": cards.fetch_tiles(clat, clon, z, route=True)}


def t_travel(dest, origin="", dest_ll=None):
    dest = re.sub(r"^(?:the\s+)?(?:nearest|closest)\s+", "", dest.strip(), flags=re.I)
    loc = _location()
    a = _geocode(origin, loc) if origin else None
    if origin and not a:
        return {"kind": "error", "title": "No place found", "text": "I couldn't find %s on the map." % origin}
    if not a:
        if loc.get("lat") is None:
            return {"kind": "error", "title": "Where are you?", "text": "I couldn't work out where you are. Say 'from <place> to <place>'."}
        a = {"name": loc.get("city", "Your location"), "addr": "", "lat": loc["lat"], "lon": loc["lon"]}
    b = {"name": dest, "addr": "", "lat": dest_ll[0], "lon": dest_ll[1]} if dest_ll else _geocode(dest, loc)
    if not b:
        return {"kind": "error", "title": "No place found", "text": "I couldn't find %s on the map." % dest}
    rows, spoken, geo = [], [], {}
    from concurrent.futures import ThreadPoolExecutor
    modes = (("car", "Car"), ("walk", "Walk"), ("bike", "Bike"))
    with ThreadPoolExecutor(max_workers=4) as pool:                       # the four lookups are independent: ask them all at once
        jobs = [pool.submit(_osrm, kind, a, b) for kind, _l in modes]
        tjob = pool.submit(_transit, a, b)
        for (kind, label), job in zip(modes, jobs):
            try:
                sec, dist, pts = job.result()
                geo[label] = pts
                rows.append((label, _fmt_dur(sec), "%.1f km" % (dist / 1000.0)))
                spoken.append("%s %s" % (label.lower() if kind != "car" else "by car", _fmt_dur(sec)))
            except Exception:
                rows.append((label, "-", "no route"))
        try:
            tr = tjob.result()
        except Exception:
            tr = None
    if tr:
        rows.append(("Bus / transit", _fmt_dur(tr[0]), ("%d change%s" % (tr[1], "" if tr[1] == 1 else "s")) if tr[1] else "direct"))
        spoken.append("by public transport %s" % _fmt_dur(tr[0]))
    else:
        rows.append(("Bus / transit", "-", "no timetable data here"))
    reply = ("To %s: %s." % (b["name"], ", ".join(spoken))) if spoken else "I couldn't find a route to %s." % b["name"]
    return {"kind": "place", "title": b["name"], "address": "From " + (a["name"] if origin else a["name"] + " (approximate location)"),
            "lat": b["lat"], "lon": b["lon"], "category": "Travel time", "routes": rows, "live": True, "reply": reply,
            "geo": geo, "sel": "Car" if "Car" in geo else (next(iter(geo)) if geo else ""), "start": (a["lat"], a["lon"]), **_view(a, b, geo)}


def _yahoo_symbol(name):
    """A ticker for a company name or a ticker typed as is."""
    name = name.strip()
    if re.fullmatch(r"[A-Z][A-Z.\-]{0,5}", name):
        return name
    low = name.lower()
    for k, sym in TICKERS.items():
        if k in low.split():
            return sym
    try:
        r = _get("https://query1.finance.yahoo.com/v1/finance/search?newsCount=0&quotesCount=5&q=" + urllib.parse.quote(name))
        for q in r.get("quotes", []):
            if q.get("quoteType") in ("EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY") and q.get("symbol"):
                return q["symbol"]
    except Exception:
        pass
    return ""


def _human(n):
    for u, d in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= d:
            return "%.1f%s" % (n / d, u)
    return "%d" % n


def t_calculate(code, question=""):
    """Run Claude's maths in an isolated Python, then say the answer. The working (what it printed) is shown under the answer."""
    import vo_extra
    ok, out = vo_extra.run_code(code)
    if not ok:
        t = "I couldn't work that out exactly (%s)." % out
        return {"kind": "answer", "title": "Calculation", "text": t, "reply": t, "live": True}
    final = ""
    if question:
        try:
            final = re.sub(r"[*#`]+", "", _llm("Question: %s\n\nA program calculated:\n%s" % (question, out),
                                               "You are a helpful engineer speaking to the user. Give the final answer to the question in one to three short spoken sentences, "
                                               "using the calculated numbers exactly (say units clearly). Mention one assumption if it matters. Never mention a program, code or calculation tool. Plain English, no markdown.",
                                               900) or "").strip()
        except Exception:
            final = ""
    text = (final + "\n\nWorking:\n" + out) if final else out
    return {"kind": "answer", "title": "Calculation", "text": text, "reply": final or out.splitlines()[-1], "live": True}


def t_research(topic):
    import vo_extra
    import vo_web
    if vo_web.local_only():
        t = "Local only mode is on, so I can't research on the web."
        return {"kind": "answer", "title": "Research", "text": t, "reply": t, "live": True}
    if vo_web.engine() == "basic":
        t = "Research needs a web search key. Add one in the data folder (see Search Setup.md)."
        return {"kind": "answer", "title": "Research", "text": t, "reply": t, "live": True}
    return vo_extra.research(topic, _llm, vo_web._domain)


def _my_gmail(question):
    """Gmail through your Claude account, when it isn't connected directly. -> a card, or None."""
    import vo_myapps
    if not vo_myapps.on():
        return None
    return vo_myapps.answer("gmail", question, CHAT["turns"][-4:])


def t_inbox_digest():
    import vo_extra
    if not vo_connect.connected("gmail", "imap"):
        card = _my_gmail("Summarize my unread and important email from the last few days, and say which need a reply.")
        if card:
            return card
        return _not_connected(_sample["email"]("inbox", "", "", ""), "Email")
    return vo_extra.digest_card(_llm)


def t_email_search(question):
    import vo_extra
    if not vo_connect.connected("gmail", "imap"):
        card = _my_gmail(question)
        if card:
            return card
        return _not_connected(_sample["email"]("inbox", "", "", ""), "Email")
    return vo_extra.email_search(question, _llm, vo_claude.complete if vo_claude.available() else None)


def t_email_reply(who, message=""):
    import vo_extra
    if not vo_connect.connected("gmail", "imap"):
        import vo_myapps
        if vo_myapps.on():
            return vo_myapps.cant_write()
        return _not_connected(_sample["email"]("draft", who, "", ""), "Email")
    aid = "gmail" if vo_connect.connected("gmail") else "imap"
    acct = vo_connect.get(aid)["fields"]
    addr = who if "@" in who else ""
    if not addr:
        found = vo_connect.find_contact(who)
        addr = found[0][0] if found else ""
    orig = vo_extra.find_message_from(addr, "" if addr else who)
    if not orig:
        t = "I couldn't find a recent email from %s to reply to." % who
        return {"kind": "answer", "title": "Reply", "text": t, "reply": t, "live": True}
    ad, nm, subj, text = orig
    message, tone = vo_extra.split_tone(message)
    body = vo_extra.write_reply(_llm, text, message, nm or who, acct.get("name", ""), tone)
    subject = subj if subj.lower().startswith("re:") else "Re: " + (subj or "your message")
    c = _sample["email"]("draft", ad, subject, "x")
    c.update(title="Gmail" if aid == "gmail" else "Email", live=True, to=ad, to_name=nm if nm and nm != ad else "", asked=who, subject=subject[:80],
             draft=body or "Hi,\n\nThanks for your message.\n\nBest,", inbox=[], alts=[], send_email=True, is_reply=True,
             reply="Here's your reply to %s. Say 'make it shorter' or 'add that I'll be late' to change it, or tap any part, then press Send." % (nm or ad))
    vo_extra.CURRENT[0], vo_extra.CURRENT[1] = c, time.time()
    return c


def t_images(query):
    """Pictures from the internet shown in the answer card."""
    import vo_images
    import vo_web
    q = (query or "").strip()
    if not q:
        return {"kind": "answer", "title": "Pictures", "text": "Tell me what to look for, for example: show me pictures of a harmonic drive.",
                "reply": "Tell me what to look for.", "live": True}
    if vo_web.local_only():
        t = "Local only mode is on, so I can't search the internet for pictures."
        return {"kind": "answer", "title": "Pictures", "text": t, "reply": t, "live": True}
    paths = vo_images.find(q, 4)                       # candidates from the web, then Claude keeps the ones that really show it
    if not paths:
        t = "I couldn't find pictures of %s." % q
        return {"kind": "answer", "title": "Pictures", "text": t, "reply": t, "live": True}
    t = "Here are pictures of %s." % q
    return {"kind": "images", "title": "Pictures", "text": t, "images": paths, "reply": t, "live": True}


def t_stock(symbol):
    sym = _yahoo_symbol(symbol)
    if not sym:
        return {"kind": "error", "title": "No stock found", "text": "I couldn't find a stock called %s." % (symbol.strip() or "that")}
    try:
        d = _get("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1d&interval=15m" % urllib.parse.quote(sym))["chart"]["result"][0]
        m = d["meta"]
        q = d["indicators"]["quote"][0]
        closes = [x for x in q.get("close", []) if x is not None]
        opens = [x for x in q.get("open", []) if x is not None]
        price = float(m["regularMarketPrice"])
        prev = float(m.get("chartPreviousClose") or m.get("previousClose") or price)
        ch = price - prev
        cur = m.get("currency", "USD")
        name = m.get("longName") or m.get("shortName") or sym
        series = closes[-40:] if len(closes) >= 2 else [prev, price]
        hi = float(m.get("regularMarketDayHigh") or max(series))
        lo = float(m.get("regularMarketDayLow") or min(series))
        return {"kind": "stock", "title": sym, "name": name, "exchange": m.get("fullExchangeName") or m.get("exchangeName", ""),
                "price": price, "change": ch, "pct": ch / prev * 100 if prev else 0.0, "prev": prev,
                "open": float(opens[0]) if opens else prev, "high": hi, "low": lo, "volume": _human(m.get("regularMarketVolume") or 0),
                "w52h": float(m.get("fiftyTwoWeekHigh") or hi), "w52l": float(m.get("fiftyTwoWeekLow") or lo), "series": series, "live": True,
                "reply": "%s is at %.2f %s, %s %.1f percent today." % (name, price, cur, "up" if ch >= 0 else "down", abs(ch / prev * 100) if prev else 0)}
    except Exception:
        return {"kind": "error", "title": "No stock data", "text": "I couldn't get a price for %s right now." % sym}


def t_shop(query):
    import vo_web
    if not vo_web.local_only() and vo_web.engine() != "basic":          # a search key is set up: show real prices, not sample ones
        import vo_extra
        return vo_extra.shop_search(query, _llm, vo_web._domain)
    return {"kind": "shop", "title": query.title(), "items": [("Everyday pick", "$39.99", "Shop A"), ("Best value", "$24.50", "Shop B"),
            ("Top rated", "$59.00", "Shop C")], "live": False, "reply": "Here are three options for %s. Sample data." % query}


def t_email(action="inbox", to="", subject="", topic=""):
    body = ""
    if action == "draft" and topic:
        t = topic.strip().rstrip(".")
        body = "Hi %s,\n\nI'm writing about %s. Could you let me know if that works for you?\n\nThanks!" % (to or "there", t[:1].lower() + t[1:])
        subject = subject or t[:1].upper() + t[1:60]
    return _t_email_card(action, to, subject, body)


def _t_email_card(action, to, subject, body):
    return {"kind": "email", "title": "Gmail", "action": action, "live": False, "to": to or "Sarah", "subject": subject or "Re: the deck",
            "inbox": [("Sarah Lee", "Deck review tomorrow", "9:41"), ("Alex Park", "Invoice for November", "8:12"),
                      ("Team Digest", "Weekly update", "Yesterday")],
            "draft": body or "Hi %s, thanks for sending this over. I'll review it tonight and share notes first thing tomorrow." % (to or "Sarah"),
            "reply": "Here is your inbox. Sample data."}


def t_calendar(action="today", title="", when=""):
    return {"kind": "calendar", "title": "Google Calendar", "action": action, "live": False,
            "events": [("09:30", "Stand-up", "15 min"), ("12:00", "Lunch with Sarah", "1 h"), ("15:00", "Design review", "45 min")],
            "new": (title or "New event", when or "Tomorrow 10:00"), "reply": "Here is your day. Sample data."}


def t_slack(action="recent", channel="general", text=""):
    return {"kind": "slack", "title": "Slack  #" + (channel or "general").lstrip("#"), "action": action, "live": False,
            "msgs": [("Dana", "Release is on track for Friday."), ("Omar", "QA signed off on the last two fixes."),
                     ("Lin", "Can someone review my PR?")], "draft": text or "Thanks all, shipping Friday.",
            "reply": "Here are the latest messages. Sample data."}


def t_jira(action="list", title=""):
    return {"kind": "jira", "title": "Jira", "action": action, "live": False,
            "issues": [("ED-142", "Fix sync on resume", "In progress"), ("ED-138", "Onboarding copy review", "In review"),
                       ("ED-151", "Weekly report moves to Thursday", "To do")], "new": title or "New issue",
            "reply": "Here are your open issues. Sample data."}



HERE = os.path.dirname(os.path.abspath(__file__))
import vo_user
import vo_wicons
TICKERS = {"apple": "AAPL", "tesla": "TSLA", "microsoft": "MSFT", "google": "GOOGL", "alphabet": "GOOGL", "amazon": "AMZN",
           "nvidia": "NVDA", "meta": "META", "facebook": "META", "netflix": "NFLX", "intel": "INTC", "amd": "AMD",
           "disney": "DIS", "uber": "UBER", "spotify": "SPOT", "openai": "MSFT"}


def _local_only():
    try:
        import vo_web
        return vo_web.local_only()
    except Exception:
        return False


def _location():
    """Where the user roughly is (from the network address; city level). Saved in data/location.json."""
    path = os.path.join(HERE, "data", "location.json")
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("city") and d.get("lat") is not None:
            return d
    except Exception:
        d = {}
    if _local_only():
        return d if d.get("city") else {}
    try:
        j = _get("https://ipwho.is/", 6)
        if j.get("city"):
            d = {"city": j["city"], "country": j.get("country_code", ""), "lat": j.get("latitude"), "lon": j.get("longitude")}
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
    except Exception:
        pass
    return d if isinstance(d, dict) else {}


def default_city():
    return _location().get("city", "")


_CITY_RE = re.compile(r"\b(?:in|at|for|near|around)\s+([A-Za-z][A-Za-z .'\-]{1,30}?)"
                      r"(?=\s+(?:today|tomorrow|tonight|now|right now|this|next|please|like)\b|[?.!,]|$)", re.I)


_RCPT_STOP = {"an", "a", "the", "my", "me", "email", "mail", "message", "about", "that", "saying", "him", "her", "them", "everyone", "someone"}
_RCPT = re.compile(r"\b(?:e-?mail|mail|message|write|send|draft|compose|reply|respond|tell|ask|text)\b(?:\s+(?:an|a|the|new))?(?:\s+(?:e-?mail|mail|message|reply))?"
                   r"\s+(?:to|for)\s+([A-Za-z][\w'-]*(?:\s+(?-i:[A-Z][\w'-]*))?)", re.I)


_RCPT2 = re.compile(r"\b(?:e-?mail|message|text|tell|ask)\s+((?-i:[A-Z][\w'-]*)(?:\s+(?-i:[A-Z][\w'-]*))?)", re.I)


def route(q):
    """Obvious requests go straight to a tool (fast and reliable). Returns (tool, args) or None."""
    l = q.lower()
    words = set(re.findall(r"[a-z']+", l))
    if words & {"weather", "temperature", "forecast", "raining", "rain", "snowing", "sunny", "umbrella", "humid", "windy"}:
        m = _CITY_RE.search(q)
        dm = re.search(r"\btomorrow\b|\bnext (monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|\bon (monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|\bday after tomorrow\b", l)
        off = 0
        if dm:
            g = dm.group(0)
            if "after tomorrow" in g:
                off = 2
            elif g == "tomorrow":
                off = 1
            else:
                wd = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"].index(next(x for x in dm.groups() if x))
                off = (wd - time.localtime().tm_wday) % 7 or 7
        return "get_weather", {"city": m.group(1).strip() if m else "", "day": off}
    if words & {"stock", "stocks", "shares", "ticker"} or "share price" in l:
        for name, sym in TICKERS.items():
            if name in words:
                return "get_stock", {"symbol": sym}
        m = re.search(r"\b([A-Z]{2,5})\b", q)
        if m and m.group(1) not in ("USD", "THE", "AND", "FOR"):
            return "get_stock", {"symbol": m.group(1)}
        m = re.search(r"(?:stock|share)\s+price\s+(?:of|for)\s+(.+?)[?.!]*$|(?:stock|stocks|shares)\s+(?:of|for|in)\s+(.+?)[?.!]*$|^(?:what(?:'s| is)\s+)?(?:the\s+)?(.+?)\s+(?:stock|share price)[?.!]*$", q.strip(), re.I)
        nm = next((g for g in (m.groups() if m else ()) if g), "")
        nm = re.sub(r"^(?:the|a|an)\s+|\s+(?:today|now|right now|currently)$", "", nm.strip(), flags=re.I)
        return "get_stock", {"symbol": nm or "AAPL"}
    if words & {"slack"}:
        m = re.search(r"#?([a-z0-9_-]+)\s+channel|channel\s+#?([a-z0-9_-]+)", l)
        post = bool(words & {"send", "post", "write", "tell", "say"})
        tx = re.search(r"\b(?:that|saying|say|says|message)\s+(.+?)[.!]*$", q, re.I) if post else None
        return "slack", {"action": "post" if post else "recent", "channel": (m.group(1) or m.group(2)) if m else "",
                         "text": tx.group(1).strip() if tx else ""}
    if words & {"jira", "ticket", "tickets", "issue", "issues"}:
        return "jira", {"action": "create" if words & {"create", "add", "new", "file", "open"} and "my" not in words else "list",
                        "title": ""}
    if words & {"email", "emails", "gmail", "mail", "inbox"}:
        m = _RCPT.search(q) or _RCPT2.search(q)
        ad = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", q)
        tp = re.search(r"\b(?:about|regarding|saying|that|asking)\s+(.+?)[?.!]*$", q, re.I)
        draft = bool(words & {"write", "send", "draft", "compose", "reply", "respond"}) or bool(ad) or bool(m and tp)
        return "email", {"action": "draft" if draft else "inbox", "to": ad.group(0) if ad else ((m.group(1) if m.group(1).split()[0].lower() not in _RCPT_STOP else "") if m else ""), "subject": "",
                         "topic": tp.group(1).strip() if tp else ""}
    if words & {"calendar", "meeting", "meetings", "schedule", "appointment", "event", "events", "agenda"}:
        create = bool(words & {"add", "create", "book", "schedule", "set", "new"}) and "my" not in words
        m = re.search(r"\b(?:for|called|named)\s+(.+?)(?:\s+(?:at|on|tomorrow|today|next)\b|[?.!]|$)", q, re.I)
        w = re.search(r"\b(tomorrow|today|tonight|next \w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
                      r"(?:\s+at\s+\d{1,2}(?::\d\d)?\s*(?:am|pm)?)?", q, re.I)
        return "calendar", {"action": "create" if create else "today", "title": m.group(1) if m else "", "when": w.group(0) if w else ""}
    if words & {"buy", "cheapest", "shopping"} or "best price" in l or "price of" in l or \
            (re.search(r"\b(?:find|get|show|look for|looking for)\b", l) and re.search(r"\b(?:under|below|less than|cheaper than|for about)\s+\$?\d", l)):
        m = re.search(r"(?:buy|cheapest|price of|for|find me|get me|show me|look for|looking for)\s+(?:a |an |the |some )?(.+?)[?.!]*$", q, re.I)
        return "shop", {"query": re.sub(r"\s+(?:under|below|less than|cheaper than)\s+\$?\d.*$", "", (m.group(1) if m else q).strip(), flags=re.I)}
    tv = re.search(r"\bhow far\b|\b(?:how long|travel time|commute|how much time|how many minutes)\b.*?\b(?:to|from)\b|\b(?:by (?:car|bus|train|bike|foot)|drive|walk|cycle|take the bus|get) to\b.*\b(?:how long|time)\b|\bhow (?:do i|can i) get to\b|\bdirections? (?:from .+ )?to\b|\b(?:drive|walk|bike|cycle) to\b", l)
    if tv:
        mf = re.search(r"\bfrom\s+(.+?)\s+to\s+(.+?)(?:\s+(?:by|on|with|using)\s+\w+)?[?.!]*$", q, re.I)
        if mf:
            return "travel", {"dest": mf.group(2).strip(), "origin": mf.group(1).strip()}
        mh = re.search(r"\bhow (?:far|long) (?:is|is it to|does it take to get to|away is)\s+(?:the\s+)?(.+?)(?:\s+(?:by|from)\b.*)?[?.!]*$", q, re.I)
        if mh and not re.search(r"\b(?:to|from)\b", mh.group(1)):
            return "travel", {"dest": mh.group(1).strip(), "origin": ""}
        md = re.search(r"(?:\bto|\bget to|\btake to get to)\s+(?:the\s+)?(.+?)(?:\s+(?:by|from|on|with|if)\b.*)?[?.!]*$", q, re.I)
        if md:
            return "travel", {"dest": re.sub(r"^(?:get|go|travel|drive|walk) to\s+(?:the\s+)?", "", md.group(1).strip(), flags=re.I), "origin": ""}
    if re.search(r"\b(where is|where's|directions to|how do i get to|map of|nearest|closest|near me|find me a)\b", l) or \
            ("show me" in l and "map" in l):
        m = re.search(r"(?:where is|where's|directions to|how do i get to|map of|nearest|closest|find me an?|show me)\s+(?:the\s+)?(.+?)[?.!]*$", q, re.I)
        return "find_place", {"query": (m.group(1) if m else q).strip()}
    return None


def _clean(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if re.match(r"(okay|alright|so|hmm|let me|the user)\b", text, re.I) and re.search(r"\bthe user\b", text, re.I):
        # the model "thought out loud": keep only its last sentence(s) that look like an answer
        parts = re.split(r"(?<=[.!?])\s+", text)
        good = [p for p in parts if not re.search(r"\b(the user|i need to|i should|maybe|wait|hmm|function|tool)\b", p, re.I)]
        text = " ".join(good[-2:]).strip()
    return text



# ------------------------------------------------------------------ connected apps: real data when an account is connected ---
import vo_connect

_sample = {"email": t_email, "calendar": t_calendar, "slack": t_slack, "jira": t_jira}


def _fail(title, exc):
    return {"kind": "error", "title": title, "text": vo_connect._err(exc) if not isinstance(exc, RuntimeError) else str(exc)}


def _not_connected(card, app):
    card["reply"] = card.get("reply", "").replace("Sample data.", "").strip() + " %s isn't connected yet. Say: connect my %s." % (app, app.lower())
    return card


def _write_email(raw, name, who, sender):
    """Let the local AI write the email. Returns (subject, body). Falls back to a plain note if the AI gives nothing usable."""
    sign = ("Best,\n" + sender) if sender else "Best,"
    first = (who or name or "").split()[0] if (who or name) else ""
    prompt = ("Write a short email. Request: %s\n2-4 sentences, friendly and natural, only facts from the request, no placeholders.\n"
              "Reply in exactly this format:\nSubject: <short subject>\n\n<body starting with %s>") % (raw, ("Hi %s," % first) if first else "a greeting")
    subject, body = "", ""
    try:
        txt = _llm(prompt, "You write clear, friendly emails. Output only the email.", 3200)
        ms = list(re.finditer(r"^\s*\**Subject:\**\s*(.+)$", txt, re.I | re.M))
        if ms:
            m = ms[-1]
            subject = m.group(1).strip().strip("*\"' ")
            body = txt[m.end():].strip()
    except Exception:
        pass
    body = re.sub(r"\[[^\]]*\]", "", body).strip()
    body = re.sub(r"^((?:hi|hello|hey|dear)\b[^\n]*,)[ \t]*\n(?!\n)", r"\1\n\n", body, flags=re.I)
    if not body:
        t = re.sub(r"^.*?\b(?:about|saying|that|asking|regarding)\s+", "", raw, flags=re.I).strip().rstrip(".?!")
        body = "%s\n\n%s." % (("Hi %s," % first) if first else "Hi,", t[:1].upper() + t[1:])
        subject = subject or t[:60]
    if sender and sender.lower() not in body.lower():
        body = re.sub(r"(?:\n+(?:best|thanks|regards|cheers|sincerely)[^\n]*)+\s*$", "", body, flags=re.I).rstrip() + "\n\n" + sign
    return subject[:80] or "Quick note", body


def t_email(action="inbox", to="", subject="", topic="", raw=""):
    if not vo_connect.connected("gmail", "imap"):
        import vo_myapps
        if vo_myapps.on():
            if action == "draft":
                return vo_myapps.cant_write()
            return _my_gmail(raw or "Show my latest emails and say which need a reply.")
        return _not_connected(_sample["email"](action, to, subject, topic), "Email")
    try:
        aid = "gmail" if vo_connect.connected("gmail") else "imap"
        acct = vo_connect.get(aid)["fields"]
        title = "Gmail" if aid == "gmail" else "Email"
        if action == "draft":
            addr, shown, alts = "", to, []
            if "@" in (to or ""):
                addr, shown = to, to
            elif to:
                found = vo_connect.find_contact(to)
                if found:
                    addr, shown = found[0][0], (found[0][1] or to)
                    alts = [a for a, _n in found[1:3]]
            subj, body = _write_email(raw or topic or ("an email to " + (to or "someone")), (to or "").split("@")[0] if to else "", shown if shown != addr else "", acct.get("name", ""))
            c = _sample["email"]("draft", addr or to, subj, "x")
            c.update(title=title, live=True, to=addr, to_name=shown if addr and shown != addr else "", asked=to, subject=subj, draft=body, inbox=[],
                     alts=alts, send_email=True)
            if not addr:
                c["reply"] = ("I couldn't find an email address for %s. Tap the To field and type it, then press Send." % to) if to else \
                             "Here's a draft. Tap the To field to add who it's for."
            else:
                c["reply"] = "Here's your draft to %s. Say 'make it shorter' or 'add that...' to change it, or tap any part, then press Send." % (shown or addr)
            import vo_extra
            vo_extra.CURRENT[0], vo_extra.CURRENT[1] = c, time.time()
            return c
        rows, unseen, skipped, _aid = vo_connect.email_inbox(3, True)
        c = _sample["email"]("inbox")
        if rows:
            msg = "You have %d unread. The important ones: %s." % (unseen, "; ".join("%s about %s" % (r[0], r[1]) for r in rows))
        elif unseen:
            msg = "You have %d unread, but nothing important." % unseen
        else:
            msg = "No unread email."
        if skipped and unseen:
            msg += " I skipped %d promotions and newsletters." % skipped
        c.update(title=title, live=True, inbox=rows, skipped=skipped, unread=unseen, reply=msg)
        return c
    except Exception as exc:
        return _fail("Couldn't read your email", exc)


def t_calendar(action="today", title="", when=""):
    if not vo_connect.connected("gcal") or action == "create":
        c = _sample["calendar"](action, title, when)
        if action == "create" and vo_connect.connected("gcal"):
            c["reply"] = "I can read your calendar but not add events yet (adding needs Google sign-in). Sample card only."
        elif not vo_connect.connected("gcal"):
            _not_connected(c, "Google Calendar")
        return c
    try:
        off = 1 if "tomorrow" in (when or "").lower() else 0
        rows, n, d = vo_connect.calendar_day(off)
        c = _sample["calendar"]("today")
        label = "tomorrow" if off else "today"
        c.update(live=True, events=rows, reply=("You have %d event%s %s. " % (n, "" if n == 1 else "s", label) if n else "Nothing on your calendar %s." % label) +
                 ("First is %s at %s." % (rows[0][1], rows[0][0]) if n and rows[0][0] != "All day" else ""))
        return c
    except Exception as exc:
        return _fail("Couldn't read your calendar", exc)


_DISCORD_ASK = re.compile(r"^\W*(?:(?:hey|ok|okay|so)[,\s]+)?(?:(?:can|could|will) you\s+|please\s+)?(?:(?:post|send|say|tell|write|message|announce)\b|(?:on |in |to )?discord\b[,:])"
                          , re.I)


def discord_trigger(q):
    """What to post if you asked to post on Discord, "" if you asked without saying what, None if this isn't that."""
    q = (q or "").strip()
    if not re.search(r"\bdiscord\b", q, re.I) or not _DISCORD_ASK.match(q):
        return None
    place = r"(?:the\s+|my\s+|our\s+)?discord(?:\s+(?:channel|server|chat|group))?"
    for pat in (r"\b(?:that|saying|says)\s+(.+)$",                                            # ... that I'm late
                r"\b(?:post|send|say|write|announce)\s+(.+?)\s+(?:to|on|in)\s+" + place + r"\W*$",   # post I'm late on Discord
                r"\bdiscord(?:\s+(?:channel|server|chat|group))?\s*[,:]?\s+(.+)$"):               # post on Discord: I'm late
        m = re.search(pat, q, re.I | re.S)
        if m:
            t = m.group(1).strip().strip('"').strip()
            t = re.sub(r"\s+(?:to|on|in)\s+" + place + r"\W*$", "", t, flags=re.I)
            if t and not re.fullmatch(r"(?:a\s+)?message\W*", t, re.I):
                return t[0].upper() + t[1:]
    return ""


def t_discord(text):
    c = {"kind": "discord", "title": "Discord", "action": "post", "live": True, "draft": text or "(say what to post)",
         "reply": "Here is the message. Press Send to post it to Discord."}
    if not vo_connect.connected("discord"):
        c["live"] = False
        return _not_connected(c, "Discord")
    c["send_discord"] = {"text": text}
    return c


def t_slack(action="recent", channel="", text=""):
    if not vo_connect.connected("slack"):
        return _not_connected(_sample["slack"](action, channel or "general", text), "Slack")
    try:
        if action == "post":
            ch = (channel or (vo_connect.get("slack")["fields"].get("channel") or "general")).lstrip("#")
            c = _sample["slack"]("post", ch, text)
            c.update(live=True, msgs=[], draft=text or "(say what to post)", reply="Here is the message. Confirm to post it to #%s." % ch)
            c["send_slack"] = {"channel": ch, "text": text}
            return c
        rows, ch = vo_connect.slack_recent(channel or None)
        c = _sample["slack"]("recent", ch)
        c.update(live=True, msgs=rows, reply=("Latest in #%s: %s said %s" % (ch, rows[0][0], rows[0][1][:80])) if rows else "No messages in #%s." % ch)
        return c
    except Exception as exc:
        return _fail("Slack didn't work", exc)


def t_jira(action="list", title=""):
    if vo_connect.connected("jira") and action != "create":
        try:
            rows = vo_connect.jira_issues()
            c = _sample["jira"]("list")
            c.update(live=True, issues=rows, reply=("You have %d open issue%s. Top: %s." % (len(rows), "" if len(rows) == 1 else "s", rows[0][1])) if rows else "You have no open Jira issues.")
            return c
        except Exception as exc:
            return _fail("Jira didn't work", exc)
    if vo_connect.connected("github") and action != "create":
        try:
            rows = vo_connect.github_issues()
            c = _sample["jira"]("list")
            c.update(title="GitHub", live=True, issues=[(a, b, k) for a, b, k in rows],
                     reply=("You have %d open item%s on GitHub. Top: %s." % (len(rows), "" if len(rows) == 1 else "s", rows[0][1])) if rows else "Nothing assigned to you on GitHub.")
            return c
        except Exception as exc:
            return _fail("GitHub didn't work", exc)
    c = _sample["jira"](action, title)
    if action != "create":
        _not_connected(c, "Jira")
    return c


RUN = {"travel": lambda a: t_travel(a.get("dest", ""), a.get("origin", "")),
       "get_weather": lambda a: t_weather(a.get("city", ""), _day_number(a.get("day"))), "find_place": lambda a: t_place(a.get("query", "")), "calculate": lambda a: t_calculate(a.get("code", "")),
       "research": lambda a: t_research(a.get("topic", "")), "inbox_digest": lambda a: t_inbox_digest(), "email_search": lambda a: t_email_search(a.get("question", "")),
       "email_reply": lambda a: t_email_reply(a.get("who", ""), a.get("message", "")), "image_search": lambda a: t_images(a.get("query", "")),
       "get_stock": lambda a: t_stock(a.get("symbol", "")), "shop": lambda a: t_shop(a.get("query", "")),
       "email": lambda a: t_email(a.get("action", "inbox"), a.get("to", ""), a.get("subject", ""), a.get("topic", ""), a.get("raw", "")),
       "calendar": lambda a: t_calendar(a.get("action", "today"), a.get("title", ""), a.get("when", "")),
       "slack": lambda a: t_slack(a.get("action", "recent"), a.get("channel", ""), a.get("text", "")),
       "jira": lambda a: t_jira(a.get("action", "list"), a.get("title", ""))}



# ------------------------------------------------------------------ local tools (no account needed) ---
import ast
import operator
import subprocess
import threading
import webbrowser
from datetime import datetime

NOTIFY = [None]          # the bar sets this: NOTIFY[0](text) shows a message on the bar
_LNKS = {}


def _start_menu_app(name):
    """Path of the Start Menu shortcut whose name matches what you said, or None."""
    if not _LNKS:
        for base in (os.path.join(os.environ.get("ProgramData", ""), r"Microsoft\Windows\Start Menu\Programs"),
                     os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs")):
            for root, _d, files in os.walk(base):
                for f in files:
                    if f.lower().endswith(".lnk"):
                        _LNKS.setdefault(f[:-4].lower(), os.path.join(root, f))
        _LNKS["_"] = ""
    name = name.lower().strip()
    if name in _LNKS and name != "_":
        return _LNKS[name]
    hits = [k for k in _LNKS if k != "_" and (k.startswith(name + " ") or k == name) and len(name) >= 3]
    return _LNKS[hits[0]] if len(hits) == 1 else None


APPS = {"chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "notepad": "notepad", "calculator": "calc",
        "paint": "mspaint", "word": "winword", "excel": "excel", "powerpoint": "powerpnt", "outlook": "outlook",
        "spotify": "spotify", "settings": "ms-settings:", "file explorer": "explorer", "explorer": "explorer",
        "terminal": "wt", "command prompt": "cmd", "task manager": "taskmgr", "teams": "msteams:", "slack": "slack",
        "vs code": "code", "vscode": "code", "visual studio code": "code", "discord": "discord", "snipping tool": "snippingtool"}
SITES = {"youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
         "github": "https://github.com", "twitter": "https://x.com", "reddit": "https://www.reddit.com",
         "netflix": "https://www.netflix.com", "amazon": "https://www.amazon.com", "maps": "https://maps.google.com",
         "chatgpt": "https://chatgpt.com", "facebook": "https://www.facebook.com", "linkedin": "https://www.linkedin.com"}
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.Mod: operator.mod}


def _calc(node):
    if isinstance(node, ast.Expression):
        return _calc(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = _calc(node.left), _calc(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 100:
            raise ValueError("too big")
        return _OPS[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_calc(node.operand))
    raise ValueError("not maths")


def _num(v):
    return ("%.6g" % v) if isinstance(v, float) else str(v)


def _say(title, text):
    return {"kind": "answer", "title": title, "text": text, "reply": text}


def _minutes(q):
    m = re.search(r"(\d+(?:\.\d+)?|an?|one|two|three|five|ten|fifteen|twenty|thirty)\s*(second|sec|minute|min|hour|hr)s?", q, re.I)
    if not m:
        return None
    words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30}
    n = float(words.get(m.group(1).lower(), m.group(1)) if not m.group(1).replace(".", "").isdigit() else m.group(1))
    unit = m.group(2).lower()
    return n * (1 / 60.0 if unit.startswith("sec") else 60 if unit.startswith("h") else 1)


_MINDW = r"(?:my|your|the)\s+(?:mind|brain|vault|obsidian(?:\s+vault)?)"


def _mind_command(q):
    """Notes for the AI's own mind (the Obsidian-style vault): add, create, have the AI write one, or search them."""
    import vo_mind
    t = re.sub(r"^(?:please\s+|can you\s+|could you\s+|hey\s+)+", "", q.strip(), flags=re.I)
    mentions = re.search(_MINDW, t, re.I)
    m = re.match(r"(?:add|save|put|write|store|log|record)\s+(?:this\s+|that\s+|it\s+)?(?:to|in|into|on)\s+" + _MINDW + r"\s*[:,\-]?\s*(.+)", t, re.I) or \
        re.match(r"(?:teach yourself|learn|tell your mind|remember in your mind)\s+that\s*[:,\-]?\s*(.+)", t, re.I)
    if m:
        vo_mind.add_note(m.group(1))
        return _say("Added to my mind", "Saved to my mind: " + m.group(1).strip().rstrip(".") + ".")
    m = None
    if True:
        m = re.match(r"(?:create|make|start|add|write)\s+(?:a\s+|an\s+)?(?:new\s+)?note\s+(?:called|named|titled)\s+(.+?)\s*(?:[:\-]|,|\bwith\b|\bsaying\b|\bthat says\b)\s*(.+?)(?:\s+(?:in|into|to)\s+" + _MINDW + r")?[.!]*$", t, re.I)
        if m:
            path, new = vo_mind.write_note(m.group(1), m.group(2))
            name = os.path.splitext(os.path.basename(path))[0]
            return _say("Note saved", ("Created the note %s in my mind." if new else "Added to the note %s in my mind.") % name)
    if mentions:
        m = re.match(r"(?:write|make|create|draft|research)\s+(?:me\s+)?(?:a\s+)?(?:short\s+)?note\s+(?:about|on)\s+(.+?)(?:\s+(?:in|into|to|for)\s+" + _MINDW + r")?[.!?]*$", t, re.I) or \
            re.match(r"(?:learn|study|research)\s+(?:about\s+)?(.+?)\s+(?:and\s+)?(?:save|add|put|write)\s+(?:it\s+|that\s+)?(?:to|in|into)\s+" + _MINDW + r"[.!?]*$", t, re.I)
        if m:
            topic = m.group(1).strip().rstrip(".")
            known = vo_mind.context(topic, 3, 900)
            body = _llm("Topic: " + topic,
                        "You write short, accurate study notes in Markdown for an engineer's second brain. Output only the note body: 6 to 12 lines, each starting with '- ', "
                        "with key facts, formulas, typical values and units. No title, no preamble, no code fences." +
                        (" Existing notes to stay consistent with:\n" + known if known else ""), 3600)
            body = "\n".join(re.sub(r"^#+\s*", "", ln) for ln in body.splitlines() if ln.strip() and not ln.strip().startswith("```"))
            if len(body) < 40:
                return _say("Couldn't write the note", "I couldn't write a note about " + topic + ". Try again.")
            path, new = vo_mind.write_note(topic, body, note="Written by the AI on %s. Check before relying on it." % time.strftime("%Y-%m-%d"))
            name = os.path.splitext(os.path.basename(path))[0]
            return _say("Note written", "I wrote a note called %s and saved it in my mind." % name)
        m = re.match(r"(?:search|look through|look in|find)\s+(?:in\s+)?" + _MINDW + r"\s+(?:for|about)\s+(.+?)[?.!]*$", t, re.I) or \
            re.match(r"what(?:'s| is| do you have)\s+in\s+" + _MINDW + r"\s+(?:about|on)\s+(.+?)[?.!]*$", t, re.I)
        if m:
            hits = vo_mind.search(m.group(1), 3)
            if not hits:
                return _say("My mind", "Nothing about " + m.group(1) + " in my mind yet.")
            names = []
            for _, c in hits:
                if c["title"] not in names:
                    names.append(c["title"])
            return _say("My mind", "Notes about %s: %s. %s" % (m.group(1), ", ".join(names), hits[0][1]["text"].split("\n")[0][:160].lstrip("- ")))
    return None


_LEAD = r"^(?:(?:please|hey|ok(?:ay)?|and|now|edith|can you|could you|will you)[,]?\s+)*"


def local(q):
    """Things the laptop can do by itself. Returns a card or None."""
    l = q.lower().strip().rstrip("?.! ")
    now = datetime.now()
    import vo_bench
    bench = vo_bench.local(q)                    # to-do list, resistors, screw threads: instant and offline
    if bench:
        return bench
    mine = vo_user.handle(q, _say)
    if mine:
        return mine
    mind = _mind_command(q)
    if mind:
        return mind
    try:
        import vo_tools
        r = vo_tools.world_time(q) or vo_tools.prayer(q, _location()) or vo_tools.convert(q)
        if r:
            return _say(r[0], r[1])
    except Exception:
        pass
    lo = re.search(r"\b(?:turn|switch|set|go)\s+(on|off)\s+(?:the\s+)?local[- ]only(?:\s+mode)?\b|\blocal[- ]only(?:\s+mode)?\s+(on|off)\b", l)
    if lo:                                                             # one switch for everything that would leave this PC
        on = (lo.group(1) or lo.group(2)) == "on"
        path = os.path.join(HERE, "data", "settings.json")
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
        cfg["localOnly"] = on
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        return _say("Local only " + ("on" if on else "off"),
                    "Local only is on. I won't search the web, use cloud AI or look up your location." if on else "Local only is off. Web search and lookups are allowed again.")
    try:
        import vo_web
        wq = vo_web.trigger(q)
        if wq:
            return vo_web.answer(wq, _llm)
    except Exception as exc:
        if isinstance(exc, (OSError, ValueError)) or "URLError" in type(exc).__name__:
            pass                                                           # offline or the service is down: the local AI answers instead
        else:
            return {"kind": "error", "title": "Search didn't work", "text": "%s: %s" % (type(exc).__name__, str(exc)[:80])}
    l_t = re.sub(r"^(?:please\s+|can you\s+|could you\s+|hey\s+)+", "", l)
    tm = re.match(r"(?:set|start|make|create|begin|run|put on)\s+(?:me\s+)?(?:a\s+|an\s+)?timer\s+(?:for\s+|of\s+)?(.+)", l_t) or \
        re.match(r"(?:set|start|make|create|begin|run)\s+(?:me\s+)?(?:a\s+|an\s+)?((?:\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty-five|forty|sixty|ninety)\s*(?:-\s*)?(?:seconds?|secs?|minutes?|mins?|hours?|hrs?))\s+timer$", l_t) or \
        re.match(r"timer\s+(?:for\s+)?(\d.+)", l_t)
    if tm:
        secs = vo_user.duration_seconds(tm.group(1))
        if secs:
            secs = max(1, int(round(secs)))
            lab = tm.group(1).strip()
            name = re.sub(r"(second|sec|minute|min|hour|hr)s\b", r"\1", lab)             # "10 minute timer", not "10 minutes timer"
            r = vo_user.add_timer((name[0].upper() + name[1:] + " timer")[:40], secs)
            return {"kind": "timer", "variant": 3, "id": r["id"], "label": r["text"], "total": float(secs), "end": r["due"],
                    "live": True, "dock_only": True, "reply": "Timer set for %s." % lab}
    if re.match(_LEAD + r"(?:(?:what(?:'s| is) the (?:current )?time|what time is it|tell me the time|current time)(?:\s+(?:right now|now|here|please|today))*)$", l):
        return _say("Time", now.strftime("It's %I:%M %p.").replace(" 0", " ").replace("It's 0", "It's "))
    if re.match(_LEAD + r"(?:(?:what(?:'s| is) (?:the |today's )?(?:date|day)(?: is it)?|what day is (?:it|today)|(?:what(?:'s| is) )?today's date)(?:\s+(?:today|right now|now|please))*)$", l):
        return _say("Date", now.strftime("It's %A, %B ") + str(now.day) + now.strftime(", %Y."))
    m = re.search(r"(?:set|start)\s+(?:a\s+)?timer\s+(?:for\s+)?(.+)|remind me\s+(?:to\s+)?(.+)", l)
    if m and re.search(r"remind me\s+(?:what|about|of|who|where|how|which)\b", l):
        m = None                                   # "remind me what I asked about Japan" is a question for the AI
    if m:
        mins = _minutes(l)
        what = "Timer" if m.group(1) else re.sub(r"\s*(?:in|after)\s+\S+\s+\S+\s*$", "", m.group(2)).strip() or "Reminder"
        if mins:
            secs = max(1, int(mins * 60))
            label = ("%g minute%s" % (mins, "" if mins == 1 else "s")) if mins >= 1 else "%d seconds" % secs
            msg = "Time's up" if what == "Timer" else "Reminder: " + what
            threading.Timer(secs, lambda: NOTIFY[0] and NOTIFY[0](msg[:40])).start()
            return _say("Timer set" if what == "Timer" else "Reminder set", ("Timer set for %s." % label) if what == "Timer"
                        else "I'll remind you to %s in %s." % (what, label))
    m = re.match(_LEAD + r"(?:(?:take|make|write|add)\s+a\s+note(?!\s+(?:to|for)\s+(?:my|the|our)\b)[:,]?\s*(?:that\s+)?(.+)|note(?:\s+that\b|[:,])\s*(.+))", q.strip(), re.I)
    if m:
        text = (m.group(1) or m.group(2)).strip()
        folder = os.path.join(os.path.expanduser("~"), "Documents", "EDITH Notes")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "Notes.txt"), "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (now.strftime("%Y-%m-%d %H:%M"), text))
        return _say("Note saved", "Saved to Documents\\EDITH Notes\\Notes.txt: " + text)
    m = re.match(r"(?:what(?:'s| is)|calculate|compute|how much is)\s+([\d\s.+\-*/x×÷^%()]+|[\d\s.]+(?:plus|minus|times|multiplied by|divided by|over|to the power of)[\d\s.plusminutimesdvdbyorwf]*)$", l)
    if m:
        expr = m.group(1)
        for a, b in (("multiplied by", "*"), ("times", "*"), ("divided by", "/"), ("over", "/"), ("plus", "+"),
                     ("minus", "-"), ("to the power of", "**"), ("x", "*"), ("×", "*"), ("÷", "/"), ("^", "**")):
            expr = expr.replace(a, b)
        try:
            return _say("Answer", "%s = %s" % (m.group(1).strip(), _num(_calc(ast.parse(expr.strip(), mode="eval")))))
        except Exception:
            pass
    m = re.match(r"(?:search(?: the web| google)?(?: for)?|google(?!\s+(?:drive|docs|sheets|slides|maps|calendar|classroom|chrome|is|was|has)\b)|look up(?!\s+(?:is|was|are)\b))\s+(.+)", q, re.I)
    if m:
        webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(m.group(1).strip()))
        return _say("Searching the web", "Opened a web search for: " + m.group(1).strip())
    m = re.match(r"(?:open|launch|start|go to)\s+(?:the\s+)?(?:app\s+)?(.+)", l)
    if m:
        name = m.group(1).replace(" app", "").replace(" website", "").strip()
        if name in SITES:
            webbrowser.open(SITES[name])
            return _say("Opening " + name.title(), "Opened " + name.title() + " in your browser.")
        if re.match(r"^[a-z0-9-]+(\.[a-z]{2,})+(/\S*)?$", name):
            webbrowser.open("https://" + name)
            return _say("Opening website", "Opened " + name + ".")
        exe = APPS.get(name)
        if exe is None:                                           # only programs that really have a Start Menu shortcut, never a typed-in command
            lnk = _start_menu_app(name)
            if lnk:
                try:
                    os.startfile(lnk)
                    return _say("Opening " + name.title(), "Opening " + name.title() + ".")
                except Exception:
                    return None
        if exe:
            try:
                subprocess.Popen(["cmd", "/c", "start", "", exe], creationflags=0x08000000)
                return _say("Opening " + name.title(), "Opening " + name.title() + ".")
            except Exception:
                pass
    return None


def _error_card(exc):
    """A plain-words error card; a lost internet connection gets its own clear message instead of the raw error text."""
    import socket
    inner = getattr(exc, "reason", exc)
    if isinstance(exc, (urllib.error.URLError, socket.gaierror, socket.timeout, TimeoutError, ConnectionError)) or isinstance(inner, (socket.gaierror, socket.timeout, OSError)) and "11001" in str(exc):
        msg = "No internet connection right now. I can still answer from my own knowledge, but weather, maps, stocks, search and email need the internet."
        return {"kind": "error", "title": "You're offline", "text": msg, "reply": "I can't reach the internet right now."}
    return {"kind": "error", "title": "That didn't work", "text": "%s: %s" % (type(exc).__name__, str(exc)[:80])}


import vo_claude
import vo_daily

_CLAUDE_WARNED = [""]
WEB_TOOL = {"name": "web_search", "description": "Search the web for current or specific facts: news, prices, specs of a product or part, sports results, "
            "anything that may have changed recently or that you are not sure about", "input_schema": {"type": "object", "properties": {"query": S}, "required": ["query"]}}


_PIC_LINE = re.compile(r"(?:^|\n)\s*P(?:IC?)?$|(?:^|\n)\s*PIC:.*", re.S)      # Claude's own last line saying what to show a photo of, also while it is still being written


class _Sentencer:
    """Collects streamed text and hands each finished sentence to the voice straight away."""

    def __init__(self, cb):
        self.cb, self.buf, self.said = cb, "", False

    def feed(self, piece):
        self.buf += piece
        while True:
            m = re.search(r"(?<=[.!?])\s+", self.buf)
            if not m:
                return
            sent, self.buf = self.buf[:m.start()], self.buf[m.end():]
            self._say(sent)

    def _say(self, sent):
        sent = _PIC_LINE.sub("", re.sub(r"[*#`_]+", "", sent)).strip()
        if sent and self.cb:
            self.cb(sent)
            STREAMED[0] = True

    def flush(self):
        self._say(self.buf)
        self.buf = ""


LOG = [None]       # the bar sets this to its log function


def _claude_note_failure(exc=None):
    import traceback
    why = vo_claude.LAST_ERROR[0] or (type(exc).__name__ if exc else "unavailable")
    try:
        if LOG[0]:
            LOG[0]("claude failed: %s | %s" % (why, (traceback.format_exc().strip().splitlines() or [""])[-1][:200]))
    except Exception:
        pass
    if _CLAUDE_WARNED[0] != why:
        _CLAUDE_WARNED[0] = why
        try:
            if NOTIFY[0]:
                NOTIFY[0]("Claude: %s - using local AI" % why[:38])
        except Exception:
            pass


def _claude_system(question):
    """The persona for Claude: who it is, what it can do, today's date and where you are, plus your profile and any relevant notes."""
    now = datetime.now()
    s = ("You are EDITH, a voice assistant on the user's Windows laptop. You can open and read the files on it and open its apps, so never say you can't: "
         "if asked for something you weren't given, tell them to say 'open' and the file's name. The user speaks to you and speech recognition may mishear words, "
         "so work out what they most likely meant. Your answer is read aloud: reply in one to three short spoken sentences, plain English, "
         "no markdown, no lists, no emojis. Be direct and genuinely helpful; answer the question that was asked. If a request is truly ambiguous, "
         "ask one short clarifying question. The earlier turns are from today's chat and may be about different things: use them only when the new message refers to them. Use the tools for weather, travel times and maps, stocks, shopping, email, calendar, Slack and Jira, "
         "image_search when they want to see pictures of something, calculate for ANY multi-step or engineering maths (never do arithmetic in your head), "
         "research when they ask you to research something, inbox_digest for their email summary and email_reply to draft a reply, "
         "and use web_search for anything current or specific that you are not sure of. Never invent live data. You remember the conversation so far. "
         "Only when the question is about ONE specific physical thing that a photo would help to show (a product, part, machine, tool, animal, place or landmark), add a last line "
         "of its own after the answer: PIC: and 1 to 4 words to find a photo of it with, including the brand or model. It is not read aloud. For ideas, advice, maths, chat and everything else leave that line out. "
         "Today is %s, %s." % (now.strftime("%A %d %B %Y"), now.strftime("%I:%M %p").lstrip("0")))
    try:
        city = default_city()
        if city:
            s += " The user is near %s." % city
    except Exception:
        pass
    s += vo_lang.reply_rule()
    try:
        prof = vo_user.profile_prompt()
        if prof:
            s += " " + prof
    except Exception:
        pass
    try:
        import vo_mind
        notes = vo_mind.context(question)
        if notes and (_content_words(question) & _content_words(notes)):
            s += " Reference notes of your own, to use only if they help with this question:\n" + notes
    except Exception:
        pass
    return s


NO_REDIRECT = threading.local()      # set while running a command Claude picked: it may not pick again


def claude_ask(question):
    """Claude answers (streamed to the voice) or picks a tool. Raises if Claude can't be used, so the caller can fall back to the local AI."""
    msgs = _history_messages(CHAT["turns"]) + [{"role": "user", "content": question}]
    cb = SPEAK_CB[0]
    system = _claude_system(question)
    import vo_skills
    own = [] if getattr(NO_REDIRECT, "on", False) else [vo_skills.TOOL]
    if own:
        system += (" First work out what they actually want done. If it needs a feature of this laptop (to-dos, timers, files, apps, big screens, "
                   "and so on), use the edith tool instead of explaining how or saying you can't.")
    if vo_claude.mode() == "cli":                           # the subscription route has no tool calling: tools are asked for in one line of text
        lines = []
        for t in vo_claude.to_anthropic_tools(TOOLS) + [WEB_TOOL] + own:
            props = ", ".join("%s%s" % (k, " (%s)" % "/".join(v["enum"]) if v.get("enum") else "") for k, v in t["input_schema"]["properties"].items())
            lines.append("- %s(%s): %s" % (t["name"], props, t["description"]))
        system += ("\n\nTools you can use. To use one, reply with ONLY this single line and nothing else: TOOL {\"name\": \"<tool>\", \"input\": {<arguments>}}\n" + "\n".join(lines))
    sent = _Sentencer(cb)
    head, hush = [""], [False]                               # hold back the first few characters so a TOOL line is never read out loud
    live, acc = LIVE_CB[0], [""]

    def show(piece):                                         # the same text goes to the card on screen as it is written
        if live:
            acc[0] += piece
            live(_PIC_LINE.sub("", re.sub(r"[*#`_]+", "", acc[0])).strip())

    def on_text(piece):
        if hush[0]:                                          # the rest of a TOOL line: not for the voice or the card
            return
        if head[0] is None:
            sent.feed(piece)
            show(piece)
            return
        head[0] += piece
        if len(head[0]) >= 5 or " " in head[0]:
            first, head[0] = head[0], None
            if first.lstrip().startswith("TOOL"):
                hush[0] = True
            else:
                sent.feed(first)
                show(first)
    text, tool = vo_claude.stream(system, msgs, max_tokens=500, on_text=on_text if (cb or live) else None,
                                  tools=vo_claude.to_anthropic_tools(TOOLS) + [WEB_TOOL] + own)
    if not tool and text.lstrip().startswith("TOOL"):
        try:
            tool = json.loads(text.lstrip()[4:].strip().splitlines()[0])
            text = ""
        except (ValueError, IndexError):
            tool = None
    if (cb or live) and not tool:
        if head[0]:
            sent.feed(head[0])
            show(head[0])
        sent.flush()
    if tool:
        name, args = tool.get("name"), tool.get("input") or {}
        if name == "edith":
            command = " ".join(str(args.get("command") or "").split())[:500]
            if not command or not own:
                raise ValueError("no command to run")
            return {"kind": "redirect", "command": command}
        if name == "web_search":
            import vo_web
            try:
                return vo_web.answer(args.get("query") or question, _llm, ask=question)
            except Exception as exc:
                return _error_card(exc)
        if name == "calculate":
            try:
                return t_calculate(args.get("code", ""), question)
            except Exception as exc:
                return _error_card(exc)
        if name in RUN:
            _LAST["tool"], _LAST["args"] = name, args
            if name == "email":
                args = dict(args, raw=question)
            try:
                return _run_tool(name, args)
            except Exception as exc:                                # the tool failed (no internet, bad place...), not Claude
                return _error_card(exc)
    pic = re.search(r"(?:^|\n)\s*PIC:\s*([^\n]+)", text)
    text = _PIC_LINE.sub("", text).strip()
    if not text:
        raise ValueError("empty answer")
    return {"kind": "answer", "title": "Answer", "text": text, "reply": text, "pic": pic.group(1).strip(" .\"'")[:60] if pic else ""}


def _history_messages(turns):
    """Today's chat as messages: the newest turns that fit the budget, oldest first."""
    keep, used = [], 0
    for q, a in reversed(list(turns or [])):
        used += len(q) + min(len(a), 1500)
        if used > CHAT_BUDGET and keep:
            break
        keep.append((q, a))
    out = []
    for q, a in reversed(keep):
        out.append({"role": "user", "content": q})
        out.append({"role": "assistant", "content": a[:1500]})
    return out


class _PerRequest:
    """A one-item list whose value belongs to the thread that set it, so two requests running at once don't cross."""

    def __init__(self, default):
        self._local, self._default = threading.local(), default

    def __getitem__(self, i):
        return getattr(self._local, "value", self._default)

    def __setitem__(self, i, value):
        self._local.value = value


LIVE_CB = _PerRequest(None)        # set while a question is answered: called with the answer text so far, so the card can show it as it is written
SPEAK_CB = _PerRequest(None)       # set while a question is answered aloud: called with each finished sentence as the AI writes it
STREAMED = _PerRequest(False)      # True once any sentence was handed to the voice, so the finished card isn't read out a second time


def _complete():
    """Who turns wording into search words and folder names: Claude, or else the AI on this PC."""
    if vo_claude.available():
        return vo_claude.complete
    return lambda system, user, max_tokens=300: _llm(user, system=system, tokens=max_tokens)


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]")          # the free AI likes them; the voice can't say them


def _llm(prompt, system="You are EDITH, a helpful voice assistant. Answer in one or two short sentences. No preamble.",
         tokens=900, history=None):
    if system.startswith("You are EDITH"):
        system = (system + " " + vo_user.profile_prompt()).strip()
        try:
            import vo_mind
            notes = vo_mind.context(prompt)
            if notes and not (_content_words(prompt) & _content_words(notes)):
                notes = ""                                          # unrelated notes only slow the answer down
            if notes:
                system += (" You are a general assistant who knows about everything; never say a topic is outside your knowledge. Below are some reference notes of your own. "
                           "Use them only if they directly help with this question (then give the right formula and units); if they are unrelated, ignore them completely and answer from general knowledge. "
                           "Keep the answer to at most three short sentences.\n" + notes)
        except Exception:
            pass
    cb = SPEAK_CB[0] if system.startswith("You are EDITH") else None
    live, acc = LIVE_CB[0] if cb else None, [""]

    def show(piece):                                         # what is said is also shown, as it is written: voice and text go together
        if live:
            acc[0] += piece
            if not acc[0].lstrip().startswith("<"):
                live(re.sub(r"[*#`_]+", "", acc[0]).lstrip())
    if system.startswith(("You are EDITH", "Answer ", "Say what")):          # text the user will read, not an internal yes/no
        system += vo_lang.reply_rule()
    if vo_claude.available():
        try:
            sent = _Sentencer(cb)

            def on_text(piece):
                show(piece)                                          # first, so the text is there when the voice starts
                sent.feed(piece)
            out = vo_claude.stream(system, _history_messages(history) + [{"role": "user", "content": prompt}], max_tokens=min(int(tokens), 1500),
                                   on_text=on_text if cb else None)[0]
            if cb:
                sent.flush()
            if out:
                return out
        except Exception as exc:
            _claude_note_failure(exc)                           # fall through to the local model
    ask_ = {"model": MODEL, "stream": bool(cb), "keep_alive": "30m",
            "messages": [{"role": "system", "content": system}] + _history_messages(history) + [{"role": "user", "content": prompt}],
            "options": {"temperature": 0.3, "num_predict": tokens}}
    if re.search(r"only (?:a )?JSON", system):
        ask_["format"], ask_["think"] = "json", False       # held to JSON from the first word, so there is no room to think out loud
    elif vo_local.thinks(MODEL):
        ask_["options"]["num_predict"] = tokens + 1500      # its reasoning comes out of the same allowance: without room, no answer
    else:
        ask_["think"] = False
    body = json.dumps(ask_).encode("utf-8")
    req = urllib.request.Request(OLLAMA, data=body, headers={"Content-Type": "application/json"})
    try:
        answer = urllib.request.urlopen(req, timeout=240)
    except urllib.error.URLError:
        if not vo_local.start():                             # installed but not running: start it and try once more
            raise
        answer = urllib.request.urlopen(req, timeout=240)
    with answer as r:
        if not cb:
            return _clean(_EMOJI.sub("", json.loads(r.read().decode("utf-8")).get("message", {}).get("content") or ""))
        full, pending = "", ""
        for raw in r:                                            # the answer arrives in pieces: hand each finished sentence to the voice straight away
            try:
                piece = _EMOJI.sub("", json.loads(raw.decode("utf-8")).get("message", {}).get("content") or "")
            except ValueError:
                continue
            full += piece
            pending += piece
            show(piece)
            while True:
                m = re.search(r"(?<=[.!?])\s+", pending)
                if not m or full.lstrip().startswith("<think>"):
                    break
                sent, pending = pending[:m.start()].strip(), pending[m.end():]
                if sent:
                    cb(re.sub(r"[*#`_]+", "", sent))
                    STREAMED[0] = True
        tail = re.sub(r"[*#`_]+", "", pending).strip()
        if tail and not full.lstrip().startswith("<think>"):
            cb(tail)
            STREAMED[0] = True
        return _clean(full)



VK_MEDIA = {"play": 0xB3, "next": 0xB0, "prev": 0xB1, "mute": 0xAD, "volup": 0xAF, "voldown": 0xAE}


def _media_key(vk, times=1):
    import ctypes
    for _ in range(times):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def _find_files(term):
    home = os.path.expanduser("~")
    roots = [os.path.join(home, d) for d in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")]
    term = term.lower().strip()
    out, seen, t0 = [], 0, time.time()
    for root in roots:
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if not d.startswith(".") and d.lower() not in ("node_modules", "appdata")]
            if dp[len(root):].count(os.sep) > 4:
                dns[:] = []
            for fn in fns:
                seen += 1
                low = fn.lower()
                if term in low and not re.search(r"(password|secret|token|\.env|id_rsa|\.pem|\.key)", low):
                    out.append(os.path.join(dp, fn))
            if len(out) >= 6 or time.time() - t0 > 4 or seen > 60000:
                return out
    return out


def local_safe(q):
    """Extra no-account tools (the useful, low-risk ones). Returns a card or None."""
    l = q.lower().strip().rstrip("?.! ")
    if re.match(_LEAD + r"(?:(?:pause|resume|play|stop)\s+(?:(?:the|my|this|that|some)\s+)?(?:(?:current|youtube|spotify)\s+)?(?:music|song|track|video|media|playback)|(?:pause|resume|play) (?:it|that))(?:\s+please)?$", l):
        _media_key(VK_MEDIA["play"])
        return _say("Media", "Toggled play and pause.")
    if re.match(_LEAD + r"(?:(?:play\s+(?:the\s+)?)?next\s+(?:song|track)|skip(?:\s+(?:this|the))?(?:\s+(?:song|track))?)(?:\s+please)?$", l):
        _media_key(VK_MEDIA["next"])
        return _say("Media", "Skipped to the next track.")
    if re.match(_LEAD + r"(?:(?:play\s+(?:the\s+)?)?(?:previous|last)\s+(?:song|track)(?:\s+again)?|go back a (?:song|track))(?:\s+please)?$", l):
        _media_key(VK_MEDIA["prev"])
        return _say("Media", "Went back a track.")
    if re.match(r"(un)?mute( the)?( sound| volume| audio)?( on my (pc|computer|laptop))?$", l):
        _media_key(VK_MEDIA["mute"])
        return _say("Volume", "Toggled mute.")
    m = re.match(r"(?:turn )?(?:the )?volume (up|down)|(?:turn it|turn the sound|make it) (up|down|louder|quieter)", l)
    if m:
        up = (m.group(1) or m.group(2)) in ("up", "louder")
        _media_key(VK_MEDIA["volup" if up else "voldown"], 5)
        return _say("Volume", "Volume turned " + ("up." if up else "down."))
    if re.match(r"lock (my |the )?(pc|computer|laptop|screen|windows)$", l):
        import ctypes
        threading.Timer(1.2, lambda: ctypes.windll.user32.LockWorkStation()).start()
        return _say("Locking", "Locking your computer.")
    if re.search(r"\b(what(?:'s| is) on my clipboard|read (?:my )?clipboard|what did i copy)\b", l):
        try:
            txt = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"], capture_output=True,
                                 text=True, timeout=6, creationflags=0x08000000).stdout.strip()
        except Exception:
            txt = ""
        return _say("Clipboard", (txt[:220] + ("…" if len(txt) > 220 else "")) if txt else "Your clipboard is empty or has no text.")
    m = re.match(r"(?:find|search for|look for|where(?:'s| is))\s+(?:my |the |a )?(?:file|document|doc|pdf|picture|photo)s?\s+(?:called |named |about )?(.+)|find (?:my |the )?(.+?) (?:file|document|pdf)$", q.strip().rstrip("?.! "), re.I)
    if m:
        term = (m.group(1) or m.group(2)).strip()
        hits = _find_files(term)
        if not hits:
            return _say("Files", "I couldn't find a file matching \"%s\" in Desktop, Documents, Downloads, Pictures, Videos or Music." % term)
        home = os.path.expanduser("~")
        return _say("Files", "\n".join(h.replace(home, "~") for h in hits[:5]))
    return None


# ------------------------------------------------------------------ optional NVIDIA hosted model ---
def _nv_key():
    k = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not k:
        try:
            with open(os.path.join(HERE, "data", "nvidia_key.txt"), encoding="utf-8") as f:
                k = f.read().strip()
        except OSError:
            k = ""
    return k if k.startswith("nvapi-") else ""


def _nv_model():
    try:
        with open(os.path.join(HERE, "data", "nvidia_model.txt"), encoding="utf-8") as f:
            return f.read().strip() or "meta/llama-3.3-70b-instruct"
    except OSError:
        return "meta/llama-3.3-70b-instruct"


NV_SYSTEM = ("You are EDITH, a voice assistant on the user's Windows laptop. Call a tool when the request is about weather, "
             "a place or directions, a stock, shopping, email, the calendar, Slack or Jira. Otherwise answer in one or two "
             "short, plain sentences with no preamble. Never invent live data.")


def nvidia_ask(question):
    """Hosted model (only when the user has put a key in data/nvidia_key.txt). Raises on any failure."""
    body = json.dumps({"model": _nv_model(), "stream": False, "temperature": 0.2, "max_tokens": 300, "tools": TOOLS,
                       "messages": [{"role": "system", "content": NV_SYSTEM}, {"role": "user", "content": question}]}).encode("utf-8")
    req = urllib.request.Request("https://integrate.api.nvidia.com/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + _nv_key()})
    with urllib.request.urlopen(req, timeout=25) as r:
        msg = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]
    calls = msg.get("tool_calls") or []
    if calls:
        fn = calls[0]["function"]
        args = json.loads(fn.get("arguments") or "{}") if isinstance(fn.get("arguments"), str) else (fn.get("arguments") or {})
        if fn["name"] in RUN:
            return _run_tool(fn["name"], args)
    text = (msg.get("content") or "").strip()
    if not text:
        raise ValueError("empty answer")
    return {"kind": "answer", "title": "Answer", "text": text, "reply": text}


def _run_tool(name, args):
    if name == "get_weather" and not (args.get("city") or "").strip():
        city = default_city()
        if not city:
            return {"kind": "error", "title": "Which city?", "text": "Tell me a city, for example: weather in Paris."}
        args = dict(args, city=city)
    label = {"get_weather": "Weather", "find_place": "Maps", "travel": "Maps", "get_stock": "Stocks", "calculate": "Calculating",
             "research": "Researching", "shop": "Shopping", "email": "Email", "inbox_digest": "Email", "email_search": "Email",
             "email_reply": "Email", "calendar": "Calendar", "slack": "Slack", "jira": "Jira"}.get(name)
    with vo_status.doing(label) if label else contextlib.nullcontext():
        return RUN[name](args)


_LAST = {"tool": None, "args": None}


def _pcb_llm(prompt, system="", tokens=3000):
    """A circuit design is a long reply, so it skips the short limit on spoken answers."""
    if vo_claude.available() and not vo_web.local_only():
        try:
            out = vo_claude.complete(system, prompt, max_tokens=tokens)
            if out:
                return out
        except Exception as exc:
            _claude_note_failure(exc)
    return _llm(prompt, system=system, tokens=tokens)


def _followup(q):
    """'and tomorrow?' / 'what about Paris?' after a weather or stock question: fill in what the earlier question was about."""
    m = re.match(r"^(?:and|what about|how about)\s+(.+?)[?.!]*$", q.strip(), re.I)
    if not m or not _LAST["tool"]:
        return q
    rest = m.group(1).strip()
    tool, args = _LAST["tool"], _LAST["args"] or {}
    if "weather" in tool:
        if re.fullmatch(r"(?:tomorrow|the day after tomorrow|day after tomorrow|(?:on |next )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|today)", rest, re.I):
            return "weather in %s %s" % (args.get("city") or default_city() or "my city", rest)
        return "weather in " + rest
    if "stock" in tool:
        return "stock price of " + rest
    return q


# ---- conversation memory: one chat = a run of related questions ----
CHAT = {"turns": [], "t": 0.0, "first": "", "entry": None, "new_chat": True, "day": "", "images": []}
_NEW_CHAT = re.compile(r"^(?:ok(?:ay)?[, ]+|please\s+)?(?:new (?:chat|conversation|topic)|start (?:a )?(?:new|fresh) (?:chat|conversation|topic)|start over|forget (?:that|this|everything|all of (?:that|this)))\b", re.I)
_FOLLOW = re.compile(r"^(?:and|but|so|also|then|why|how come|really|ok(?:ay)?|thanks|thank you|what about|how about|what if|what else|can you (?:explain|elaborate|repeat|say)|explain|elaborate|tell me more|more|go on|continue|give me an example|for example|which one|is that|does that|do they|are they|is it|does it|can it|will it|should i|and then)\b"
                     r"|\b(?:it|its|that|this|those|these|them|they|their|he|she|him|her|there|the same|the other|former|latter|one)\b", re.I)
_STOPW = set("the a an and or but of to in on at for with from by is are was were be been it its this that these those what whats which who whom how why when where do does did can could would should will you your me my we our they them their i not no yes about into than then so as if".split())


def _content_words(text):
    return {w for w in re.findall(r"[a-z0-9]{4,}", (text or "").lower()) if w not in _STOPW}


def _same_topic(q, defer=False):
    """One chat per day: everything you ask today continues the same conversation; the first question of a new day starts a new one."""
    return bool(CHAT["turns"]) and CHAT.get("day") == time.strftime("%Y-%m-%d")


CHAT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "chat_today.json")
CHAT_BUDGET = 14000              # how much of today's chat (in characters) the AI is shown with each question: the newest turns that fit


def save_chat():
    """Today's chat is kept on disk, so the AI still remembers it after the bar restarts."""
    try:
        with open(CHAT_FILE, "w", encoding="utf-8") as f:
            json.dump({"day": CHAT.get("day", ""), "turns": CHAT["turns"], "first": CHAT.get("first", ""), "entry": CHAT.get("entry"),
                       "images": CHAT.get("images", [])}, f, ensure_ascii=False)
    except Exception:
        pass


def load_chat():
    try:
        with open(CHAT_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("day") == time.strftime("%Y-%m-%d") and d.get("turns"):
            CHAT.update({"turns": [tuple(t) for t in d["turns"]][-80:], "first": d.get("first", ""), "entry": d.get("entry"),
                         "new_chat": not d.get("entry"), "day": d["day"], "t": time.time(),
                         "images": [i for i in d.get("images", []) if os.path.isfile(i.get("path", ""))]})
    except Exception:
        pass


IMG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "chat_images")


def _drop_images(keep=()):
    """Pictures remembered by a chat are deleted with it."""
    try:
        for f in os.listdir(IMG_DIR):
            p = os.path.join(IMG_DIR, f)
            if p not in keep:
                os.remove(p)
    except OSError:
        pass


def new_chat():
    CHAT.update({"turns": [], "t": 0.0, "first": "", "entry": None, "new_chat": True, "day": "", "images": []})
    _drop_images()
    save_chat()


load_chat()


import vo_images
import vo_web


def _record_turn(q, reply, learn=True):
    """Adds a finished question and answer to today's chat, saves it, and lets the AI learn lasting facts from it."""
    if not CHAT["turns"]:
        CHAT["first"] = re.sub(r"^\[I circled[^\]]*\]\s*", "", q)       # the history row's title is what you said, without the note about the picture
    try:                                                          # kept for good, so it can be searched months later
        import vo_past
        vo_past.add(os.path.dirname(CHAT_FILE), q, reply, CHAT["first"], list(CHAT["turns"]))
    except Exception as exc:
        if LOG[0]:
            LOG[0]("chat not kept for later: %r" % (exc,))
    CHAT["turns"].append((q, reply))
    del CHAT["turns"][:-80]
    CHAT["t"] = time.time()
    CHAT["day"] = time.strftime("%Y-%m-%d")
    save_chat()
    if learn and vo_claude.available() and not vo_web.local_only():
        def _learn():                                             # a lasting fact you stated about yourself, your gear or your projects goes into memory
            try:
                import vo_extra
                fact = vo_extra.learn(q, reply, vo_claude.complete)
                if fact and LOG[0]:
                    LOG[0]("learned: " + fact)
            except Exception:
                pass
        threading.Thread(target=_learn, daemon=True).start()


_PIC_REF = re.compile(r"\b(?:the|that|this|my)\s+(?:picture|image|photo|screenshot|screen|area|part|thing|object|one)\b|\bwhat i (?:circled|drew|pointed|showed|marked)\b"
                      r"|\b(?:i|we) (?:circled|drew|showed|pointed)\b|\bin (?:the|that) (?:picture|image|photo)\b|\bearlier (?:picture|image|photo)\b", re.I)


def _remembered_image():
    imgs = CHAT.get("images") or []
    return imgs[-1]["path"] if imgs and os.path.isfile(imgs[-1].get("path", "")) else None


SELECTION = _PerRequest("")                     # text you had highlighted when you asked, set by the bar


def ask(question):
    """Blocking. Returns a card dict. One chat per day: the AI sees the day's recent turns; the first question of a new day starts a new chat."""
    q = (question or "").strip()
    mm = re.match(r"^(?:please\s+)?(?:switch to|use|go back to|turn on)\s+(?:the\s+)?(?:(local|offline)\s+(?:ai|model|brain)|(claude))\b", q, re.I)
    if mm:
        vo_claude.set_brain("local" if mm.group(1) else "auto")
        t = "Using the local AI on this PC." if mm.group(1) else "Using Claude on your subscription."
        return {"kind": "answer", "title": "AI brain", "text": t, "reply": t, "live": True, "autoclose": 4}
    if q and _NEW_CHAT.match(q):
        new_chat()
        return {"kind": "answer", "title": "New chat", "text": "Okay, starting fresh.", "reply": "Okay, starting fresh.", "live": True, "autoclose": 4}
    if q and not _same_topic(q):
        new_chat()                                                # a new day: this question starts a new chat
    import vo_past
    looking_back = vo_past.wants(q)
    mem = _remembered_image() if (q and CHAT.get("turns") and _PIC_REF.search(q) and not looking_back) else None      # "what was the price of that one" after circling something
    pics, sub = {}, None
    if q and not mem and not looking_back and not vo_web.local_only():
        sub = vo_images.subject(q)
        if sub:                                                   # "what is a servo motor": fetch two pictures while the answer is being written
            def fetch_pics():
                try:
                    pics["paths"] = vo_images.find(sub, 2, strict=True)       # only pictures Claude confirmed show it
                except Exception:
                    pass
            pw = threading.Thread(target=fetch_pics, daemon=True)
            pw.start()
            pics["thread"] = pw
    card = ask_about_picture(q, mem, remember=False) if mem else _ask_inner(question)
    if card.get("kind") == "redirect":                          # the bar runs it; that run is the one that is remembered
        return card
    reply_text = (card.get("reply") or card.get("text") or "") if card.get("kind") == "answer" else ""
    chosen = card.pop("pic", None)                               # Claude said so itself while answering: no second question needed
    named = chosen or chosen is None and len(reply_text) > 40 and re.search(r"\b(?=\w*\d)(?=\w*[A-Za-z])\w{3,}\b", q)      # an answer from the web: only for something like "MG90S"
    if card.get("kind") == "answer" and card.get("title") == "Answer" and not mem and not card.get("images") and (pics.get("thread") or named) \
            and not vo_web.local_only():
        def attach():                                             # the pictures are chosen in the background: the answer is never held up, they slide in when ready
            paths, what = None, [sub or ""]
            if pics.get("thread"):
                pics["thread"].join(40)
                paths = pics.get("paths")
            else:                                                 # no obvious subject in the wording ("Is the MG90S good?"): Claude decided what to show
                sub2 = chosen or vo_images.claude_subject(q, reply_text)
                what[0] = sub2 or "(no subject)"
                if sub2:
                    try:
                        paths = vo_images.find(sub2, 2, strict=True)
                    except Exception:
                        paths = None
            try:
                if LOG[0]:
                    LOG[0]("pictures: %d verified for %r" % (len(paths or []), what[0]))
            except Exception:
                pass
            if paths:
                card["images"] = paths[:2]
        threading.Thread(target=attach, daemon=True).start()
    try:
        reply = (card.get("reply") or card.get("text") or "").strip()
        if q and not card.get("noted"):
            vo_daily.LAST[0] = (q, card.get("text") or reply)
        if q and reply and card.get("kind") != "error" and not card.get("private"):     # private: never shown to an online AI
            _record_turn(q, reply)
    except Exception:
        pass
    return card


def _ask_inner(question):
    """Blocking. Returns a card dict (always; errors become an error card)."""
    question = _followup(question) if (question or "").strip() else question
    if not (question or "").strip():
        return {"kind": "error", "title": "I didn't catch that", "text": "I didn't hear a question. Try again.", "reply": "I didn't hear a question."}
    try:
        import vo_bench
        if SELECTION[0]:                                    # you pointed at something: that comes before everything else
            text, SELECTION[0] = SELECTION[0], ""
            return vo_bench.about_selection(question, text, _llm)
        post = discord_trigger(question)
        if post is not None:
            return t_discord(post)
        import vo_classroom
        if vo_classroom.wants(question):                      # you sign in there yourself; see vo_classroom
            return vo_classroom.card()
        app = vo_connect.wants(question)                      # "connect my Gmail": the control app opens on that box
        if app is not None:
            name = vo_connect.APPS[app]["name"] if app else ""
            text = "Opening %s. Follow the steps there." % name if app else "Opening your apps."
            return {"kind": "answer", "title": "Apps", "text": text, "reply": text, "dock_only": True, "open": "apps/" + app if app else "apps"}
        import vo_past
        if vo_past.wants(question):                         # "what did you tell me about servos 3 months ago?"
            with vo_status.doing("Searching your old chats"):
                claude = vo_claude.complete if vo_claude.available() and not vo_web.local_only() else None
                return vo_past.answer(os.path.dirname(CHAT_FILE), question, claude, CHAT["turns"], CHAT.get("first", ""))
        import vo_parts
        if vo_parts.wants_words(question):                  # "what's the JLCPCB part number for a 10k 0603 resistor?"
            return vo_parts.answer(question)
        import vo_pcb
        if vo_pcb.wants(question):
            with vo_status.doing("Designing the board"):
                return vo_pcb.answer(question, _pcb_llm)
        import vo_arduino
        if vo_arduino.wants(question):
            return vo_arduino.answer(question, _llm)
        import vo_myapps
        app = vo_myapps.wants(question, vo_connect)           # "did the school email me?" looked up through your Claude account
        if app:
            return vo_myapps.answer(app, question, CHAT["turns"][-4:])
        import vo_music
        card = vo_music.handle(question, _say) or local(question) or local_safe(question)
        if card:
            return card
        import vo_computer
        claude = vo_claude.complete if vo_claude.available() and not vo_web.local_only() else None
        card = vo_computer.open_request(question) or vo_computer.read_request(question, _llm, claude, _vision)
        if card:
            return card
        if vo_computer.command_trigger(question):
            if not claude:
                return vo_computer._card("Computer", "Running tasks on your laptop needs Claude as the AI. Turn it on in Settings.")
            return vo_computer.command_card(question, claude)
        if vo_bench.write_trigger(question):
            import vo_win
            return vo_bench.rewrite(question, vo_win.get_clipboard_text, _llm)
        import vo_images
        pic = vo_images.trigger(question)
        if pic:
            return t_images(pic)
        import vo_extra
        if vo_connect.connected("gmail", "imap"):
            act = vo_extra.action_trigger(question)
            if act:
                t = vo_extra.apply_action(*act)
                return {"kind": "answer", "title": "Email", "text": t, "reply": t, "live": True}
            if vo_extra.edit_trigger(question):
                if vo_extra.edit_draft(vo_extra.CURRENT[0], question, _llm):
                    return vo_extra.CURRENT[0]
            if vo_extra.search_trigger(question):
                return t_email_search(question)
        if vo_extra.drive_trigger(question) and vo_claude.available() and not vo_web.local_only():
            if not vo_connect.connected("gdrive") and vo_myapps.on():
                return vo_myapps.answer("gdrive", question, CHAT["turns"][-4:])
            return vo_extra.drive_card(question, vo_claude.complete, vo_connect.connected("gdrive"))
        if vo_extra.find_file_trigger(question):
            return vo_extra.find_file_card(question, _complete())
        if vo_extra.organise_trigger(question):
            import vo_win
            return vo_extra.organise_clipboard(vo_win.get_clipboard_files, _complete())
        if vo_extra.file_trigger(question):
            import vo_win
            return vo_extra.summarize_clipboard(_llm, 300000 if vo_claude.available() else 8000, vo_win.get_clipboard_files, vo_win.get_clipboard_text,
                                                vo_claude.complete if vo_claude.available() and not vo_web.local_only() else None)
        topic = vo_extra.research_trigger(question)
        if topic:
            return t_research(topic)
        if vo_extra.digest_trigger(question) and vo_connect.connected("gmail", "imap"):
            return t_inbox_digest()
        rp = vo_extra.reply_trigger(question) if vo_connect.connected("gmail", "imap") else None
        if rp:
            return t_email_reply(rp[0], rp[1])
        if vo_claude.available():
            try:
                return claude_ask(question)
            except Exception as exc:
                _claude_note_failure(exc)                           # no internet, bad key, no credit...: the local routes and model take over
        hit = route(question)
        if hit:
            _LAST["tool"], _LAST["args"] = hit[0], hit[1] if isinstance(hit[1], dict) else {}
        if hit and hit[0] in RUN:
            if hit[0] == "email":
                hit = (hit[0], dict(hit[1], raw=question))
            return _run_tool(*hit)
        if _nv_key() and not _local_only():
            try:
                return nvidia_ask(question)
            except Exception:
                pass                      # no internet / bad key / rate limit: use the local model
    except Exception as exc:
        return _error_card(exc)
    try:
        text = _llm(question, history=CHAT["turns"][-6:]) or "I don't have an answer for that."
    except Exception as exc:
        return {"kind": "error", "title": "Can't reach the AI on this PC",
                "text": "Open Ollama and make sure %s is downloaded. (%s)" % (MODEL, type(exc).__name__)}
    return {"kind": "answer", "title": "Answer", "text": text, "reply": text}


VISION_MODELS = ("qwen2.5vl:3b", "gemma3:4b", "qwen3-vl:4b", "qwen2.5vl", "minicpm-v", "moondream", "llava")


def _vision_model():
    """The first small vision model that Ollama has installed, or None."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=4) as r:
            have = [m.get("name", "") for m in json.loads(r.read().decode("utf-8")).get("models", [])]
    except Exception:
        return None
    for want in VISION_MODELS:
        base = want.split(":")[0]
        for name in have:
            if name == want:
                return name
        for name in have:
            if ":" in want and name.split(":")[0] == base and name.split(":")[1] == want.split(":")[1]:
                return name
            if ":" not in want and name.split(":")[0] == base:
                return name
    return None


@vo_status.doing("Looking")
def _vision(system, question, img, tokens=900, temp=0.3):
    """Look at a picture and answer: Claude when it is available, otherwise (or if Claude fails) the local vision model."""
    if vo_claude.available():
        try:
            out = vo_claude.see(system + " Plain spoken English only: no markdown, no asterisks, no lists, at most three short sentences.",
                                question, img, max_tokens=min(tokens, 600))
            out = re.sub(r"[*#`]+", "", out or "").strip()
            if out:
                return out
        except Exception as exc:
            _claude_note_failure(exc)
    model = _vision_model()
    if not model:
        raise RuntimeError("no vision model")
    body = json.dumps({"model": model, "stream": False, "keep_alive": "5m",
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": question, "images": [img]}],
                       "options": {"temperature": temp, "num_predict": tokens}}).encode("utf-8")
    with urllib.request.urlopen(urllib.request.Request(OLLAMA, data=body, headers={"Content-Type": "application/json"}), timeout=240) as r:
        return _clean(json.loads(r.read().decode("utf-8")).get("message", {}).get("content") or "")


def _picture_search(question, model, img, described):
    """'What's the price of this?' with a drawn area: name the thing, then search the web for it."""
    import vo_web
    name = _vision("Name the product or object the white line marks: brand, model and type, in under 12 words. Nothing else.",
                   "What is it?", img, 200, 0.1).strip(" .\n")
    if not name:
        return {"kind": "answer", "title": "Answer", "text": described, "reply": described}
    if vo_web.engine() == "basic":
        t = "That looks like %s. To look up prices I need a free search key in the data folder (see Search Setup.md)." % name
        return {"kind": "answer", "title": "Answer", "text": t, "reply": t}
    if re.search(r"price|cost|how much\b(?!\s+(?:weight|load|force|torque|power|thrust|current))|buy", question, re.I):
        want = "price"
    elif re.search(r"review", question, re.I):
        want = "reviews"
    else:
        want = "specifications datasheet"                      # capacity and "what is it rated for" questions: find the numbers for the exact model
    return vo_web.answer((name + " " + want).strip(), _llm, ask="%s (the object is: %s)" % (question, name))


def _chat_context(n=6):
    """The last few turns of today's chat as plain text, so a question about a picture can refer back to what was said."""
    return "\n".join("User: %s\nYou: %s" % (q[:200], a[:300]) for q, a in CHAT["turns"][-n:])


def ask_about_picture(question, path, remember=True):
    """Point and ask: the area you drew around (a picture with a white line on it) plus what you said.
    The picture is kept with today's chat (remember=True), so later questions like "and what about that one" can look at it again."""
    q0 = (question or "").strip()
    if remember and q0 and not _same_topic(q0):
        new_chat()                                                # the first question of a new day starts a new chat
    card = _ask_about_picture(question, path)
    try:
        reply = (card.get("reply") or card.get("text") or "").strip()
        if q0 and reply and card.get("kind") != "error":
            if remember:
                os.makedirs(IMG_DIR, exist_ok=True)
                keep = os.path.join(IMG_DIR, "%d.png" % int(time.time() * 1000))
                import shutil
                shutil.copyfile(path, keep)
                CHAT.setdefault("images", []).append({"path": keep, "turn": len(CHAT["turns"]), "q": q0})
                del CHAT["images"][:-6]
                _drop_images(keep=tuple(i["path"] for i in CHAT["images"]))
                _record_turn("[I circled part of my screen] " + q0, reply)
    except Exception:
        pass
    return card


def _ask_about_picture(question, path):
    try:
        import base64
        import vo_web
        model = None
        if not vo_claude.available():                      # Claude reads the picture when it can; otherwise the local vision model must be there
            try:
                urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3).read()
            except Exception:
                return {"kind": "error", "title": "Can't reach the local AI", "text": "Start Ollama, then try again.", "reply": "I can't reach the local AI. Start Ollama and try again."}
            model = _vision_model()
            if not model:
                return {"kind": "error", "title": "No vision model yet",
                        "text": "I got the area you drew, but a vision model isn't installed in Ollama yet.",
                        "reply": "I got the area you drew, but I don't have a vision model installed yet."}
        with open(path, "rb") as f:
            img = base64.b64encode(f.read()).decode("ascii")
        import vo_parts
        if vo_claude.available() and vo_parts.wants_picture(question, circled=True):    # a part: what it is and its JLCPCB number
            asked = vo_parts.wants_picture(question, design=False)          # asked for the number in so many words
            part = vo_parts.answer(question, img, maybe=not asked and not vo_parts.DESIGN[0])
            if part:
                return part
        if re.search(r"\b(?:price|cost|how much|how many|buy|where (?:can|do) i (?:get|buy)|reviews?|google|search|look (?:it |this |that )?up|find (?:it|this|out)|specs?|rated|rating|datasheet|lift|move|carry|pull|push|hold|support|drive|handle|withstand|max(?:imum)?)\b", question, re.I) \
                and not vo_web.local_only() and vo_web.engine() != "basic":
            return _picture_search(question, model, img, "I couldn't tell what that is.")      # one vision call instead of two
        system = ("You are EDITH. The picture is part of the user's screen; the white line marks what they are pointing at. "
                  "Answer their question about it in one to three short sentences. No preamble.")
        ctx = _chat_context()
        if ctx:
            system += " Today's conversation so far, for context (the picture may be a new one or one from earlier):\n" + ctx
        text = _vision(system, question, img) or "I couldn't tell what that is."
        if re.search(r"\b(?:price|cost|how much|buy|where (?:can|do) i (?:get|buy)|reviews?|google|search|look (?:it |this |that )?up|find (?:it|this|out))\b", question, re.I):
            return _picture_search(question, model, img, text)
        return {"kind": "answer", "title": "Answer", "text": text, "reply": text}
    except Exception as exc:
        return _error_card(exc)


# ------------------------------------------------------------------ drawing ---
W_IN = 440 - 24          # EXPANDED_SURFACE_CONTENT_INSET_PX = 12 each side
WHITE = lambda a=1.0: gfx.argb(255, 255, 255, a)


def wrap(cv, text, size, width, maxlines=4):
    words, lines, cur = text.split(), [], ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        if cv.measure(trial, size)[0] <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    if len(lines) > maxlines:
        lines = lines[:maxlines]
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def card_height(cv, c):
    k = c["kind"]
    if k in ("resistor", "todo"):
        import vo_bench
        return vo_bench.height(cv, c) if k == "resistor" else vo_bench.todo_height(cv, c)
    if k == "place":
        return cards.place_height(cv, c)
    if k == "music":
        import vo_player
        return vo_player.height(cv, c)
    if k == "timer":
        import vo_timercard
        return vo_timercard.height(cv, c)
    if k == "recap":
        import vo_recap
        return vo_recap.height(cv, c)
    if k == "email":
        return cards.email_height(cv, c)
    if k == "calendar":
        return cards.calendar_height(cv, c)
    if k == "slack":
        return cards.slack_height(cv, c)
    if k == "discord":
        return cards.discord_height(cv, c)
    if k == "jira":
        return cards.jira_height(cv, c)
    if k == "shop":
        return cards.shop_height(cv, c)
    if k == "images":
        return cards.images_height(cv, c)
    if k in ("answer", "error"):
        return cards.text_height(cv, c) + (20 if k == "error" else 0)
    if k == "weather":
        return 216 if c.get("hours") else 130
    if k == "stock":
        return 403
    base = {"weather": 176, "place": 150, "stock": 124, "shop": 132, "email": 150, "calendar": 132, "slack": 132,
            "jira": 132}.get(k)
    if base:
        if c.get("action") in ("draft", "create", "post") and k in ("email", "calendar", "slack", "jira"):
            base += 40
        return base + (14 if not c.get("live") else 0)
    return cards.text_height(cv, c)


def _row(cv, x, y, a, b, c=None, w=W_IN):
    cv.text(x, y, a, 14, WHITE(0.95), "Segoe UI Semibold")
    cv.text(x + 78, y, b, 14, WHITE(0.8))
    if c:
        tw = cv.measure(c, 12)[0]
        cv.text(x + w - tw, y + 1, c, 12, WHITE(0.45))



def _lum(c):
    f = lambda v: (v / 255.0 / 12.92) if v / 255.0 <= 0.03928 else ((v / 255.0 + 0.055) / 1.055) ** 2.4
    r, g, b = (f(x) for x in c[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _legible(stops, text_alpha=0.88, floor=4.5, last_floor=3.6):
    """Darken (never lighten) gradient stops just enough that white text over them clears the contrast floor; hue is kept."""
    out = []
    for i, c in enumerate(stops):
        need = last_floor if i == len(stops) - 1 else floor
        s = 1.0
        while s > 0.3:
            bg = tuple(int(v * s) for v in c)
            fg = tuple(255 * text_alpha + v * (1 - text_alpha) for v in bg)          # white text at its opacity, over this background
            if (_lum(fg) + 0.05) / (_lum(bg) + 0.05) >= need:
                break
            s -= 0.02
        out.append(tuple(int(v * s) for v in c))
    return out


def _weather_stops(label, night):
    return _legible(_weather_stops_raw(label, night))


def _weather_stops_raw(label, night):
    c = label.lower()
    sky = lambda *h: [tuple(int(x[i:i + 2], 16) for i in (1, 3, 5)) for x in h]
    if "thunder" in c:
        return sky("#262838", "#222433", "#1d1f2c", "#34374e") if night else sky("#3c3f5a", "#353851", "#2e3146", "#45496b")
    if "snow" in c:
        return sky("#2a3641", "#30404c", "#384a58", "#425567") if night else sky("#5a7488", "#6a8499", "#7e97ab", "#94abbd")
    if "drizzle" in c or "rain" in c or "shower" in c:
        return sky("#16222e", "#1a2835", "#20303e", "#283a4a") if night else sky("#2c4a63", "#355673", "#426480", "#54788f")
    if "fog" in c or "mist" in c:
        return sky("#23262c", "#282c32", "#2e323a", "#363b43") if night else sky("#5e646c", "#6a7078", "#777e86", "#888f98")
    if "overcast" in c or "cloud" in c and "partly" not in c:
        return sky("#23272e", "#262c34", "#2c333c", "#353d47") if night else sky("#35619b", "#4474ae", "#5c8cc0", "#7aa7d2")
    if "partly" in c:
        return sky("#1b2f52", "#1a3556", "#244468", "#34597f") if night else sky("#1675e0", "#2d8fe8", "#54acee", "#7cc6f3")
    return sky("#0a1b3d", "#0f2a57", "#16386f", "#1e4c8f") if night else sky("#016dfd", "#0289fe", "#01b0fe", "#02ccff")


def _glyph_index(label, night):
    """Same choices as the original's glyphForCondition (cells of orb/emoji_sheet.png, 4 per row)."""
    c = label.lower()
    if "thunder" in c:
        return 0
    if "snow" in c:
        return 1
    if "drizzle" in c:
        return 2
    if "rain" in c or "shower" in c:
        return 3
    if "fog" in c or "mist" in c:
        return 4
    if "overcast" in c or ("cloud" in c and "partly" not in c):
        return 5
    if "partly" in c:
        return 8 if night else 6
    return 8 if night else 7


def _glyph(cv, cx, cy, label, night):
    vo_wicons.draw(cv, cx - 4, cy - 2, 40, label, night)


# colour washes laid over the sky gradient so every condition shifts between several hues: (x, y, rx, ry) as fractions of the card, rgb, alpha
_TINTS = {
    "clear": [((0.95, 0.9, 0.7, 1.3), (255, 170, 80), 0.34), ((0.05, 0.1, 0.6, 1.0), (60, 230, 230), 0.22)],
    "partly": [((0.9, 0.1, 0.6, 1.1), (255, 190, 100), 0.26), ((0.1, 0.95, 0.7, 1.2), (110, 130, 255), 0.26)],
    "cloudy": [((0.1, 0.1, 0.7, 1.2), (150, 200, 235), 0.25), ((0.95, 0.95, 0.7, 1.2), (150, 120, 200), 0.22)],
    "rain": [((0.08, 0.05, 0.7, 1.2), (60, 190, 230), 0.28), ((0.95, 0.95, 0.75, 1.3), (120, 90, 220), 0.30)],
    "snow": [((0.1, 0.1, 0.7, 1.2), (190, 240, 255), 0.30), ((0.95, 0.95, 0.7, 1.2), (190, 150, 255), 0.26)],
    "thunder": [((0.85, 0.1, 0.55, 1.0), (255, 190, 70), 0.22), ((0.1, 0.9, 0.8, 1.3), (150, 80, 230), 0.38)],
    "fog": [((0.1, 0.1, 0.7, 1.2), (230, 215, 190), 0.22), ((0.95, 0.95, 0.7, 1.2), (120, 160, 190), 0.22)],
}
_TINT_OF = {"drizzle": "rain", "heavy_rain": "rain", "sleet": "rain", "heavy_snow": "snow", "haze": "fog", "wind": "cloudy"}
_NIGHT_TINTS = {
    "clear": [((0.9, 0.15, 0.6, 1.0), (170, 110, 255), 0.30), ((0.1, 0.95, 0.7, 1.2), (40, 150, 230), 0.28)],
    "partly": [((0.9, 0.15, 0.6, 1.0), (150, 120, 255), 0.26), ((0.1, 0.95, 0.7, 1.2), (60, 150, 220), 0.26)],
}


def _weather_tint(cv, label, night, x, y, w, h):
    k = vo_wicons.kind_for(label)
    k = _TINT_OF.get(k, k)
    table = _NIGHT_TINTS if night and k in _NIGHT_TINTS else _TINTS
    for (fx, fy, rx, ry), rgb, a in table.get(k, _TINTS["cloudy"]):
        cv.radial_fill_ellipse(x + fx * w, y + fy * h, rx * w, ry * h * 1.4,
                               [(0.0, gfx.argb(rgb[0], rgb[1], rgb[2], 0.0)), (0.5, gfx.argb(rgb[0], rgb[1], rgb[2], a * 0.45)), (1.0, gfx.argb(rgb[0], rgb[1], rgb[2], a))])


def _night_hour(hh):
    return not 6 <= hh < 18


def _clock12(hhmm):
    h = int(str(hhmm)[:2])
    return "%d %s" % (h % 12 or 12, "AM" if h < 12 else "PM")


def _paint_weather(cv, c, x, y, w, h):
    """Now on the left, its picture and the day's range on the right, and the coming hours along the bottom."""
    night = c.get("night")                                       # the city's own day or night, not this PC's
    if night is None:
        night = _night_hour(time.localtime().tm_hour)
    st = _weather_stops(c["label"], night)
    path = cv.path_round_rect(x, y, w, h, 19)
    cv.clip_path(path)
    band = cv.path_round_rect(x - 1, y - 1, w + 2, h + 2, 0.5)       # 4 evenly spaced stops in one smooth gradient
    cv.linear_fill_multi(band, (0, y), (0, y + h), [(i / 3.0, gfx.argb(st[i][0], st[i][1], st[i][2], 1.0)) for i in range(4)])
    cv.del_path(band)
    _weather_tint(cv, c["label"], night, x, y, w, h)
    cv.fill_rect(x, y, w, 1, WHITE(0.16))                       # inset 0 1px 0 rgba(255,255,255,0.16)
    cv.clip_reset()
    cv.del_path(path)
    px, rx = x + 20, x + w - 20
    cv.text(px, y + 14, c["title"].split(",")[0].strip(), 15, WHITE(0.97), "Segoe UI Semibold")
    cv.text_spaced(px - 2, y + 32, "%d\u00b0" % c["temp"], 54, WHITE(), -1.6, "Segoe UI Light")
    cv.text(px, y + 101, c["label"], 13, WHITE(0.95), "Segoe UI Semibold")
    vo_wicons.draw(cv, rx - 40, y + 48, 76, c["label"], night)
    sub = "H:%d\u00b0   L:%d\u00b0" % (c["hi"], c["lo"])
    cv.text(rx - cv.measure(sub, 13)[0], y + 101, sub, 13, WHITE(0.92))
    hours = c.get("hours") or []
    if not hours:
        return
    cv.fill_rect(px, y + 130, w - 40, 1, WHITE(0.20))
    step = (w - 16) / float(len(hours))
    for i, (when, temp, code) in enumerate(hours):
        mid = x + 8 + step * (i + 0.5)
        label = _clock12(when)
        cv.text(mid - cv.measure(label, 11.5)[0] / 2.0, y + 139, label, 11.5, WHITE(0.85))
        vo_wicons.draw(cv, mid, y + 170, 27, WCODE.get(code, "Cloudy"), _night_hour(int(str(when)[:2])))
        deg = "%d\u00b0" % temp
        cv.text(mid - cv.measure(deg, 14, "Segoe UI Semibold")[0] / 2.0, y + 188, deg, 14, WHITE(0.97), "Segoe UI Semibold")


def _nice_ticks(lo, hi, n=5):
    span = max(hi - lo, 1e-9)
    raw = span / (n - 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = min((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), default=raw)
    a = math.floor(lo / step) * step
    b = math.ceil(hi / step) * step
    out, v = [], a
    while v <= b + 1e-9:
        out.append(v)
        v += step
    return out


def _paint_stock(cv, c, x, y):
    cw = 408
    px, py = x + 4, y + 4
    up = c["change"] >= 0
    col = gfx.argb(84, 214, 110, 0.95) if up else gfx.argb(255, 109, 109, 0.95)
    cv.text(px, py, "%s (%s) - %s" % (c["name"], c["title"], c["exchange"]), 14, WHITE(0.58))
    cv.text(px, py + 17 + 14 - 6, ("Live quote - " if c.get("live") else "Sample data - ") + time.strftime("%b %d, %Y, %I:%M %p"), 11, WHITE(0.4))
    py2 = py + 17 + 14 - 6 + 15 + 14
    cv.text_spaced(px, py2, "%.2f" % c["price"], 52, WHITE(0.92), -1.5, "Segoe UI Light")
    sign = "+" if up else "-"
    cv.text(px, py2 + 56 + 4, "%s%.2f (%s%.2f%%)" % (sign, abs(c["change"]), sign, abs(c["pct"])), 15, col, "Segoe UI Semibold")
    # chart box
    by = py2 + 56 + 4 + 19 + 14
    cv.fill_round_rect(px, by, cw, 140, 10, WHITE(0.05))
    cv.stroke_round_rect(px + .5, by + .5, cw - 1, 139, 9.5, WHITE(0.08), 1.0)
    cx0, cy0, cwid = px + 11, by + 11, cw - 22            # 1px border + 10px padding
    S = c["series"]
    pts = []
    n = 48
    for i in range(n):
        u = i / (n - 1.0) * (len(S) - 1)
        k = min(int(u), len(S) - 2)
        f = (1 - math.cos((u - k) * math.pi)) / 2
        pts.append(S[k] + (S[k + 1] - S[k]) * f)
    ticks = _nice_ticks(min(pts + [c["prev"]]), max(pts + [c["prev"]]))
    amin, amax = ticks[0], ticks[-1]
    top, bot, rpad = cy0 + 10 * 120 / 120.0 - 0, cy0 + 110, 36 * cwid / 560.0
    Y = lambda v: top + (amax - v) / max(amax - amin, 1e-9) * (bot - top)
    pw = cwid - rpad - 2
    for t in ticks:
        cv.fill_rect(cx0 + 2, Y(t), pw, 1, WHITE(0.09))
        lab = ("%d" % t) if abs(t - round(t)) < 1e-6 else ("%.1f" % t)
        cv.text(cx0 + cwid - 2 - cv.measure(lab, 10)[0], Y(t) - 7, lab, 10, WHITE(0.4))
    for i in range(0, int(pw), 6):                              # previous-close dashed line
        cv.fill_rect(cx0 + 2 + i, Y(c["prev"]), 3, 1, WHITE(0.28))
    cv.text(cx0 + 6, Y(c["prev"]) - 17, "Prev close %.2f" % c["prev"], 10, WHITE(0.58))
    P = [(cx0 + 2 + i / (n - 1.0) * pw, Y(v)) for i, v in enumerate(pts)]
    area = cv.new_path()
    gfx.gp.GdipStartPathFigure(area)
    for a, b in zip(P, P[1:]):
        gfx.gp.GdipAddPathLine(area, a[0], a[1], b[0], b[1])
    gfx.gp.GdipAddPathLine(area, P[-1][0], P[-1][1], P[-1][0], bot)
    gfx.gp.GdipAddPathLine(area, P[-1][0], bot, P[0][0], bot)
    gfx.gp.GdipClosePathFigure(area)
    r, g, b_ = (84, 214, 110) if up else (255, 109, 109)
    cv.linear_fill_path(area, (0, top), (0, bot), gfx.argb(r, g, b_, 0.22), gfx.argb(r, g, b_, 0.0))
    cv.del_path(area)
    line = cv.new_path()
    gfx.gp.GdipStartPathFigure(line)
    for a, b in zip(P, P[1:]):
        gfx.gp.GdipAddPathLine(line, a[0], a[1], b[0], b[1])
    cv.stroke_path(line, col, 2.3 * 0.9)
    cv.del_path(line)
    for lab, tx in (("9:30 AM", cx0 + 2), ("12:45 PM", cx0 + 2 + pw / 2 - 22), ("4:00 PM", cx0 + 2 + pw - 44)):
        cv.text(tx, cy0 + 120 - 13, lab, 10, WHITE(0.4))
    # stats grid
    gy = by + 140 + 10
    cells = [("Open", "%.2f" % c["open"]), ("High", "%.2f" % c["high"]), ("Low", "%.2f" % c["low"]),
             ("Volume", c["volume"]), ("52w high", "%.2f" % c["w52h"]), ("52w low", "%.2f" % c["w52l"])]
    cwid3 = (cw - 12) / 3.0
    for i, (lab, val) in enumerate(cells):
        gx = px + (i % 3) * (cwid3 + 6)
        gyy = gy + (i // 3) * (46 + 6)
        cv.fill_round_rect(gx, gyy, cwid3, 46, 10, WHITE(0.05))
        cv.text(gx + 12, gyy + 6, lab, 11, WHITE(0.45))
        cv.text(gx + 12, gyy + 23, val, 13, WHITE(0.92), "Segoe UI Semibold")


def paint_card(cv, c, x, y, hits):
    """Draw card c at (x, y) in logical px; fills `hits` with (x, y, w, h, action). Returns height used."""
    h = card_height(cv, c)
    k = c["kind"]
    if not c.get("live", True) and k not in ("error", "answer"):
        t = "Sample data"
        tw = cv.measure(t, 10)[0] + 14
        cv.fill_round_rect(x + 428 - 16 - tw + 12 - 12, y - 33, tw, 17, 8.5, gfx.argb(255, 176, 46, 0.22))
        cv.text(x + 428 - 16 - tw + 12 - 5, y - 31, t, 10, gfx.argb(255, 200, 100, 1.0), "Segoe UI Semibold")
    if k == "timer":
        import vo_timercard
        clip = cv.path_round_rect(x, y, W_IN, h, 19)
        cv.clip_path(clip)
        vo_timercard.paint(cv, c, x, y, W_IN, hits)
        cv.clip_reset()
        cv.del_path(clip)
        cv.stroke_round_rect(x + .5, y + .5, W_IN - 1, h - 1, 18.5, WHITE(0.10), 1.0)
        return h
    if k == "music":
        import vo_player
        vo_player.paint(cv, c, x, y, W_IN, hits)
        cv.stroke_round_rect(x + .5, y + .5, W_IN - 1, h - 1, 18.5, WHITE(0.10), 1.0)
        return h
    if k == "recap":
        import vo_recap
        vo_recap.paint(cv, c, x, y, W_IN, hits)
        return h
    if k == "weather":
        _paint_weather(cv, c, x, y, W_IN, h)
        return h
    if k == "stock":
        _paint_stock(cv, c, x, y)
        return h
    if k in ("resistor", "todo"):
        import vo_bench
        (vo_bench.paint_resistor if k == "resistor" else vo_bench.paint_todo)(cv, c, x, y, W_IN, hits)
        return h
    paint = {"place": cards.paint_place, "email": cards.paint_email, "calendar": cards.paint_calendar, "slack": cards.paint_slack, "discord": cards.paint_discord,
             "jira": cards.paint_jira, "shop": cards.paint_shop, "answer": cards.paint_text, "error": cards.paint_text,
             "images": cards.paint_images}.get(k)
    if paint:
        if k in cards.FULLBLEED:
            clip = cv.path_round_rect(x - 12, y - 40, 440, h + 40, 31)
            cv.clip_path(clip)
            paint(cv, c, x - 12, y, 440, hits)
            cv.clip_reset()
            cv.del_path(clip)
        elif k in ("email", "calendar", "slack", "discord", "jira"):
            # floating panel inside the bar (rounded, hairline edge) so the bar's bottom fade shows underneath
            clip = cv.path_round_rect(x, y, W_IN, h, 19)
            cv.clip_path(clip)
            paint(cv, c, x, y, W_IN, hits)
            cv.clip_reset()
            cv.del_path(clip)
            cv.stroke_round_rect(x + .5, y + .5, W_IN - 1, h - 1, 18.5, WHITE(0.10), 1.0)
        else:
            paint(cv, c, x, y, W_IN, hits)
        return h
    cv.fill_round_rect(x, y, W_IN, h, 16, WHITE(0.07))
    cv.stroke_round_rect(x + .5, y + .5, W_IN - 1, h - 1, 15.5, WHITE(0.08), 1.0)
    px, py, k = x + 16, y + 12, c["kind"]
    tag = "" if c.get("live", True) and k not in ("error", "answer") and c.get("live") else ("Sample data" if k not in ("error", "answer") else "")
    if tag:
        tw = cv.measure(tag, 10)[0] + 12
        cv.fill_round_rect(x + W_IN - tw - 12, y + 10, tw, 17, 8, gfx.argb(255, 176, 46, 0.22))
        cv.text(x + W_IN - tw - 6, y + 12.5, tag, 10, gfx.argb(255, 200, 100, 1.0), "Segoe UI Semibold")
    if k == "weather":
        cv.text(px, py, c["title"], 14, WHITE(0.7))
        cv.text(px, py + 18, "%d°" % c["temp"], 44, WHITE(), "Segoe UI Light")
        cv.text(px + 100, py + 30, c["label"], 16, WHITE(0.95), "Segoe UI Semibold")
        cv.text(px + 100, py + 52, "H %d°  L %d°   Wind %d km/h" % (c["hi"], c["lo"], c["wind"]), 12, WHITE(0.55))
        cw = (W_IN - 32) / 6.0
        for i, (hh, tt, _) in enumerate(c["hours"]):
            cx = px + i * cw
            cv.text(cx, py + 86, hh, 11, WHITE(0.5))
            cv.text(cx, py + 102, "%d°" % tt, 14, WHITE(0.9), "Segoe UI Semibold")
        dw = (W_IN - 32) / float(len(c["days"]))
        for i, (dn, lo, hi, _) in enumerate(c["days"]):
            cx = px + i * dw
            cv.text(cx, py + 130, dn, 11, WHITE(0.5))
            cv.text(cx, py + 145, "%d° / %d°" % (hi, lo), 12, WHITE(0.8))
    elif k == "place":
        mx, my, mw, mh = px, py, W_IN - 32, 70
        cv.fill_round_rect(mx, my, mw, mh, 10, gfx.argb(36, 52, 64, 1.0))
        for i in range(1, 8):
            cv.fill_rect(mx + i * mw / 8.0, my, 1, mh, WHITE(0.05))
        for i in range(1, 4):
            cv.fill_rect(mx, my + i * mh / 4.0, mw, 1, WHITE(0.05))
        cv.fill_round_rect(mx + 20, my + 40, mw - 40, 3, 1.5, WHITE(0.18))
        cv.fill_ellipse(mx + mw / 2 - 7, my + mh / 2 - 12, 14, 14, gfx.argb(255, 69, 58, 1.0))
        cv.fill_ellipse(mx + mw / 2 - 3, my + mh / 2 - 8, 6, 6, WHITE())
        cv.text(px, py + 80, c["title"], 15, WHITE(), "Segoe UI Semibold")
        cv.text(px, py + 100, c["address"][:60], 12, WHITE(0.55))
    elif k == "stock":
        cv.text(px, py, c["title"], 14, WHITE(0.7))
        cv.text(px, py + 18, "%.2f" % c["price"], 30, WHITE(), "Segoe UI Light")
        cv.text(px, py + 58, "+%.2f (+%.1f%%)" % (c["change"], c["pct"]), 13, gfx.argb(52, 199, 89, 1.0), "Segoe UI Semibold")
        s = c["series"]
        lo, hi = min(s), max(s)
        bw = 150.0 / len(s)
        for i, v in enumerate(s):
            bh = 8 + 40 * (v - lo) / (hi - lo or 1)
            cv.fill_round_rect(px + 190 + i * bw, py + 62 - bh, bw - 4, bh, 2, gfx.argb(52, 199, 89, 0.55))
    elif k == "shop":
        cv.text(px, py, c["title"], 14, WHITE(0.7))
        for i, (n, pr, st) in enumerate(c["items"]):
            yy = py + 24 + i * 26
            cv.fill_round_rect(px, yy, 20, 20, 5, WHITE(0.12))
            cv.text(px + 30, yy + 2, n, 14, WHITE(0.95))
            cv.text(px + 200, yy + 3, st, 12, WHITE(0.5))
            cv.text(px + W_IN - 32 - cv.measure(pr, 14)[0], yy + 2, pr, 14, WHITE(), "Segoe UI Semibold")
    elif k == "email":
        cv.text(px, py, "Gmail", 14, WHITE(0.7))
        if c["action"] == "draft":
            cv.text(px, py + 22, "To: %s    %s" % (c["to"], c["subject"]), 12, WHITE(0.55))
            for i, ln in enumerate(wrap(cv, c["draft"], 14, W_IN - 40, 3)):
                cv.text(px, py + 42 + i * 19, ln, 14, WHITE(0.92))
        else:
            for i, (who, sub, tm) in enumerate(c["inbox"]):
                _row(cv, px, py + 24 + i * 26, who[:10], sub[:28], tm, W_IN - 32)
    elif k == "calendar":
        cv.text(px, py, "Today", 14, WHITE(0.7))
        if c["action"] == "create":
            cv.text(px, py + 26, c["new"][0], 15, WHITE(), "Segoe UI Semibold")
            cv.text(px, py + 48, c["new"][1], 13, WHITE(0.6))
        else:
            for i, (tm, ev, du) in enumerate(c["events"]):
                _row(cv, px, py + 24 + i * 26, tm, ev, du, W_IN - 32)
    elif k == "slack":
        cv.text(px, py, c["title"], 14, WHITE(0.7))
        if c["action"] == "post":
            for i, ln in enumerate(wrap(cv, c["draft"], 14, W_IN - 40, 3)):
                cv.text(px, py + 26 + i * 19, ln, 14, WHITE(0.92))
        else:
            for i, (who, m) in enumerate(c["msgs"]):
                _row(cv, px, py + 24 + i * 26, who, m[:34])
    elif k == "jira":
        cv.text(px, py, "Jira", 14, WHITE(0.7))
        if c["action"] == "create":
            cv.text(px, py + 26, c["new"], 15, WHITE(), "Segoe UI Semibold")
        else:
            for i, (key, t, st) in enumerate(c["issues"]):
                _row(cv, px, py + 24 + i * 26, key, t[:26], st, W_IN - 32)
    else:  # answer / error
        cv.text(px, py, c.get("title", ""), 13, WHITE(0.6) if k == "answer" else gfx.argb(255, 178, 178, 1.0), "Segoe UI Semibold")
        for i, ln in enumerate(wrap(cv, c.get("text", ""), 15, W_IN - 40, 6)):
            cv.text(px, py + 22 + i * 20, ln, 15, WHITE(0.92))
    # confirmation buttons for anything that would send or create
    if k in ("email", "calendar", "slack", "jira") and c.get("action") in ("draft", "create", "post"):
        by = y + h - 40
        if c.get("done"):
            cv.text(px, by + 8, c["done"], 12, gfx.argb(255, 200, 100, 1.0))
        else:
            cv.fill_round_rect(px, by, 84, 28, 14, gfx.argb(255, 255, 255, 0.95))
            cv.text(px + 42 - cv.measure("Confirm", 13)[0] / 2, by + 6, "Confirm", 13, gfx.argb(0, 0, 0, 1.0), "Segoe UI Semibold")
            cv.fill_round_rect(px + 94, by, 84, 28, 14, WHITE(0.12))
            cv.text(px + 94 + 42 - cv.measure("Cancel", 13)[0] / 2, by + 6, "Cancel", 13, WHITE(0.9))
            hits.append((px, by, 84, 28, "confirm"))
            hits.append((px + 94, by, 84, 28, "close"))
    return h



def card_gap(c):
    """Space under the card inside the bar: full-bleed cards run to the bottom edge, others keep 14px."""
    return 12   # same black border as the sides (EXPANDED_SURFACE_CONTENT_INSET_PX = 12)

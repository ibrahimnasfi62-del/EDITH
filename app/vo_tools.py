"""Small everyday tools: unit and currency conversion, prayer times, world clock. Each returns (title, text) or None."""
import json
import re
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 EDITH"

# ------------------------------------------------------------------ units: name -> (dimension, factor to the base unit) ---
_U = {}
def _add(dim, base, *rows):
    for names, f in rows:
        for n in names.split("|"):
            _U[n] = (dim, f)
_add("length", "m", ("m|meter|meters|metre|metres", 1), ("km|kilometer|kilometers|kilometre|kilometres", 1000), ("cm|centimeter|centimeters|centimetre|centimetres", .01),
     ("mm|millimeter|millimeters|millimetre|millimetres", .001), ("mi|mile|miles", 1609.344), ("yd|yard|yards", .9144), ("ft|foot|feet", .3048),
     ("in|inch|inches", .0254), ("nmi|nautical mile|nautical miles", 1852), ("um|micron|microns|micrometer|micrometers", 1e-6))
_add("mass", "kg", ("kg|kilogram|kilograms|kilo|kilos", 1), ("g|gram|grams", .001), ("mg|milligram|milligrams", 1e-6), ("t|tonne|tonnes|metric ton|metric tons", 1000),
     ("lb|lbs|pound|pounds", .45359237), ("oz|ounce|ounces", .028349523), ("st|stone", 6.35029318))
_add("volume", "l", ("l|liter|liters|litre|litres", 1), ("ml|milliliter|milliliters|millilitre|millilitres", .001), ("m3|cubic meter|cubic meters", 1000),
     ("gal|gallon|gallons|us gallon|us gallons", 3.785411784), ("uk gallon|uk gallons|imperial gallon|imperial gallons", 4.54609), ("qt|quart|quarts", .946352946),
     ("pt|pint|pints", .473176473), ("cup|cups", .2365882365), ("floz|fl oz|fluid ounce|fluid ounces", .0295735296), ("tbsp|tablespoon|tablespoons", .0147867648), ("tsp|teaspoon|teaspoons", .00492892159))
_add("speed", "m/s", ("m/s|mps|meters per second|metres per second", 1), ("km/h|kph|kmh|kmph|kilometers per hour|kilometres per hour", 1 / 3.6),
     ("mph|miles per hour", .44704), ("kn|knot|knots", .514444), ("ft/s|fps|feet per second", .3048), ("mach", 340.29))
_add("area", "m2", ("m2|sqm|square meter|square meters|square metre|square metres", 1), ("km2|sq km|square kilometer|square kilometers", 1e6), ("cm2|square centimeter|square centimeters", 1e-4),
     ("ha|hectare|hectares", 1e4), ("acre|acres", 4046.8564224), ("ft2|sqft|square foot|square feet", .09290304), ("in2|sq in|square inch|square inches", 6.4516e-4), ("mi2|square mile|square miles", 2589988.11))
_add("pressure", "pa", ("pa|pascal|pascals", 1), ("kpa|kilopascal|kilopascals", 1e3), ("mpa|megapascal|megapascals", 1e6), ("bar|bars", 1e5), ("mbar|millibar|millibars", 100),
     ("psi", 6894.757), ("atm|atmosphere|atmospheres", 101325), ("mmhg|torr", 133.322), ("inhg", 3386.389))
_add("energy", "j", ("j|joule|joules", 1), ("kj|kilojoule|kilojoules", 1e3), ("cal|calorie|calories", 4.184), ("kcal|kilocalorie|kilocalories", 4184), ("wh|watt hour|watt hours", 3600),
     ("kwh|kilowatt hour|kilowatt hours", 3.6e6), ("btu|btus", 1055.056), ("ev|electronvolt", 1.602177e-19), ("ft lb|foot pound|foot pounds", 1.355818))
_add("power", "w", ("w|watt|watts", 1), ("kw|kilowatt|kilowatts", 1e3), ("mw|megawatt|megawatts", 1e6), ("hp|horsepower", 745.6999), ("ps|metric horsepower", 735.49875), ("btu/h", .29307107))
_add("force", "n", ("n|newton|newtons", 1), ("kn force|kilonewton|kilonewtons", 1e3), ("lbf|pound force|pounds force", 4.4482216), ("kgf|kilogram force", 9.80665))
_add("torque", "nm", ("nm|n m|n.m|n\u00b7m|newton meter|newton meters|newton metre|newton metres", 1),
     ("kg cm|kgcm|kg.cm|kg-cm|kg\u00b7cm|kgf cm|kgf.cm|kgfcm", .0980665), ("oz in|oz-in|ozin|oz.in", .0070615518), ("n cm|ncm|n.cm", .01), ("lbf ft|lb ft|foot pound torque", 1.3558179), ("kgf m|kgfm", 9.80665), ("in lb|inch pound|inch pounds", .1129848))
_add("data", "b", ("b|byte|bytes", 1), ("kb|kilobyte|kilobytes", 1e3), ("mb|megabyte|megabytes", 1e6), ("gb|gigabyte|gigabytes", 1e9), ("tb|terabyte|terabytes", 1e12),
     ("kib", 1024), ("mib", 1024 ** 2), ("gib", 1024 ** 3), ("bit|bits", .125), ("kbit|kilobit|kilobits", 125), ("mbit|megabit|megabits", 125000), ("gbit|gigabit|gigabits", 1.25e8))
_add("time", "s", ("s|sec|secs|second|seconds", 1), ("min|mins|minute|minutes", 60), ("h|hr|hrs|hour|hours", 3600), ("day|days", 86400), ("week|weeks", 604800),
     ("month|months", 2629800), ("year|years", 31557600), ("ms|millisecond|milliseconds", .001))
_add("angle", "deg", ("deg|degree|degrees", 1), ("rad|radian|radians", 57.29577951), ("rev|revolution|revolutions|turn|turns", 360), ("grad|gradian|gradians", .9))
_TEMP = {"c": "c", "celsius": "c", "centigrade": "c", "f": "f", "fahrenheit": "f", "k": "k", "kelvin": "k"}
_PRETTY = {"m": "meters", "km": "kilometers", "mi": "miles", "ft": "feet", "in": "inches", "kg": "kilograms", "lb": "pounds", "l": "liters"}

CUR = {"usd": "USD", "dollar": "USD", "dollars": "USD", "us dollar": "USD", "us dollars": "USD", "buck": "USD", "bucks": "USD",
       "eur": "EUR", "euro": "EUR", "euros": "EUR", "gbp": "GBP", "pound sterling": "GBP", "british pound": "GBP", "british pounds": "GBP", "sterling": "GBP",
       "qar": "QAR", "riyal": "QAR", "riyals": "QAR", "qatari riyal": "QAR", "qatari riyals": "QAR", "sar": "SAR", "saudi riyal": "SAR", "saudi riyals": "SAR",
       "aed": "AED", "dirham": "AED", "dirhams": "AED", "kwd": "KWD", "kuwaiti dinar": "KWD", "bhd": "BHD", "omr": "OMR", "egp": "EGP", "egyptian pound": "EGP",
       "jod": "JOD", "jpy": "JPY", "yen": "JPY", "cny": "CNY", "yuan": "CNY", "rmb": "CNY", "inr": "INR", "rupee": "INR", "rupees": "INR",
       "cad": "CAD", "canadian dollar": "CAD", "canadian dollars": "CAD", "aud": "AUD", "australian dollar": "AUD", "chf": "CHF", "franc": "CHF", "francs": "CHF",
       "try": "TRY", "lira": "TRY", "turkish lira": "TRY", "pkr": "PKR", "bdt": "BDT", "php": "PHP", "peso": "MXN", "pesos": "MXN", "mxn": "MXN", "brl": "BRL", "real": "BRL",
       "rub": "RUB", "ruble": "RUB", "rubles": "RUB", "krw": "KRW", "won": "KRW", "sgd": "SGD", "myr": "MYR", "thb": "THB", "baht": "THB", "zar": "ZAR", "rand": "ZAR",
       "nzd": "NZD", "sek": "SEK", "nok": "NOK", "dkk": "DKK", "pln": "PLN", "zloty": "PLN", "idr": "IDR", "vnd": "VND", "ils": "ILS", "shekel": "ILS", "shekels": "ILS",
       "btc": "BTC", "bitcoin": "BTC"}
_RATES = {"at": 0.0, "d": None}


def _get(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _fmt(x):
    if x == 0:
        return "0"
    a = abs(x)
    if a >= 1e9 or a < 1e-3:
        return "%.4g" % x
    if a >= 100:
        return ("%.2f" % x).rstrip("0").rstrip(".") if a < 1e6 else "{:,.0f}".format(x)
    return ("%.4f" % x).rstrip("0").rstrip(".") if a < 10 else ("%.3f" % x).rstrip("0").rstrip(".")


def _num(s):
    s = s.strip().replace(",", "")
    words = {"a": 1, "an": 1, "one": 1, "half": .5, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "hundred": 100, "thousand": 1000}
    if s in words:
        return float(words[s])
    return float(s)


def rates():
    if _RATES["d"] and time.time() - _RATES["at"] < 3600:
        return _RATES["d"]
    d = _get("https://open.er-api.com/v6/latest/USD")
    if d.get("result") != "success":
        raise ValueError("no rates")
    _RATES.update(at=time.time(), d=d["rates"])
    return d["rates"]


def _unit(name):
    n = re.sub(r"[.\s]+$", "", name.strip().lower())
    n = re.sub(r"^(?:the|a|an)\s+", "", n)
    n = n.replace("°", "").replace("degrees ", "").replace("degree ", "")
    return n


def convert(q):
    m = re.match(r"(?:please\s+)?(?:convert|what(?:'s| is)|how (?:much|many) is|how much|how many)?\s*"
                 r"(-?[\d,]*\.?\d+|a|an|one|half)\s*([a-z°/\s\d$€£.·\-]+?)\s+(?:to|into|in|as)\s+([a-z°/\s.·\-]+?)[?.!]*$", q.strip(), re.I)
    m2 = re.match(r"how (?:many|much)\s+([a-z°/\s.·\-]+?)\s+(?:(?:are |is )?(?:there )?in|is|are)\s+(-?[\d,]*\.?\d+|a|an|one|half)\s+([a-z°/\s.·\-]+?)[?.!]*$", q.strip(), re.I)
    if m2:
        dst, val, src = m2.group(1), m2.group(2), m2.group(3)
    elif m:
        val, src, dst = m.group(1), m.group(2), m.group(3)
    else:
        return None
    try:
        v = _num(val)
    except ValueError:
        return None
    s, d = _unit(src), _unit(dst)
    # temperature
    if s in _TEMP and d in _TEMP:
        a, b = _TEMP[s], _TEMP[d]
        k = v if a == "k" else (v + 273.15 if a == "c" else (v - 32) * 5 / 9 + 273.15)
        out = k if b == "k" else (k - 273.15 if b == "c" else (k - 273.15) * 9 / 5 + 32)
        names = {"c": "°C", "f": "°F", "k": " K"}
        return "Conversion", "%s%s is %s%s." % (_fmt(v), names[a], _fmt(out), names[b])
    # currency
    cs, cd = CUR.get(s, s.upper() if re.fullmatch(r"[a-z]{3}", s) else None), CUR.get(d, d.upper() if re.fullmatch(r"[a-z]{3}", d) else None)
    if cs and cd and not (s in _U and d in _U):
        try:
            r = rates()
            if cs in r and cd in r and cs != cd:
                out = v / r[cs] * r[cd]
                return "Currency", "%s %s is about %s %s (rate from today, mid-market)." % (_fmt(v), cs, _fmt(out), cd)
        except Exception:
            return "Currency", "I couldn't get exchange rates right now."
    if s in _U and d in _U and _U[s][0] == _U[d][0]:
        out = v * _U[s][1] / _U[d][1]
        return "Conversion", "%s %s is %s %s." % (_fmt(v), src.strip(), _fmt(out), dst.strip())
    if s in _U and d in _U:
        return "Conversion", "I can't convert %s to %s, they measure different things." % (src.strip(), dst.strip())
    return None


# ----------------------------------------------------------------------- prayer times ---
_PRAYERS = ["Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha"]


def prayer(q, loc):
    l = q.lower()
    if not re.search(r"\b(prayer|prayers|salah|salat|fajr|dhuhr|zuhr|asr|maghrib|isha|ishaa|sunrise|adhan|azan)\b", l):
        return None
    lat, lon, city = loc.get("lat"), loc.get("lon"), loc.get("city", "")
    if lat is None:
        return "Prayer times", "I don't know your location yet."
    method = {"QA": 10, "KW": 9, "SA": 4, "AE": 16, "EG": 5, "TR": 13, "PK": 1, "US": 2, "CA": 2, "GB": 15, "SG": 11, "MY": 17}.get(loc.get("country", ""), 3)
    data = _get("https://api.aladhan.com/v1/timings?latitude=%s&longitude=%s&method=%d" % (lat, lon, method))["data"]
    d = data["timings"]
    t = {k: d[k][:5] for k in _PRAYERS}
    now = time.strftime("%H:%M")
    try:                                                              # "now" in the prayer city's own time zone, not the PC's
        now = _local_now(lat, lon).strftime("%H:%M")
    except Exception:
        pass
    nxt = next((k for k in _PRAYERS if k != "Sunrise" and t[k] > now), None)
    named = next((k for k in _PRAYERS if re.search(r"\b" + {"Dhuhr": "(?:dhuhr|zuhr)", "Isha": "(?:isha|ishaa)"}.get(k, k.lower()) + r"\b", l)), None)
    h12 = lambda s: time.strftime("%I:%M %p", time.strptime(s, "%H:%M")).lstrip("0")
    if named:
        return "Prayer times", "%s is at %s%s." % (named, h12(t[named]), (" in " + city) if city else "")
    if re.search(r"\bnext\b", l) and nxt:
        return "Prayer times", "The next prayer is %s at %s." % (nxt, h12(t[nxt]))
    line = ", ".join("%s %s" % (k, h12(t[k])) for k in _PRAYERS)
    return "Prayer times", "Today in %s: %s.%s" % (city or "your area", line, (" Next: %s." % nxt) if nxt else "")


_OFFSETS = {}


def _local_now(lat, lon):
    """Current time at a place: the UTC clock plus that place's UTC offset from Open-Meteo (fast, and cached for six hours)."""
    import datetime
    key = (round(float(lat), 1), round(float(lon), 1))
    hit = _OFFSETS.get(key)
    if not hit or time.time() - hit[1] > 6 * 3600:
        d = _get("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m&timezone=auto" % (lat, lon))
        hit = (int(d["utc_offset_seconds"]), time.time())
        _OFFSETS[key] = hit
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(seconds=hit[0])


# ------------------------------------------------------------------------ world clock ---
def world_time(q):
    m = re.search(r"\bwhat(?:'s| is)? the time in\s+(.+?)[?.!]*$|\bwhat time is it in\s+(.+?)[?.!]*$|\btime in\s+(.+?)[?.!]*$|\bcurrent time in\s+(.+?)[?.!]*$", q.strip(), re.I)
    if not m:
        return None
    place = next(g for g in m.groups() if g).strip()
    place = re.sub(r"\s+(?:right now|now|today)$", "", place, flags=re.I)
    g = _get("https://geocoding-api.open-meteo.com/v1/search?count=1&name=" + urllib.parse.quote(place))
    if not g.get("results"):
        return "World clock", "I couldn't find a place called %s." % place
    p = g["results"][0]
    tz = p.get("timezone")
    if not tz:
        return "World clock", "I don't know the time zone of %s." % p["name"]
    dt = _local_now(p["latitude"], p["longitude"])
    hh, mm = dt.hour, dt.minute
    ap = "AM" if hh < 12 else "PM"
    return "World clock", "It's %d:%02d %s on %s in %s." % ((hh % 12) or 12, mm, ap, dt.strftime("%A"), p["name"])

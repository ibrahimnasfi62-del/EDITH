"""Connected apps: store the user's own credentials (encrypted for this Windows user) and talk to the services.

Everything runs on this PC. Credentials go only to the service they belong to (Gmail/IMAP server, Slack, Jira, GitHub or the
calendar link). No Google/Microsoft sign-in page is involved: Gmail uses an app password, Google Calendar its private iCal link.
"""
import base64
import ctypes
import email
import email.header
import email.utils
import imaplib
import json
import os
import re
import smtplib
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes as wt
from datetime import date, datetime, timedelta
from email.message import EmailMessage


HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "data", "connections.json")
LOCK = threading.Lock()
TIMEOUT = 15

# id -> definition. Fields: (key, label, secret, placeholder)
# Slack's own "make an app from this description" address: the bot and what it may do are filled in
_SLACK_NEW = "https://api.slack.com/apps?new_app=1&manifest_json=" + urllib.parse.quote(json.dumps(
    {"display_information": {"name": "EDITH"}, "features": {"bot_user": {"display_name": "EDITH"}},
     "oauth_config": {"scopes": {"bot": ["channels:read", "channels:history", "chat:write", "users:read"]}}}, separators=(",", ":")), safe="")
APPS = {
    "gmail": {"name": "Gmail", "kind": "Email", "color": "#d93025",
              "how": [("Turn on 2-Step Verification, if it isn't on yet.", "https://myaccount.google.com/signinoptions/two-step-verification"),
                      ("Make an app password called EDITH and copy it.", "https://myaccount.google.com/apppasswords"),
                      "Type your Gmail address, then paste the password."],
              "fields": [("address", "Gmail address", False, "you@gmail.com"), ("password", "App password", True, "16 letters, no spaces needed"),
                        ("name", "Your name (optional, signs your emails)", False, "Alex")],
              "try": ["Check my email", "Write an email to Sarah about lunch"]},
    "imap": {"name": "Other email", "kind": "Email (Yahoo, iCloud, work)", "color": "#5b6b8c",
             "how": [("Yahoo: make an app password and copy it.", "https://login.yahoo.com/account/security"),
                     ("iCloud: make an app-specific password and copy it.", "https://account.apple.com"),
                     "Type your address and the password. EDITH knows the server names for most providers."],
             "fields": [("address", "Email address", False, "you@example.com"), ("password", "Password or app password", True, ""),
                        ("imap_host", "IMAP server", False, "imap.mail.yahoo.com"), ("smtp_host", "SMTP server", False, "smtp.mail.yahoo.com"),
                        ("name", "Your name (optional, signs your emails)", False, "Alex")],
             "try": ["Check my email"]},
    "gcal": {"name": "Google Calendar", "kind": "Calendar (read only)", "color": "#1a73e8",
             "how": [("Open Calendar settings and click your calendar on the left.", "https://calendar.google.com/calendar/u/0/r/settings"),
                     "Scroll to Integrate calendar and copy the Secret address in iCal format.",
                     "Paste it here. Treat it like a password: anyone with it can read your calendar."],
             "fields": [("url", "Secret iCal address", True, "https://calendar.google.com/calendar/ical/.../basic.ics")],
             "try": ["What's on my calendar today?", "What do I have tomorrow?"]},
    "gdrive": {"name": "Google Drive", "kind": "Files (read only)", "color": "#1a73e8",
               "how": [("Make a free project. No card is asked.", "https://console.cloud.google.com/projectcreate"),
                       ("Turn on the Google Drive API.", "https://console.cloud.google.com/apis/library/drive.googleapis.com"),
                       ("Consent screen: choose External, then add your own Gmail as a test user.", "https://console.cloud.google.com/apis/credentials/consent"),
                       ("Create an OAuth client ID of type Desktop app, then press Download JSON.", "https://console.cloud.google.com/apis/credentials/oauthclient"),
                       "Choose that file below and press Connect. Sign in with Google and press Allow (read only)."],
               "fields": [("client_id", "Client ID", False, "123...apps.googleusercontent.com"), ("client_secret", "Client secret", True, "GOCSPX-...")],
               "try": ["Find the Atlas report in my Google Drive", "Search my Drive for invoices from last month"]},
    "slack": {"name": "Slack", "kind": "Chat", "color": "#611f69",
              "how": [("Create the app. The name and permissions are already filled in.", _SLACK_NEW),
                      "Press Install to Workspace, then copy the Bot User OAuth Token (starts with xoxb-).",
                      "Paste it here. In Slack, type /invite @EDITH in a channel."],
              "fields": [("token", "Slack token", True, "xoxb-..."), ("channel", "Default channel", False, "general")],
              "try": ["What's new on Slack?", "Post to Slack that I'm running late"]},
    "discord": {"name": "Discord", "kind": "Chat (post to one channel)", "color": "#5865f2",
                "how": ["In Discord, right-click a channel you manage, then Edit Channel, Integrations, Webhooks, New Webhook.",
                        "Press Copy Webhook URL and paste it here. Anyone with it can post in that channel.",
                        "Then say: post on Discord that I'm running late. Nothing is posted until you press Send."],
                "fields": [("webhook", "Webhook URL", True, "https://discord.com/api/webhooks/...")],
                "try": ["Post on Discord that I'm running late"]},
    "jira": {"name": "Jira", "kind": "Tasks", "color": "#0052cc",
             "how": [("Create an API token and copy it.", "https://id.atlassian.com/manage-profile/security/api-tokens"),
                     "Type your site and Atlassian email, then paste the token."],
             "fields": [("site", "Jira site", False, "yourteam.atlassian.net"), ("email", "Atlassian email", False, "you@company.com"),
                        ("token", "API token", True, "")],
             "try": ["Show my Jira issues"]},
    "github": {"name": "GitHub", "kind": "Code", "color": "#24292f",
               "how": [("Open the token page. Read access to issues and pull requests is already filled in.", "https://github.com/settings/personal-access-tokens/new?name=EDITH&description=Read+my+issues+and+pull+requests&issues=read&pull_requests=read"),
                       "Choose All repositories, press Generate token and copy it.",
                       "Paste it here."],
               "fields": [("token", "Personal access token", True, "ghp_... or github_pat_...")],
               "try": ["Show my GitHub issues"]},

}
SOON = [("Notion", "Notes"), ("Spotify", "Music"), ("Linear", "Tasks"), ("Outlook", "Email (needs Microsoft sign-in)")]
KNOWN_HOSTS = {"gmail": ("imap.gmail.com", "smtp.gmail.com")}
OPTIONAL = {"gmail": ("name",), "imap": ("name", "imap_host", "smtp_host"), "slack": ("channel",)}     # what may be left empty
# the server names for the usual providers, so nobody has to look them up
PROVIDERS = {"gmail.com": ("imap.gmail.com", "smtp.gmail.com"), "googlemail.com": ("imap.gmail.com", "smtp.gmail.com"),
             "icloud.com": ("imap.mail.me.com", "smtp.mail.me.com"), "me.com": ("imap.mail.me.com", "smtp.mail.me.com"), "mac.com": ("imap.mail.me.com", "smtp.mail.me.com"),
             "yahoo.com": ("imap.mail.yahoo.com", "smtp.mail.yahoo.com"), "yahoo.ca": ("imap.mail.yahoo.com", "smtp.mail.yahoo.com"),
             "ymail.com": ("imap.mail.yahoo.com", "smtp.mail.yahoo.com"), "aol.com": ("imap.aol.com", "smtp.aol.com"), "zoho.com": ("imap.zoho.com", "smtp.zoho.com"),
             "gmx.com": ("imap.gmx.com", "mail.gmx.com"), "fastmail.com": ("imap.fastmail.com", "smtp.fastmail.com")}
MICROSOFT = ("outlook.com", "hotmail.com", "live.com", "msn.com")


def link(app_id, step):
    """The page a step of the instructions opens, or None. Only these addresses, never one from the window."""
    try:
        one = APPS[app_id]["how"][int(step)]
    except (KeyError, IndexError, ValueError, TypeError):
        return None
    return one[1] if isinstance(one, tuple) and int(step) >= 0 else None


def identify(text):
    """Something pasted: which app is it for? -> {"app": id or None, "fields": {..}, "ready": enough to connect, "message": str}"""
    t = str(text or "").strip().strip("\"'<>").strip()

    def found(app, fields, message=""):
        need = [k for k, _l, _s, _p in APPS[app]["fields"] if k not in OPTIONAL.get(app, ())]
        return {"app": app, "fields": fields, "ready": all(fields.get(k) for k in need), "message": message}

    def no(message):
        return {"app": None, "fields": {}, "ready": False, "message": message}

    if not t:
        return no("Paste a link, a code or an email address.")
    if t.startswith("{"):                                        # the file Google gives you for Drive
        try:
            d = json.loads(t)
            d = d.get("installed") or d.get("web") or {}
            if d.get("client_id") and d.get("client_secret"):
                return found("gdrive", {"client_id": str(d["client_id"]), "client_secret": str(d["client_secret"])})
        except (ValueError, AttributeError):
            pass
        return no("That file has no Client ID in it. Download the JSON of a Desktop app client.")
    if _DISCORD_HOOK.match(t):
        return found("discord", {"webhook": t})
    if re.match(r"xoxb-[\w-]+$", t):
        return found("slack", {"token": t})
    if re.match(r"xox[pae]-", t):
        return no("That's a different Slack token. Copy the Bot User OAuth Token, which starts with xoxb-.")
    if re.match(r"(?:ghp_|github_pat_)\w+$", t):
        return found("github", {"token": t})
    if re.match(r"(?i)(?:https?|webcal)://\S+$", t):
        url = re.sub(r"(?i)^webcal://", "https://", t)
        if "/calendar/embed" in url or "/public/" in url:
            return no("That's your calendar's public address. Copy the Secret address in iCal format instead.")
        if url.split("?")[0].lower().endswith(".ics"):
            return found("gcal", {"url": url})
        site = re.match(r"(?i)https?://([\w-]+\.atlassian\.net)", url)
        if site:
            return found("jira", {"site": site.group(1)})
    if re.match(r"(?i)[\w-]+\.atlassian\.net/?$", t):
        return found("jira", {"site": t.rstrip("/")})
    if t.startswith("ATATT"):
        return found("jira", {"token": t}, "Now add your Jira site and email.")
    if t.endswith(".apps.googleusercontent.com"):
        return found("gdrive", {"client_id": t}, "Now add the client secret.")
    if t.startswith("GOCSPX-"):
        return found("gdrive", {"client_secret": t}, "Now add the client ID.")
    if re.match(r"[a-z]{4}(?: ?[a-z]{4}){3}$", t):
        return found("gmail", {"password": t}, "Now type your Gmail address.")
    m = re.match(r"[^@\s]+@([\w-]+(?:\.[\w-]+)+)$", t)
    if m:
        domain = m.group(1).lower()
        if domain in MICROSOFT:
            return no("Outlook and Hotmail need Microsoft sign-in, which EDITH can't do yet.")
        return found("gmail" if domain in ("gmail.com", "googlemail.com") else "imap", {"address": t}, "Now add the app password.")
    return no("I don't recognise that. Press Connect on the app below and paste it there.")


_WANTS = re.compile(r"^\s*(?:(?:hey|ok|okay)\s+edith\b[\s,.!]*)?(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?(?:connect|link|set\s*up|sign\s+(?:me\s+)?in(?:to|\s+to)|log\s+in(?:to|\s+to))"
                    r"\s+(?:to\s+)?(?:(?:my|the|our|an?)\s+)?(?P<app>[\w -]+?)(?:\s+(?:account|app))?(?:\s+(?:to|with)\s+edith)?(?:\s+please)?[\s.!?]*$", re.I)
_SPOKEN = {"gmail": ("gmail", "g mail", "google mail", "email", "e-mail", "mail"), "imap": ("yahoo", "yahoo mail", "icloud", "icloud mail", "other email"),
           "gcal": ("google calendar", "calendar"), "gdrive": ("google drive", "drive"), "slack": ("slack",), "discord": ("discord",), "jira": ("jira",),
           "github": ("github", "git hub"), "": ("apps", "app", "accounts", "account")}


def wants(question):
    """"Connect my calendar" -> "gcal"; "connect an app" -> ""; anything else -> None."""
    m = _WANTS.match(question or "")
    if not m:
        return None
    said = " ".join(m.group("app").lower().split())
    return next((app for app, names in _SPOKEN.items() if said in names), None)


# ---------------------------------------------------------------- encrypted storage (Windows DPAPI) ---
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _crypt(data, protect):
    crypt32, k32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    inb = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    args = (ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(out)) if protect else \
           (ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(out))
    if not fn(*args):
        raise OSError("could not %s the stored credentials" % ("encrypt" if protect else "decrypt"))
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        k32.LocalFree(out.pbData)


def _load():
    try:
        with open(PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return json.loads(_crypt(base64.b64decode(raw["blob"]), False).decode("utf-8"))
    except Exception:
        return {}


def _save(d):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    blob = base64.b64encode(_crypt(json.dumps(d).encode("utf-8"), True)).decode("ascii")
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"v": 1, "blob": blob}, f)
    os.replace(tmp, PATH)


def get(app_id):
    with LOCK:
        return _load().get(app_id)


def connected(*ids):
    with LOCK:
        d = _load()
    return any(i in d for i in ids)


def status():
    """What the dashboard may see: which apps are connected and their non-secret fields. Never a secret."""
    with LOCK:
        d = _load()
    out = []
    for aid, a in APPS.items():
        rec = d.get(aid)
        vals = {}
        if rec:
            for key, _label, secret, _ph in a["fields"]:
                vals[key] = "" if secret else rec.get("fields", {}).get(key, "")
        steps = [{"text": one[0], "link": True} if isinstance(one, tuple) else {"text": one, "link": False} for one in a["how"]]
        out.append({"id": aid, "name": a["name"], "kind": a["kind"], "color": a["color"], "how": steps, "try": a["try"],
                    "fields": [{"key": k, "label": l, "secret": s, "placeholder": p, "optional": k in OPTIONAL.get(aid, ())} for k, l, s, p in a["fields"]],
                    "start": a.get("start"),
                    "connected": bool(rec), "values": vals, "saved": rec.get("saved") if rec else None,
                    "verified": rec.get("verified") if rec else None})
    return {"apps": out, "soon": [{"name": n, "kind": k} for n, k in SOON]}


def connect(app_id, fields):
    """Test the credentials first; keep them only if they work. Returns (ok, message)."""
    a = APPS.get(app_id)
    if not a:
        return False, "Unknown app"
    old = get(app_id) or {}
    clean = {}
    if app_id == "imap":                                       # fill in the server names from the address
        fields = dict(fields)
        domain = str(fields.get("address", "")).strip().rpartition("@")[2].lower()
        if domain in MICROSOFT:
            return False, "Outlook and Hotmail need Microsoft sign-in, which EDITH can't do yet."
        for key, host in zip(("imap_host", "smtp_host"), PROVIDERS.get(domain, ("", ""))):
            fields[key] = str(fields.get(key, "")).strip() or host
        if fields.get("address") and not (fields["imap_host"] and fields["smtp_host"]):
            return False, "I don't know the server names for that address. Open More options and type them."
    for key, label, secret, _ph in a["fields"]:
        v = str(fields.get(key, "")).strip()
        if secret and not v:
            v = old.get("fields", {}).get(key, "")       # left blank while editing: keep the saved secret
        if not v and key not in OPTIONAL.get(app_id, ()):
            return False, "%s is required" % label
        clean[key] = v.replace(" ", "") if (secret and app_id in ("gmail",)) else v
    ok, msg = _test(app_id, clean)
    if not ok:
        if app_id == "gmail" and not re.match(r"[A-Za-z]{16}$", clean["password"]):
            return False, "That isn't an app password (16 letters). Your normal Gmail password won't work."
        return False, msg
    with LOCK:
        d = _load()
        d[app_id] = {"fields": clean, "saved": datetime.now().astimezone().isoformat(timespec="seconds"), "verified": msg}
        _save(d)
    return True, msg


def disconnect(app_id):
    with LOCK:
        d = _load()
        if d.pop(app_id, None) is None:
            return False
        _save(d)
    return True


def retest(app_id):
    rec = get(app_id)
    if not rec:
        return False, "Not connected"
    return _test(app_id, rec["fields"])


# ---------------------------------------------------------------- http helper ---
def _http(url, headers=None, data=None, method=None):
    req = urllib.request.Request(url, data=data, headers=dict({"User-Agent": "EDITH"}, **(headers or {})), method=method)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def _json(url, headers=None, data=None, method=None):
    return json.loads(_http(url, headers, data, method).decode("utf-8"))


def _err(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return {401: "The service rejected these credentials (401)", 403: "Access denied (403) - check the token's permissions",
                404: "Not found (404) - check the address"}.get(exc.code, "The service answered with error %d" % exc.code)
    if isinstance(exc, imaplib.IMAP4.error):
        return "Sign-in refused. For Gmail use an app password, not your normal password."
    if isinstance(exc, (OSError, ssl.SSLError)):
        return "Could not reach the server (%s). Check the internet connection and server name." % type(exc).__name__
    return "%s: %s" % (type(exc).__name__, str(exc)[:80])


_DISCORD_HOOK = re.compile(r"^https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$")


def discord_post(text):
    url = get("discord")["fields"]["webhook"]
    if not _DISCORD_HOOK.match(url):
        raise RuntimeError("The saved Discord webhook looks wrong - connect it again")
    if len(text) > 2000:
        raise RuntimeError("Discord allows 2000 characters - that was %d" % len(text))
    body = {"content": text, "allowed_mentions": {"parse": []}}          # never pings @everyone or anyone else
    _http(url, {"Content-Type": "application/json"}, json.dumps(body).encode("utf-8"), "POST")


def _test(app_id, f):
    try:
        if app_id in ("gmail", "imap"):
            m = _imap(f, app_id)
            n = m.select("INBOX", readonly=True)[1][0].decode()
            m.logout()
            return True, "Signed in as %s (%s messages)" % (f["address"], n)
        if app_id == "gcal":
            evs = _calendar_events(f["url"], date.today(), date.today() + timedelta(days=1))
            return True, "Calendar reachable (%d event%s today)" % (len(evs), "" if len(evs) == 1 else "s")
        if app_id == "gdrive":
            return _drive_connect_test(f)
        if app_id == "slack":
            r = _json("https://slack.com/api/auth.test", {"Authorization": "Bearer " + f["token"]}, b"", "POST")
            if not r.get("ok"):
                return False, "Slack said: %s" % r.get("error", "error")
            return True, "Connected to %s as %s" % (r.get("team", "workspace"), r.get("user", "bot"))
        if app_id == "discord":
            if not _DISCORD_HOOK.match(f["webhook"]):
                return False, "That isn't a Discord webhook URL. It starts with https://discord.com/api/webhooks/"
            r = _json(f["webhook"])                      # reading the webhook's details posts nothing
            return True, "Ready to post as '%s'" % r.get("name", "webhook")
        if app_id == "jira":
            r = _json(_jira_base(f) + "/rest/api/3/myself", _jira_auth(f))
            return True, "Signed in as %s" % r.get("displayName", f["email"])
        if app_id == "github":
            r = _json("https://api.github.com/user", {"Authorization": "Bearer " + f["token"], "Accept": "application/vnd.github+json"})
            return True, "Signed in as %s" % r.get("login", "user")
    except Exception as exc:
        return False, _err(exc)
    return False, "Unknown app"


# ---------------------------------------------------------------- email ---
def _hosts(f, app_id):
    if app_id in KNOWN_HOSTS:
        return KNOWN_HOSTS[app_id]
    return f["imap_host"], f["smtp_host"]


def _imap(f, app_id):
    host, _ = _hosts(f, app_id)
    m = imaplib.IMAP4_SSL(host, 993, timeout=TIMEOUT)
    m.login(f["address"], f["password"])
    return m


def _dh(v):
    try:
        return "".join(t.decode(c or "utf-8", "replace") if isinstance(t, bytes) else t for t, c in email.header.decode_header(v or ""))
    except Exception:
        return v or ""


def _short_when(dt):
    now = datetime.now().astimezone()
    try:
        dt = dt.astimezone()
    except Exception:
        return ""
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    if dt.date() == now.date() - timedelta(days=1):
        return "Yesterday"
    return dt.strftime("%b %d").replace(" 0", " ")


_BULK_SENDER = re.compile(r"(no[-_.]?reply|do[-_.]?not[-_.]?reply|newsletter|notifications?@|mailer|marketing|promo|news@|updates?@|digest|offers?@|deals?@|bounce|info@|hello@|team@|support@)", re.I)
_BULK_SUBJECT = re.compile(r"(\d+%\s*off|\bsale\b|\bdeals?\b|newsletter|\bdigest\b|webinar|unsubscribe|\bcoupon|limited time|last chance|free shipping|\bnew arrivals?|you may also like|recommended for you|\bweekly\b.*\b(update|roundup)|\bwelcome to\b)", re.I)
_IMPORTANT_SUBJECT = re.compile(r"(urgent|asap|invoice|payment|deadline|meeting|interview|action required|offer letter|contract|security alert|"
                                r"verification code|verify your|password|appointment|reminder|due |overdue|approval|reply needed|\bimportant\b|confirm)", re.I)


def _score(headers, labels):
    """(score, is_bulk) for one message. Higher = more important."""
    name, addr = email.utils.parseaddr(_dh(headers.get("From")))
    subj = _dh(headers.get("Subject"))
    bulk = bool(headers.get("List-Unsubscribe") or headers.get("List-Id") or
                (headers.get("Precedence") or "").lower() in ("bulk", "list", "junk") or
                (headers.get("Auto-Submitted") or "no").lower() != "no")
    bulk = bulk or bool(_BULK_SENDER.search(addr or "")) or bool(_BULK_SUBJECT.search(subj))
    score = 0
    if "\\Important" in labels:
        score += 3
    if subj.lower().startswith(("re:", "fwd:", "fw:")):
        score += 2
    if _IMPORTANT_SUBJECT.search(subj):
        score += 2
    if name and not bulk:
        score += 1
    if bulk:
        score -= 5
    return score, bulk


def email_inbox(n=3, unread=True):
    """The important unread messages only. -> (rows [(sender, subject, when)], unread_count, skipped_count, account id)"""
    aid = "gmail" if connected("gmail") else "imap"
    f = get(aid)["fields"]
    m = _imap(f, aid)
    try:
        m.select("INBOX", readonly=True)
        unseen = m.search(None, "UNSEEN")[1][0].split()
        pool = unseen[-40:] if (unread and unseen) else m.search(None, "ALL")[1][0].split()[-15:]
        spec = "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE LIST-UNSUBSCRIBE LIST-ID PRECEDENCE AUTO-SUBMITTED)]%s)" % \
               (" X-GM-LABELS" if aid == "gmail" else "")
        items = []
        if pool:
            resp = m.fetch(b",".join(pool).decode(), spec)[1]
            for part in resp:
                if not isinstance(part, tuple):
                    continue
                msg = email.message_from_bytes(part[1])
                lm = re.search(rb"X-GM-LABELS \(([^)]*)\)", part[0])
                labels = lm.group(1).decode("utf-8", "replace") if lm else ""
                score, bulk = _score(msg, labels)
                name, addr = email.utils.parseaddr(_dh(msg.get("From")))
                try:
                    dt = email.utils.parsedate_to_datetime(msg.get("Date"))
                    ts = dt.timestamp()
                    when = _short_when(dt)
                except Exception:
                    ts, when = 0, ""
                items.append((score, bulk, ts, ((name or addr or "Unknown")[:28], (_dh(msg.get("Subject")) or "(no subject)")[:60], when)))
        good = sorted([i for i in items if i[0] >= 1 and not i[1]], key=lambda i: (i[0], i[2]), reverse=True)[:n]
        good.sort(key=lambda i: i[2], reverse=True)
        return [g[3] for g in good], len(unseen), len(items) - len(good), aid
    finally:
        try:
            m.logout()
        except Exception:
            pass


# ---------------------------------------------------------------- contacts (learned from your own mailbox) ---
CONTACTS = os.path.join(HERE, "data", "contacts.json")
_NOISE = re.compile(r"(no[-_.]?reply|do[-_.]?not[-_.]?reply|newsletter|notifications?@|mailer-daemon|bounce|marketing|@.*\.(?:mailchimp|sendgrid)\.)", re.I)


def _read_contacts():
    try:
        with open(CONTACTS, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"built": 0, "people": {}}


def _write_contacts(d):
    os.makedirs(os.path.dirname(CONTACTS), exist_ok=True)
    tmp = CONTACTS + ".tmp"                               # written to a temp file first so a crash can't leave half a file
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, CONTACTS)


def _sent_folder(m):
    try:
        for line in m.list()[1]:
            ln = line.decode("utf-8", "replace")
            if "\\Sent" in ln:
                return re.search(r'"([^"]*)"\s*$|\s(\S+)$', ln).group(1) or re.search(r'"([^"]*)"\s*$|\s(\S+)$', ln).group(2)
    except Exception:
        pass
    return None


def build_contacts(limit=250):
    """Scan the last messages in Sent (recipients) and Inbox (senders) and remember who writes to whom."""
    aid = "gmail" if connected("gmail") else "imap"
    f = get(aid)["fields"]
    me = f["address"].lower()
    people = {}

    def add(name, addr, weight):
        addr = (addr or "").lower().strip()
        if "@" not in addr or addr == me or _NOISE.search(addr):
            return
        p = people.setdefault(addr, {"name": "", "n": 0})
        p["n"] += weight
        name = _dh(name).strip().strip('"')
        if name and name.lower() != addr and len(name) > len(p["name"]) and "@" not in name:
            p["name"] = name

    m = _imap(f, aid)
    try:
        for folder, hdr, weight in ((_sent_folder(m), "TO CC", 3), ("INBOX", "FROM", 1)):
            if not folder:
                continue
            try:
                if m.select('"%s"' % folder if " " in folder else folder, readonly=True)[0] != "OK":
                    continue
                ids = m.search(None, "ALL")[1][0].split()[-limit:]
                if not ids:
                    continue
                resp = m.fetch(b",".join(ids).decode(), "(BODY.PEEK[HEADER.FIELDS (%s)])" % hdr)[1]
                for part in resp:
                    if isinstance(part, tuple):
                        msg = email.message_from_bytes(part[1])
                        vals = []
                        for h in hdr.split():
                            vals += msg.get_all(h.title()) or []
                        for name, addr in email.utils.getaddresses([_dh(v) for v in vals]):
                            add(name, addr, weight)
            except Exception:
                continue
    finally:
        try:
            m.logout()
        except Exception:
            pass
    d = {"built": time.time(), "people": people}
    _write_contacts(d)
    return d


def contacts(max_age=12 * 3600):
    d = _read_contacts()
    if time.time() - d.get("built", 0) > max_age and connected("gmail", "imap"):
        try:
            d = build_contacts()
        except Exception:
            pass
    return d


def remember_contact(name, addr):
    d = _read_contacts()
    p = d.setdefault("people", {}).setdefault(addr.lower(), {"name": "", "n": 0})
    p["n"] += 5
    if name and "@" not in name and not p["name"]:
        p["name"] = name
    _write_contacts(d)


def find_contact(query):
    """'Alex' -> [(address, display name)] best first. Matches the display name or the start of the address."""
    q = re.sub(r"[^a-z0-9 ]", "", (query or "").lower()).strip()
    if not q:
        return []
    out = []
    for addr, p in contacts().get("people", {}).items():
        nm = re.sub(r"[^a-z0-9 ]", "", p.get("name", "").lower())
        toks = nm.split()
        local = re.split(r"[._\-+0-9]", addr.split("@")[0])
        if nm == q:
            sc = 100
        elif toks and toks[0] == q.split()[0] and (len(q.split()) == 1 or all(t in toks for t in q.split())):
            sc = 80
        elif q.split()[0] in toks:
            sc = 50
        elif local and local[0] == q.split()[0]:
            sc = 40
        elif nm.startswith(q) or addr.startswith(q):
            sc = 30
        else:
            continue
        out.append((sc + min(p.get("n", 0), 40) / 10.0, addr, p.get("name", "")))
    out.sort(reverse=True)
    return [(a, n) for _s, a, n in out]


def email_send(to, subject, body):
    aid = "gmail" if connected("gmail") else "imap"
    f = get(aid)["fields"]
    _, smtp = _hosts(f, aid)
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = f["address"], to, subject or "(no subject)"
    msg.set_content(body)
    with smtplib.SMTP_SSL(smtp, 465, timeout=TIMEOUT, context=ssl.create_default_context()) as s:
        s.login(f["address"], f["password"])
        s.send_message(msg)


# ---------------------------------------------------------------- calendar (iCal link) ---
def _unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def _dt(val, params):
    """-> (datetime-or-date, all_day)"""
    val = val.strip()
    if "VALUE=DATE" in params.upper() or re.fullmatch(r"\d{8}", val):
        return datetime.strptime(val[:8], "%Y%m%d").date(), True
    z = val.endswith("Z")
    d = datetime.strptime(val.rstrip("Z"), "%Y%m%dT%H%M%S")
    if z:
        from datetime import timezone
        return d.replace(tzinfo=timezone.utc).astimezone(), False
    m = re.search(r"TZID=([^;:]+)", params, re.I)
    if m:
        try:
            from zoneinfo import ZoneInfo
            return d.replace(tzinfo=ZoneInfo(m.group(1))).astimezone(), False
        except Exception:
            pass
    return d.astimezone(), False


def _parse_events(text):
    events, cur = [], None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {"ex": []}
        elif line == "END:VEVENT" and cur is not None:
            if "start" in cur:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            head, val = line.split(":", 1)
            name, _, params = head.partition(";")
            name = name.upper()
            try:
                if name == "DTSTART":
                    cur["start"], cur["allday"] = _dt(val, params)
                elif name == "DTEND":
                    cur["end"], _ = _dt(val, params)
                elif name == "SUMMARY":
                    cur["title"] = val.replace("\\,", ",").replace("\\n", " ").replace("\\;", ";")
                elif name == "RRULE":
                    cur["rrule"] = dict(p.split("=", 1) for p in val.split(";") if "=" in p)
                elif name == "EXDATE":
                    for v in val.split(","):
                        cur["ex"].append(_dt(v, params)[0])
                elif name == "STATUS" and val.upper() == "CANCELLED":
                    cur["cancelled"] = True
            except Exception:
                pass
    return events


_DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def _occurs_on(ev, day):
    st = ev["start"]
    sd = st if isinstance(st, date) and not isinstance(st, datetime) else st.date()
    r = ev.get("rrule")
    if not r:
        ed = ev.get("end")
        if ed is None:
            return sd == day
        edd = ed if isinstance(ed, date) and not isinstance(ed, datetime) else ed.date()
        if ev.get("allday"):
            return sd <= day < edd
        return sd <= day <= edd and not (edd == day and ed.hour == 0 and ed.minute == 0 and edd != sd)
    if day < sd:
        return False
    until = r.get("UNTIL")
    if until:
        try:
            u = _dt(until, "")[0]
            ud = u if not isinstance(u, datetime) else u.date()
            if day > ud:
                return False
        except Exception:
            pass
    iv = int(r.get("INTERVAL", 1) or 1)
    fq = r.get("FREQ")
    ok = False
    if fq == "DAILY":
        ok = (day - sd).days % iv == 0
    elif fq == "WEEKLY":
        days = [x[-2:] for x in r.get("BYDAY", "").split(",") if x] or [_DAYS[sd.weekday()]]
        wk = ((day - timedelta(days=day.weekday())) - (sd - timedelta(days=sd.weekday()))).days // 7
        ok = _DAYS[day.weekday()] in days and wk % iv == 0
    elif fq == "MONTHLY":
        ok = day.day == sd.day and ((day.year - sd.year) * 12 + day.month - sd.month) % iv == 0
    elif fq == "YEARLY":
        ok = (day.month, day.day) == (sd.month, sd.day) and (day.year - sd.year) % iv == 0
    if ok:
        for x in ev["ex"]:
            xd = x if not isinstance(x, datetime) else x.date()
            if xd == day:
                return False
    return ok


def _calendar_events(url, d0, d1):
    """Events from day d0 up to (not including) d1 -> [(datetime-or-None, title, minutes, allday)] sorted."""
    text = _http(url.replace("webcal://", "https://")).decode("utf-8", "replace")
    out = []
    for ev in _parse_events(text):
        if ev.get("cancelled"):
            continue
        day = d0
        while day < d1:
            if _occurs_on(ev, day):
                st = ev["start"]
                if ev.get("allday"):
                    out.append((datetime.combine(day, datetime.min.time()).astimezone(), ev.get("title", "(no title)"), 0, True))
                else:
                    start = datetime.combine(day, st.time().replace(tzinfo=None)).astimezone() if ev.get("rrule") else st
                    mins = int((ev["end"] - st).total_seconds() // 60) if ev.get("end") else 0
                    out.append((start, ev.get("title", "(no title)"), mins, False))
            day += timedelta(days=1)
    out.sort(key=lambda e: (not e[3], e[0]))
    return out


def calendar_day(offset=0):
    f = get("gcal")["fields"]
    d = date.today() + timedelta(days=offset)
    evs = _calendar_events(f["url"], d, d + timedelta(days=1))
    rows = []
    for start, title, mins, allday in evs[:5]:
        if allday:
            rows.append(("All day", title[:44], ""))
        else:
            dur = "%d min" % mins if mins < 60 else ("%g h" % round(mins / 60.0, 1))
            rows.append((start.strftime("%H:%M"), title[:44], dur))
    return rows, len(evs), d


# ---------------------------------------------------------------- Slack ---
def _slack(method, token, **params):
    r = _json("https://slack.com/api/" + method, {"Authorization": "Bearer " + token,
              "Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(params).encode(), "POST")
    if not r.get("ok"):
        raise RuntimeError("Slack: %s" % r.get("error", "error"))
    return r


def _slack_channel_id(token, name):
    name = name.lstrip("#").lower()
    cur = ""
    for _ in range(6):
        r = _slack("conversations.list", token, limit=200, types="public_channel,private_channel", exclude_archived="true", cursor=cur)
        for c in r.get("channels", []):
            if c.get("name", "").lower() == name:
                return c["id"]
        cur = (r.get("response_metadata") or {}).get("next_cursor", "")
        if not cur:
            break
    raise RuntimeError("Slack: channel #%s not found (is the bot invited?)" % name)


def slack_recent(channel=None):
    f = get("slack")["fields"]
    ch = (channel or f.get("channel") or "general").lstrip("#")
    tok = f["token"]
    cid = _slack_channel_id(tok, ch)
    msgs = _slack("conversations.history", tok, channel=cid, limit=5).get("messages", [])
    users = {}
    rows = []
    for m in msgs:
        uid = m.get("user") or m.get("bot_id") or ""
        if uid and uid not in users:
            try:
                u = _slack("users.info", tok, user=uid)["user"]
                users[uid] = u.get("real_name") or u.get("name") or uid
            except Exception:
                users[uid] = m.get("username") or "Someone"
        text = re.sub(r"<@(\w+)>", "@someone", m.get("text", "")).replace("\n", " ")
        rows.append((users.get(uid, "Someone")[:16], text[:90]))
    return rows, ch


def slack_post(text, channel=None):
    f = get("slack")["fields"]
    ch = (channel or f.get("channel") or "general").lstrip("#")
    _slack("chat.postMessage", f["token"], channel=_slack_channel_id(f["token"], ch), text=text)


# ---------------------------------------------------------------- Jira / GitHub ---
def _jira_base(f):
    s = f["site"].strip().replace("https://", "").replace("http://", "").strip("/")
    return "https://" + s


def _jira_auth(f):
    tok = base64.b64encode(("%s:%s" % (f["email"], f["token"])).encode()).decode()
    return {"Authorization": "Basic " + tok, "Accept": "application/json"}


def jira_issues():
    f = get("jira")["fields"]
    q = urllib.parse.urlencode({"jql": "assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC",
                                "fields": "summary,status", "maxResults": 5})
    r = _json(_jira_base(f) + "/rest/api/3/search/jql?" + q, _jira_auth(f))
    return [(i["key"], (i["fields"].get("summary") or "")[:48], (i["fields"].get("status") or {}).get("name", "")) for i in r.get("issues", [])]


def github_issues():
    f = get("github")["fields"]
    r = _json("https://api.github.com/issues?filter=assigned&state=open&per_page=5&sort=updated",
              {"Authorization": "Bearer " + f["token"], "Accept": "application/vnd.github+json"})
    rows = []
    for i in r:
        repo = (i.get("repository") or {}).get("name", "")
        kind = "PR" if "pull_request" in i else "Issue"
        rows.append(("%s#%s" % (repo, i.get("number")), (i.get("title") or "")[:48], kind))
    return rows


# ---------------------------------------------------------------- Google Drive (read only, OAuth in your own browser) ---
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
_DRIVE_TOKEN = {"tok": "", "exp": 0.0}


def _form(url, params):
    return json.loads(_http(url, {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(params).encode(), "POST").decode("utf-8"))


def _drive_sign_in(f):
    """The standard installed-app sign-in: Google's own page opens in your browser, you press Allow, and Google sends a one-time code back
    to a tiny local web page (127.0.0.1) that is open only until it arrives. Nothing is typed here; only a refresh token is kept (encrypted)."""
    import hashlib
    import http.server
    import secrets
    import webbrowser
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" in q or "error" in q:
                got["code"] = (q.get("code") or [""])[0]
                got["error"] = (q.get("error") or [""])[0]
                got["state"] = (q.get("state") or [""])[0]
                body = b"<html><body style='font-family:Segoe UI;background:#000;color:#fff;text-align:center;padding-top:20vh'><h2>EDITH is connected to Google Drive.</h2><p>You can close this tab.</p></body></html>"
            else:
                body = b"<html><body>Waiting...</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    srv.timeout = 5
    redirect = "http://127.0.0.1:%d" % srv.server_address[1]
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": f["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": DRIVE_SCOPE, "code_challenge": challenge,
        "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent", "state": state})
    webbrowser.open(url)
    end = time.time() + 240
    try:
        while time.time() < end and "code" not in got:
            srv.handle_request()
    finally:
        srv.server_close()
    if got.get("error"):
        raise ValueError("Google said: %s" % got["error"])
    if not got.get("code") or got.get("state") != state:
        raise ValueError("The Google sign-in was not finished in time. Press Connect and try again.")
    r = _form("https://oauth2.googleapis.com/token", {"code": got["code"], "client_id": f["client_id"], "client_secret": f["client_secret"],
                                                       "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier})
    if not r.get("refresh_token"):
        raise ValueError("Google did not give a refresh token. Remove EDITH at myaccount.google.com/permissions and connect again.")
    f["refresh_token"] = r["refresh_token"]
    _DRIVE_TOKEN["tok"], _DRIVE_TOKEN["exp"] = r.get("access_token", ""), time.time() + int(r.get("expires_in", 3000)) - 60


def _drive_token(f):
    if _DRIVE_TOKEN["tok"] and time.time() < _DRIVE_TOKEN["exp"]:
        return _DRIVE_TOKEN["tok"]
    r = _form("https://oauth2.googleapis.com/token", {"client_id": f["client_id"], "client_secret": f["client_secret"],
                                                       "refresh_token": f["refresh_token"], "grant_type": "refresh_token"})
    _DRIVE_TOKEN["tok"], _DRIVE_TOKEN["exp"] = r["access_token"], time.time() + int(r.get("expires_in", 3000)) - 60
    return _DRIVE_TOKEN["tok"]


def _drive_connect_test(f):
    try:
        if not f.get("refresh_token"):
            _drive_sign_in(f)
        tok = _drive_token(f)
        r = _json("https://www.googleapis.com/drive/v3/about?fields=user(emailAddress,displayName)", {"Authorization": "Bearer " + tok})
        return True, "Connected to Google Drive as %s" % (r.get("user", {}).get("emailAddress") or "your account")
    except ValueError as exc:
        return False, str(exc)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401):
            f.pop("refresh_token", None)
            return False, "Google refused the sign-in (%d). Check the Client ID and secret, then press Connect again." % exc.code
        if exc.code == 403:
            return False, "Google Drive API is not turned on for that project (403). Enable it in APIs & Services > Library."
        return False, _err(exc)


_DRIVE_KINDS = {"document": "application/vnd.google-apps.document", "spreadsheet": "application/vnd.google-apps.spreadsheet",
                "presentation": "application/vnd.google-apps.presentation", "folder": "application/vnd.google-apps.folder",
                "pdf": "application/pdf"}
DRIVE_LABEL = {"application/vnd.google-apps.document": "Google Doc", "application/vnd.google-apps.spreadsheet": "Google Sheet",
               "application/vnd.google-apps.presentation": "Google Slides", "application/vnd.google-apps.folder": "Folder", "application/pdf": "PDF"}


def drive_search(words, kind="", after="", before="", limit=6):
    """Read-only search of your Drive. Returns a list of dicts (name, mime, modified, url). Nothing is changed or downloaded."""
    rec = get("gdrive")
    if not rec:
        raise LookupError("not connected")
    f = rec["fields"]
    esc = lambda w: w.replace("\\", "\\\\").replace("'", "\\'")
    parts = ["trashed = false"]
    for w in [w for w in words if isinstance(w, str) and w.strip()][:6]:
        parts.append("fullText contains '%s'" % esc(w.strip()))
    if kind in _DRIVE_KINDS:
        parts.append("mimeType = '%s'" % _DRIVE_KINDS[kind])
    elif kind == "image":
        parts.append("mimeType contains 'image/'")
    if re.match(r"^\d{4}-\d{2}-\d{2}$", after or ""):
        parts.append("modifiedTime > '%sT00:00:00'" % after)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", before or ""):
        parts.append("modifiedTime < '%sT23:59:59'" % before)
    params = {"q": " and ".join(parts), "pageSize": str(limit), "fields": "files(id,name,mimeType,modifiedTime,webViewLink)",
              "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
    if len(parts) == 1 or not words:
        params["orderBy"] = "modifiedTime desc"
    data = _json("https://www.googleapis.com/drive/v3/files?" + urllib.parse.urlencode(params), {"Authorization": "Bearer " + _drive_token(f)})
    out = []
    for x in data.get("files", []):
        out.append({"name": x.get("name", ""), "mime": x.get("mimeType", ""), "modified": (x.get("modifiedTime") or "")[:10],
                    "url": x.get("webViewLink") or "https://drive.google.com/file/d/%s/view" % x.get("id")})
    return out

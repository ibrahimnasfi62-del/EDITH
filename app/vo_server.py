"""Tiny local web server on 127.0.0.1 for the dashboard.

It only answers the loopback address, checks the Host header, and requires a random per-run
token (embedded in the page it serves) plus a same-origin request for every /api call, so no other
web page or program can read or change the history. Nothing is sent to the internet.
"""
import json
import mimetypes
import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import vo_bench
import vo_claude
import vo_past
import vo_connect
import vo_daily
import vo_style
import vo_lang
import vo_myapps
import vo_store
import vo_user
import vo_web

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
STATIC_OK = {"app.css", "app.js", "favicon.ico", "sky.png"}


def engine_info():
    """What is answering and listening right now, for the control app."""
    here = os.path.dirname(os.path.abspath(__file__))
    return {"brain": "claude" if vo_claude.available() else "local",
            "brainChoice": "local" if vo_claude.mode() == "local" else "auto",
            "search": "none" if vo_web.local_only() else vo_web.engine(),
            "graphics": os.path.isdir(os.path.join(here, "gpu_libs", "nvidia")),
            "speechModels": [m for m in ("small", "medium") if os.path.isfile(os.path.join(here, "models", m, "model.bin"))],
            "wake": os.path.isfile(os.path.join(here, "models", "small", "model.bin"))}


class DashboardServer:
    def __init__(self, store, status_fn, nav_fn=None, preferred_port=47615):
        self.store = store
        self.status_fn = status_fn          # () -> dict of live state for /api/status
        self.token = secrets.token_urlsafe(24)
        self.nav_seq = 0
        self.nav_page = "home"
        self.nav_fn = nav_fn
        self.httpd = None
        for port in (preferred_port, 0):
            try:
                self.httpd = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
                break
            except OSError:
                continue
        if self.httpd is None:
            raise RuntimeError("could not open a local port")
        self.port = self.httpd.server_address[1]
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="dashboard-server",
                                       daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass

    def request_nav(self, page):
        self.nav_page = page
        self.nav_seq += 1

    def url(self, page="home"):
        return "http://127.0.0.1:%d/#/%s" % (self.port, page)

    # ------------------------------------------------------------------------------
    def _handler(self):
        srv = self

        class H(BaseHTTPRequestHandler):
            server_version = "VoiceNotch"
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):  # keep the console quiet
                pass

            # -- guards --
            def _local_only(self):
                if self.client_address[0] != "127.0.0.1":
                    return False
                host = (self.headers.get("Host") or "").lower()
                return host in ("127.0.0.1:%d" % srv.port, "localhost:%d" % srv.port)

            def _same_origin(self):
                origin = self.headers.get("Origin")
                if origin and origin not in ("http://127.0.0.1:%d" % srv.port,
                                             "http://localhost:%d" % srv.port):
                    return False
                site = self.headers.get("Sec-Fetch-Site")
                if site and site not in ("same-origin", "none"):
                    return False
                return True

            def _send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
                if isinstance(body, (dict, list)):
                    body = json.dumps(body, ensure_ascii=False).encode("utf-8")
                elif isinstance(body, str):
                    body = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _api_ok(self):
                if not self._local_only() or not self._same_origin():
                    self._send(403, {"error": "forbidden"})
                    return False
                tok = self.headers.get("X-VoiceNotch-Token", "")
                if not secrets.compare_digest(tok, srv.token):
                    self._send(403, {"error": "forbidden"})
                    return False
                return True

            def _json_body(self):
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 100000:
                        return {}
                    return json.loads(self.rfile.read(n) or b"{}")
                except Exception:
                    return {}

            # -- verbs --
            def do_GET(self):
                if not self._local_only():
                    return self._send(403, {"error": "forbidden"})
                u = urlparse(self.path)
                path = u.path
                if path in ("/", "/index.html"):
                    with open(os.path.join(WEB_DIR, "index.html"), "r", encoding="utf-8") as f:
                        html = f.read().replace("__TOKEN__", srv.token)
                    return self._send(200, html, "text/html; charset=utf-8")
                if path.startswith("/api/"):
                    if not self._api_ok():
                        return
                    if path == "/api/history":
                        items = srv.store.history()
                        return self._send(200, {"entries": items, "total": len(items)})
                    if path == "/api/insights":
                        return self._send(200, vo_style.insights(srv.store.history()))
                    if path == "/api/settings":
                        return self._send(200, srv.store.settings())
                    if path == "/api/routines":
                        import vo_agent
                        vo_agent._start_menu_app("")
                        return self._send(200, {"routines": [dict(r, missing=[i for i in r["items"] if vo_daily.resolve(i) is None]) for r in vo_daily.routines()],
                                                "apps": sorted(os.path.basename(p)[:-4] for k, p in vo_agent._LNKS.items() if k != "_" and "uninstall" not in k)})
                    if path == "/api/problems":
                        return self._send(200, {"problems": vo_daily.problems()[::-1]})
                    if path == "/api/languages":
                        return self._send(200, {"languages": vo_lang.options()})
                    if path == "/api/profile":
                        d = vo_user.load()
                        return self._send(200, {k: d[k] for k in ("dictionary", "replacements", "polish", "styles", "name", "memories")})
                    if path == "/api/reminders":
                        return self._send(200, {"reminders": [dict(r, label=vo_user.when_label(r["due"])) for r in vo_user.pending_reminders()],
                                                "notes": vo_user.read_notes()[-30:][::-1],
                                                "todo": [{"id": i["id"], "text": i["text"]} for i in vo_bench.load_todo() if not i.get("done")]})
                    if path == "/api/connections":
                        return self._send(200, vo_connect.status())
                    if path == "/api/claude-apps":
                        return self._send(200, vo_myapps.state())
                    if path == "/api/status":
                        st = dict(srv.status_fn())
                        st["nav"] = {"seq": srv.nav_seq, "page": srv.nav_page}
                        st["settings"] = srv.store.settings()
                        st["hotkeys"] = {k: v["label"] for k, v in vo_store.HOTKEYS.items()}
                        st["engine"] = engine_info()
                        return self._send(200, st)
                    return self._send(404, {"error": "not found"})
                name = path.lstrip("/")
                if name in STATIC_OK:
                    fp = os.path.join(WEB_DIR, name)
                    if os.path.isfile(fp):
                        ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
                        with open(fp, "rb") as f:
                            return self._send(200, f.read(), ctype)
                self._send(404, {"error": "not found"})

            def do_DELETE(self):
                u = urlparse(self.path)
                if u.path.startswith("/api/reminders/"):
                    if not self._api_ok():
                        return
                    return self._send(200, {"ok": vo_user.delete_reminder(u.path.rsplit("/", 1)[-1])})
                if u.path.startswith("/api/connections/"):
                    if not self._api_ok():
                        return
                    ok = vo_connect.disconnect(u.path.rsplit("/", 1)[-1])
                    return self._send(200, {"ok": ok, "status": vo_connect.status()})
                if u.path.startswith("/api/history/"):
                    if not self._api_ok():
                        return
                    entry_id = u.path.rsplit("/", 1)[-1]
                    entry = next((i for i in srv.store.history() if i.get("id") == entry_id), None)
                    ok = srv.store.delete_entry(entry_id)
                    if ok and entry:
                        vo_past.forget(srv.store.dir, entry)
                    return self._send(200 if ok else 404, {"deleted": ok})
                self._send(404, {"error": "not found"})

            def do_POST(self):
                u = urlparse(self.path)
                if u.path == "/api/settings":
                    if not self._api_ok():
                        return
                    body = self._json_body()
                    if body.get("brain") in ("auto", "local"):
                        vo_claude.set_brain(body["brain"])
                    if body.get("speechDevice") == "auto":          # trying the graphics card again after a failure
                        try:
                            os.remove(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "gpu_trying.txt"))
                        except OSError:
                            pass
                    cur = srv.store.update_settings(body)
                    return self._send(200, cur)
                if u.path == "/api/routines":
                    if not self._api_ok():
                        return
                    body = self._json_body()
                    if body.get("remove"):
                        vo_daily.remove_routine(str(body["remove"]))
                        return self._send(200, {"ok": True})
                    missing = vo_daily.save_routine(body.get("name"), body.get("items") if isinstance(body.get("items"), list) else [])
                    return self._send(200, {"ok": missing is not None, "missing": missing or []})
                if u.path == "/api/problems":
                    if not self._api_ok():
                        return
                    vo_daily.remove_problem(str(self._json_body().get("remove") or ""))
                    return self._send(200, {"ok": True})
                if u.path == "/api/todo":
                    if not self._api_ok():
                        return
                    body = self._json_body()
                    if body.get("add"):
                        vo_bench.add(body["add"])
                    elif body.get("id"):
                        vo_bench.tick(str(body["id"]), bool(body.get("done", True)))
                    return self._send(200, {"ok": True})
                if u.path == "/api/profile":
                    if not self._api_ok():
                        return
                    d = vo_user.update_profile(self._json_body())
                    return self._send(200, {k: d[k] for k in ("dictionary", "replacements", "polish", "styles", "name", "memories")})
                if u.path == "/api/claude-apps":
                    if not self._api_ok():
                        return
                    return self._send(200, vo_myapps.set_on(bool(self._json_body().get("on"))))
                if u.path.startswith("/api/connections/"):
                    if not self._api_ok():
                        return
                    parts = u.path.split("/")
                    app_id, verb = (parts[3] if len(parts) > 3 else ""), (parts[4] if len(parts) > 4 else "save")
                    if app_id == "identify":                  # something pasted: which app is it for?
                        return self._send(200, vo_connect.identify(self._json_body().get("text")))
                    if verb == "open":                        # a step's page, in your own browser, where you're signed in
                        url = vo_connect.link(app_id, self._json_body().get("step"))
                        if url:
                            webbrowser.open(url)
                        return self._send(200, {"ok": bool(url)})
                    if verb == "test":
                        ok, msg = vo_connect.retest(app_id)
                    elif verb == "save":
                        ok, msg = vo_connect.connect(app_id, self._json_body().get("fields") or {})
                    else:
                        return self._send(404, {"error": "not found"})
                    return self._send(200, {"ok": ok, "message": msg, "status": vo_connect.status()})
                if u.path == "/api/open":
                    if not self._api_ok():
                        return
                    page = (parse_qs(u.query).get("page") or ["home"])[0]
                    srv.request_nav(page)
                    return self._send(200, {"ok": True})
                self._send(404, {"error": "not found"})

            def do_OPTIONS(self):  # no CORS: preflights are refused
                self._send(403, {"error": "forbidden"})

        return H

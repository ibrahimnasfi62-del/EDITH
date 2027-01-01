"""Voice Notch: a black bar at the top of the screen (hold alt+control to dictate into any
window) plus a dashboard window that shows the saved dictations.  Standard library only.

Start with:  pythonw main.py          (or double-click "Start Voice Notch.bat")
Check mode:  python main.py --screenshot shots\\now.png [--page history] [--empty]
"""
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "libs"))       # what setup fetched

import vo_store  # noqa: E402

DATA_DIR = os.path.join(HERE, "data")


def arg_value(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def demo_entries():
    """Sample dictations, used only for check pictures (never written to the real history)."""
    now = datetime.now().astimezone()
    rows = [
        (3, "Notepad", "Remember to send the project update to the team before noon. "),
        (41, "Google Chrome", "Looking for a quiet place to work near the station with good coffee. "),
        (190, "Microsoft Teams", "Sounds good, I will join the call in five minutes and share my screen. "),
        (60 * 26, "Word", "The quarterly report shows steady growth across all regions, with the strongest "
                          "results in the north. We recommend keeping the current plan for the next two "
                          "quarters, reviewing the budget in March, and revisiting hiring once the new "
                          "product line has had time to settle in the market. Please share any feedback "
                          "with the finance group before the end of the week. "),
        (60 * 52, "Visual Studio Code", "Add a short comment explaining why the retry is needed here. "),
        (60 * 24 * 3, "Slack", "Thanks everyone, the release went out without any problems. "),
    ]
    out = []
    for i, (mins, app, text) in enumerate(rows):
        t = now - timedelta(minutes=mins) if mins < 60 * 24 * 2 else now - timedelta(minutes=mins)
        out.append({"id": "demo%02d" % i, "time": t.isoformat(timespec="seconds"), "app": app,
                    "text": text.strip(), "durationMs": 4000 + i * 700})
    return out


def run_screenshot(path):
    """Check mode: no bar window, no microphone. Serves the dashboard, takes a picture of it with
    headless Edge, and also writes a picture of every bar state next to it."""
    import json
    import vo_app
    import vo_server
    import vo_bar
    import vo_history

    out = os.path.abspath(path)
    out_dir = os.path.dirname(out)
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="vn-shot-")
    store = vo_store.Store(os.path.join(tmp, "data"))
    if "--empty" not in sys.argv:
        with open(store.history_path, "w", encoding="utf-8") as f:
            json.dump(demo_entries(), f)
    theme = arg_value("--theme", "light")
    store.update_settings({"theme": theme})
    page = arg_value("--page", "home")
    server = vo_server.DashboardServer(store, lambda: {"state": "idle", "ready": True, "enabled": True,
                                                       "hotkeyLabel": ["alt", "control"]}, preferred_port=0)
    server.start()
    code = 1
    try:
        # bar pictures (all states)
        keys = ["alt", "control"]
        t0 = time.monotonic()
        states = {
            "idle": {"mode": "idle", "text": "", "keys": keys, "wave": [], "since": 0},
            "listening": {"mode": "listening", "text": "release to type", "keys": keys,
                          "wave": [2, 3, 5, 9, 14, 11, 6, 4, 8, 13, 17, 12, 7, 5, 3, 6, 10, 15, 9, 5, 3, 2, 4, 8, 12, 7],
                          "since": 0},
            "transcribing": {"mode": "transcribing", "text": "transcribing", "keys": keys, "wave": [], "since": 0},
            "tooshort": {"mode": "message", "text": "hold a little longer", "keys": keys, "wave": [], "since": 0},
            "error-mic": {"mode": "error", "text": "No microphone found", "keys": keys, "wave": [], "since": 0},
            "error-speech": {"mode": "error", "text": "No speech detected", "keys": keys, "wave": [], "since": 0},
        }
        base = os.path.splitext(os.path.basename(out))[0]
        for name, view in states.items():
            vo_bar.render_png(view, os.path.join(out_dir, "bar-%s.png" % name), scale=2.0,
                              t=(0.9 if name != "transcribing" else 0.35))
        edge = vo_app.find_edge()
        if not edge:
            print("Edge not found")
            return 1
        shots = [(out, page)]
        if "--all" in sys.argv:
            shots = [(os.path.join(out_dir, "page-%s-%s.png" % (p, theme)), p)
                     for p in ("home", "insights", "history", "dictation", "agent", "apps", "settings")]
        for dest, pg in shots:
            profile = tempfile.mkdtemp(prefix="vn-edge-")
            if os.path.exists(dest):
                os.remove(dest)
            subprocess.run([edge, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            "--user-data-dir=" + profile, "--no-first-run",
                            "--window-size=1180,780", "--virtual-time-budget=6000",
                            "--screenshot=" + dest, server.url(pg)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
            shutil.rmtree(profile, ignore_errors=True)
            print(dest, os.path.isfile(dest))
        code = 0 if all(os.path.isfile(d) for d, _ in shots) else 1
    finally:
        server.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    return code


def main():
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)      # 1 ms system timer: the 16 ms animation timer then really fires every ~16 ms (default rounds to ~31 ms)
    except Exception:
        pass
    shot = arg_value("--screenshot")
    if shot:
        return run_screenshot(shot)

    import vo_win as w
    w.make_dpi_aware()
    mutex = w.kernel32.CreateMutexW(None, False, "Local\\VoiceNotchSingleInstance")
    already = ctypes.get_last_error() == w.ERROR_ALREADY_EXISTS
    import vo_app
    import vo_bar
    import vo_history
    import vo_server

    os.makedirs(DATA_DIR, exist_ok=True)
    port_file = os.path.join(DATA_DIR, "port.txt")
    if already:
        # already running: just bring the dashboard up
        try:
            port = int(open(port_file).read().strip())
            edge = vo_app.find_edge()
            if edge:
                subprocess.Popen([edge, "--app=http://127.0.0.1:%d/#/home" % port,
                                  "--user-data-dir=" + os.path.join(DATA_DIR, "dashboard-profile"),
                                  "--window-size=1180,780"])
        except Exception:
            pass
        return 0

    store = vo_store.Store(DATA_DIR)
    try:                                           # keep the log from growing for ever: start a fresh one past 1 MB
        _lp = os.path.join(DATA_DIR, "voicenotch.log")
        if os.path.getsize(_lp) > 1024 * 1024:
            os.replace(_lp, _lp + ".old")
    except OSError:
        pass
    ctl = vo_app.Controller(store, DATA_DIR, os.path.join(DATA_DIR, "voicenotch.log"))
    server = vo_server.DashboardServer(store, ctl.status)
    ctl.server = server
    server.start()
    with open(port_file, "w") as f:
        f.write(str(server.port))
    ctl.helper.start()
    bar = vo_bar.BarWindow(ctl)
    ctl.bar = bar
    import vo_viewer
    vo_viewer.HOST[0] = (bar, ctl.log)               # the 3D view stretches out of the bar
    bar.create()
    hist = vo_history.HistoryWindow(ctl)
    ctl.history_bar = hist
    hist.create()
    import vo_dictpill
    pill = vo_dictpill.PillWindow(ctl)
    ctl.pill = pill
    pill.create()
    import threading as _th
    _th.Thread(target=ctl.health_check, name="health", daemon=True).start()
    ctl.watch_plan()
    import vo_draw
    draw = vo_draw.DrawWindow(ctl)
    ctl.draw = draw
    draw.create()
    ctl.log("started, dashboard on port %d" % server.port)
    if "--open" in sys.argv:
        ctl.open_dashboard(arg_value("--page", "home"))
    try:
        bar.run()
    finally:
        ctl.quit()
        try:
            os.remove(port_file)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

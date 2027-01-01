"""Controller: hotkey watching, the speech helper, typing the result, history, dashboard window."""
import vo_status
import collections
import ctypes
import os
import queue
import re
import random
import subprocess
import sys
import threading
import time

import vo_agent
import vo_bar
import vo_bench
import vo_parts
import vo_claude
import vo_connect
import vo_daily
import vo_web
import vo_style
import vo_lang
import vo_user
import vo_music
import vo_notes
import vo_wake
import vo_voice
import vo_store
import vo_win as w

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_HOLD_S = 0.35            # shorter holds are ignored
MESSAGE_S = 1.8              # how long a short message stays on the bar
ERROR_S = 2.6
TRANSCRIBE_TIMEOUT_S = 14.0
CARD_S = 60.0                # an answer card stays this long unless dismissed (Esc / click)
WAVE_TICK_S = 0.058          # the original shifts one waveform bar every 58 ms
WAVE_MIN, WAVE_MAX = 2.0, 26.0

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_edge():
    for p in EDGE_PATHS:
        if os.path.isfile(p):
            return p
    return None


def capitalise_first(text):
    text = text.strip()
    for i, ch in enumerate(text):
        if ch.isalpha():
            return text[:i] + ch.upper() + text[i + 1:]
        if not ch.isspace() and not ch in "\"'([{":
            break
    return text


class SpeechHelper:
    """Runs speech_helper.ps1 and turns its stdout lines into queue events."""

    def __init__(self, events):
        self.events = events
        self.proc = None
        self.ready = False
        self.dead = False

    def start(self, engine=None):
        flags = 0x08000000  # CREATE_NO_WINDOW
        whisper = os.path.join(HERE, "whisper_helper.py")
        use_whisper = engine != "windows" and os.path.isfile(os.path.join(HERE, "models", "small", "model.bin"))
        self.engine = "whisper" if use_whisper else "windows"
        self.ready = False
        self.dead = False
        if use_whisper:
            py = os.path.join(os.path.dirname(sys.executable), "python.exe")
            cmd = [py if os.path.isfile(py) else sys.executable, whisper]
        else:
            cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", os.path.join(HERE, "speech_helper.ps1")]
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, creationflags=flags, bufsize=0)
        except OSError:
            self.dead = True
            self.events.put(("error", "Speech engine missing"))
            return
        threading.Thread(target=self._read, args=(self.proc,), name="speech-reader", daemon=True).start()

    def _read(self, proc):
        buf = b""
        out = proc.stdout
        while True:
            chunk = out.read(1)
            if not chunk:
                break
            if chunk == b"\n":
                line = buf.decode("utf-8", "replace").strip("\r\ufeff ")
                buf = b""
                if line:
                    self.events.put(("line", line))
            else:
                buf += chunk
        if proc is not self.proc:
            return
        if (getattr(self, "engine", "") == "whisper" and not self.ready and not getattr(self, "_gpu_retry", False)
                and os.path.exists(os.path.join(HERE, "data", "gpu_trying.txt"))):
            self._gpu_retry = True          # it stopped while starting the graphics card: start again on the processor
            self.start(engine="whisper")
            return
        if getattr(self, "engine", "") == "whisper" and not self.ready and not getattr(self, "_fell_back", False):
            self._fell_back = True          # Whisper could not start: use the Windows recognizer instead
            self.start(engine="windows")
            return
        self.dead = True
        self.events.put(("line", "DEAD"))

    def send(self, cmd):
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.stdin.write((cmd + "\n").encode("ascii"))
                self.proc.stdin.flush()
                return True
        except OSError:
            pass
        return False

    def quit(self):
        self.send("QUIT")
        try:
            self.proc.wait(timeout=1.5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


class Controller:
    def __init__(self, store, data_dir, log_path):
        self.store = store
        self.data_dir = data_dir
        self.log_path = log_path
        self.server = None
        self.bar = None
        self.events = queue.Queue()
        self.helper = SpeechHelper(self.events)
        self.mode = "idle"            # idle | listening | transcribing | message | error
        self.text = ""
        self.mode_since = time.monotonic()
        self.mode_until = None
        self.dock_on = False
        self._up_queue = []
        self.wave = collections.deque([WAVE_MIN] * 40, maxlen=40)
        self._wave_last = 0.0
        self._vol_raw = 0.0
        self._vol_smooth = 0.0
        self._level_seen = 0.0
        self.hold_start = 0.0
        self._later, self._seen = [], set()        # answers waiting for the bar to be free; requests you have seen or dropped
        self.target_hwnd = None
        self.target_app = ""
        self.pending_results = 0      # results we expect from the helper
        self.discard_results = 0      # ...that must be thrown away (too-short holds)
        self.quitting = False
        self.card = None
        self.hits = []
        self.listen_kind = "dictation"
        self.shot = None                 # picture of the area you drew around while holding the agent keys
        self.typing = False
        self.need_release = False     # after a refused start, wait for the keys to come up
        self.hover_e = 0.0
        self.drop_on = False                 # a file is being dragged over the top of the screen: show the drop pill
        self._lmb_prev, self._drag_cand, self._press = False, False, (0, 0)
        import vo_screens
        vo_screens.APP.update(show=self._from_screen, view3d=self._view_3d, ask=self._ask_from_screen)
        vo_agent.NOTIFY[0] = lambda t: self._set("message", t, 7.0)
        self.speaker = vo_voice.Speaker()
        self._cue = self._follow = None                      # what waits for the voice to begin; the answer being written as it is said
        self._dropped = None                                 # (request, path) of the 3D file dropped last
        vo_agent.LOG[0] = self.log
        self._hover_t = time.monotonic()
        self.locked = False            # hands-free listening (double tap / Ctrl+Shift+Space)
        self.waking = False            # listening because you said "Hey Edith"
        self.notes = None              # the conversation or class being recorded
        self._ending = None            # the one that has just stopped, while its last words come in
        self._stop_soon = False        # "stop recording" was heard while the bar was busy
        self._level_t = 0.0            # when the microphone was last heard from
        self._awake = False
        self._patience = 150           # seconds an answer may take
        self._wake_told = (None, None)
        self._lock_up = False
        self.tap_pending = None        # (deadline, kind) after a short tap
        self.compose_text = ""
        self.compose_prev = None
        self.compose_since = 0.0
        self._p_agent = self._p_dict = self._p_esc = self._p_space = self._p_paste = False
        self.edge_proc = None
        self.edge_exe = find_edge()
        self._settings_cache = (0.0, self.store.settings())

    # -- utilities --
    def log(self, msg):
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + msg + "\n")
        except OSError:
            pass

    def settings(self):
        now = time.monotonic()
        if now - self._settings_cache[0] > 0.4:
            self._settings_cache = (now, self.store.settings())
        return self._settings_cache[1]

    def hotkey_labels(self):
        return vo_store.HOTKEYS[self.settings()["hotkey"]]["label"]

    def status(self):
        return {"state": self.mode, "ready": self.helper.ready, "enabled": self.settings()["dictationEnabled"],
                "hotkeyLabel": self.hotkey_labels(), "version": "1.0",
                "device": getattr(self.helper, "device", "cpu")}

    def _set(self, mode, text="", seconds=None):
        self.mode = mode
        self.text = text
        self.mode_since = time.monotonic()
        self.mode_until = (self.mode_since + seconds) if seconds else None

    def _turn_down(self, now):
        """Music is turned low while you talk and while EDITH does."""
        quiet = getattr(self.speaker, "quiet_for", lambda now: None)(now)
        vo_music.volume(0.12 if self.mode in ("listening", "transcribing") or quiet is not None and quiet < 0.4 else 1.0)

    # -- what the bar draws --
    def dock(self):
        """The running timer shown on the resting bar (None when there is none)."""
        if self.mode != "idle":
            return None
        try:
            return vo_user.timer_state()
        except Exception:
            return None

    def view(self):
        dk = self.dock()
        rec = None
        if self.notes and (self.mode == "idle" or self.mode in ("listening", "transcribing") and self.listen_kind == "dictation"):
            rec = {"time": vo_notes.clock(self.notes.seconds()), "hears": time.monotonic() - self._level_t < 5.0}
        song = vo_music.now() if self.mode == "idle" else None
        self.dock_on = bool(dk or rec or song)
        return {"dock": dk, "rec": rec, "music": song, "recording": self.notes is not None, "mode": self.mode, "text": self.compose_text if self.mode == "compose" else self.text,
                "keys": ["alt", "control"], "hover": self.hover_e, "drop": 1.0 if self.drop_on else 0.0,
                "wave": list(self.wave)[-30:], "vol": self._vol_smooth, "since": self.mode_since, "card": self.card, "_hits": self.hits,
                "status": vo_status.text() if self.mode == "thinking" else ""}

    # -- hotkey --
    def _dict_key(self):
        # Alt+Control is the AGENT key (as in the original); dictation uses another pair
        h = self.settings()["hotkey"]
        return "control+shift" if h == "alt+control" else h

    def _combo_down(self, name=None):
        vks = vo_store.HOTKEYS[name or self._dict_key()]["vks"]
        return all(any(w.key_down(v) for v in group) for group in vks)

    _OTHER_KEYS = tuple(list(range(0x08, 0x0E)) + list(range(0x20, 0x5B)) + list(range(0x60, 0x88)) + list(range(0xBA, 0xC1)) + list(range(0xDB, 0xE0)))

    def _any_extra_modifier(self, allow_space=False):
        """Win key, or any other key (Ctrl+Alt+T, Ctrl+Shift+Tab...), held means the user is doing a different shortcut."""
        if w.key_down(w.VK_LWIN) or w.key_down(w.VK_RWIN):
            return True
        for vk in self._OTHER_KEYS:
            if vk == 0x20 and allow_space:
                continue
            if w.key_down(vk):
                return True
        return False

    # -- main tick (called ~60x/s from the bar's timer) --
    # Gesture rules are the original's (main.js: AGENT_COMMIT_WINDOW_MS 200, AGENT_TRIGGER_TAP_WINDOW_MS 500,
    # DICTATE_ACCIDENTAL_TAP_MS 200, DICTATE_TRIGGER_MULTI_TAP_WINDOW_MS 500; Esc cancels).
    TAP_S = 0.5
    notes = _ending = None
    _stop_soon, _patience = False, 150
    ACCIDENTAL_S = 0.2

    # -- what is late or due today, brought up without being asked --
    plan_card = None
    _plan_looked = 0.0

    def watch_plan(self):
        """Looks now and then whether something of yours is late or due today. See vo_plan."""
        def loop():
            while True:
                time.sleep(10)
                try:
                    self._look_at_plan()
                except Exception as exc:
                    self.log("due check failed: %r" % (exc,))
        threading.Thread(target=loop, name="due", daemon=True).start()

    def _look_at_plan(self):
        """Once a day: what of yours is late or due today."""
        if time.monotonic() - self._plan_looked < 1800 and self._plan_looked:
            return
        self._plan_looked = time.monotonic()
        import vo_plan
        self.plan_card = vo_plan.daily()

    def _show_due(self):
        """Only when you're at the PC and nothing else is going on: not in a game or a presentation, not while recording."""
        card = self.plan_card
        if not card or self.mode != "idle" or self.typing or self.tap_pending or self.notes or self._later:
            return
        import vo_viewer
        if vo_viewer.is_open() or not w.can_interrupt():
            return
        import vo_plan
        self.plan_card = None
        vo_plan.told()
        lines = [ln if ln.endswith((".", "!", "?")) else ln + "." for ln in card["text"].split("\n")]
        hour = time.localtime().tm_hour
        hello = "Good morning." if 5 <= hour < 12 else "Good afternoon." if 12 <= hour < 17 else "Good evening."
        said = dict(card, text="\n".join([hello + " Here's what needs you today."] + lines))     # read out, the words appearing as said
        said["reply"] = said["text"]

        def show(typed):
            if typed:
                said.update(streaming=True, reveal=0, _typed=True)
            self.hits = []
            self.card = said
            self._set("card", "Due")
        self.speaker.language = "en"
        self._with_voice(said["text"], show)
        self.log("due: shown")

    def tick(self):
        now = time.monotonic()
        self._drain()
        self._show_live()
        self._show_cue()
        self._show_later()
        self._show_due()
        self._turn_down(now)
        self._update_hover(now)
        self._tell_wake()
        if bool(self.notes) != self._awake:                       # the PC doesn't go to sleep in the middle of a recording
            self._awake = bool(self.notes)
            w.keep_awake(self._awake)
        if self.notes and self.mode == "idle":
            self._update_wave(now)
        if self._stop_soon and self.mode in ("idle", "message", "error", "card") and not (self.card or {}).get("editing"):
            self._stop_recording()
        enabled = self.settings()["dictationEnabled"]
        pre_a, pre_d = self._combo_down("alt+control"), self._combo_down()
        extra = self._any_extra_modifier(allow_space=True) if (pre_a or pre_d) else False
        extra_ns = self._any_extra_modifier() if (pre_a or pre_d) else False
        agent = pre_a and not extra_ns
        dictate = pre_d and not extra and not agent
        agent_edge = agent and not self._p_agent
        dict_edge = dictate and not self._p_dict
        self._p_agent, self._p_dict = agent, dictate
        if now - getattr(self, "_rem_t", 0) > 4.0:
            self._rem_t = now
            try:
                for r in vo_user.due_reminders():
                    if r.get("kind") == "timer":
                        self._up_queue.append(r)
                        continue
                    msg = "Time's up" if r.get("kind") == "timer" else "Reminder: " + r["text"]
                    self.speaker.language = "en"                     # reminders are worded in English
                    self._with_voice(msg, lambda typed, msg=msg: self._set("message", msg[:44], 8.0), always=True)
            except Exception as exc:
                self.log("reminder check failed: %r" % (exc,))
        if now - getattr(self, "_ask_t", 0.0) > 0.7:
            self._ask_t = now
            self._typed_question()
        if self.mode in ("card", "compose") and self.card is not None and now - self.mode_since > (4.0 if self.card.get("popup") else 0.5) and self.card.get("variant") != 5:   # the Time's up card stays until dismissed
            try:
                import ctypes
                from ctypes import wintypes as _wt
                btn = w.key_down(0x01) or w.key_down(0x02)             # any click outside the card closes it, even in the window you were already in
                press = btn and not getattr(self, "_p_click", False)
                self._p_click = btn
                if press and self.bar and self.bar.hwnd:
                    pt = w.POINT()
                    w.user32.GetCursorPos(ctypes.byref(pt))
                    l, t_, r_, b_ = self.bar.visible_rect()
                    inside = l <= pt.x <= r_ and t_ <= pt.y <= b_ + 4
                    self.log("click at %d,%d; card area %d,%d-%d,%d -> %s" % (pt.x, pt.y, l, t_, r_, b_, "inside" if inside else "outside"))
                    if not inside:
                        self.log("clicked outside - closing the card")
                        self._fg_ref = None
                        self.card_action("close")
                        return
                fg = w.user32.GetForegroundWindow()
                pid = ctypes.c_ulong(0)
                ctypes.windll.user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
                mine = pid.value == os.getpid()
                import vo_viewer
                if vo_viewer.owns(pid.value):                  # the 3D page getting ready out of sight, not you clicking elsewhere
                    pass
                elif mine or getattr(self, "_fg_ref", None) is None:
                    self._fg_ref = fg
                elif fg and fg != self._fg_ref:
                    self.log("clicked another window - closing the card")
                    self._fg_ref = None
                    self.card_action("close")
                    return
            except Exception as exc:
                self.log("click-outside check failed: %r" % (exc,))
        else:
            self._fg_ref = None
            self._p_click = w.key_down(0x01) or w.key_down(0x02)
        if self._up_queue and self.mode in ("idle", "message", "error", "card"):
            r = self._up_queue.pop(0)
            self.log("timer finished: " + r["text"])

            def ring(typed):
                self.card = {"kind": "timer", "variant": 5, "label": r["text"], "live": True}
                self.hits = []
                self._set("card", "Timer")
            self.speaker.language = "en"
            self._with_voice("Time's up", ring, always=True)
        esc = w.key_down(0x1B)
        esc_edge = esc and not self._p_esc
        self._p_esc = esc
        space = w.key_down(0x20)
        space_edge = space and not self._p_space
        self._p_space = space
        paste = w.key_down(w.VK_MENU) and w.key_down(w.VK_SHIFT) and w.key_down(0x5A) and not w.key_down(w.VK_CONTROL)
        if paste and not self._p_paste and self.mode in ("idle", "message", "error"):
            self.paste_last()
        self._p_paste = paste
        if not (agent or dictate):
            self.need_release = False
        if esc_edge and self.mode == "card" and self.card and self.card.get("editing"):
            self._end_edit()
            return
        if esc_edge and self.mode != "idle":
            self.cancel_all()
            return
        if esc_edge:
            import vo_viewer
            vo_viewer.close()                                    # the stretched-out 3D view folds back into the bar
        if self.mode in ("idle", "message", "error", "card", "compose"):
            if self.mode_until and now >= self.mode_until:
                self._set("idle")
            if self.mode == "card" and now - self.mode_since > (3 * CARD_S if self.card and self.card.get("kind") == "recap" else CARD_S) and not (self.card and self.card.get("streaming")):
                self.card = None
                self._set("idle")
            tp = self.tap_pending
            if tp and now >= tp[0]:
                self.tap_pending = None
                if tp[1] == "agent" and self.mode == "idle":
                    self.open_composer()
            if (agent or (dictate and enabled)) and not self.typing and not self.need_release:
                kind = "agent" if agent else "dictation"
                double = bool(self.tap_pending and self.tap_pending[1] == kind and now < self.tap_pending[0])
                self.tap_pending = None
                self._begin_listening(kind, locked=double)
        elif self.mode == "thinking":
            if (agent or (dictate and enabled)) and not self.typing and not self.need_release:
                self.log("interrupted while answering")           # holding the keys while it is still working or reading out loud: cut in
                self._begin_listening("agent" if agent else "dictation")
                return
            if now - self.mode_since > self._patience:
                self._set("error", "The local AI took too long", ERROR_S)
        elif self.mode == "listening" and self.waking:
            self._update_wave(now)
            if (agent or (dictate and enabled)) and not self.typing and not self.need_release:
                self._begin_listening("agent" if agent else "dictation")       # the keys win
            elif now - self.mode_since > 25:
                self.waking = False
                self.helper.send("WAKE CANCEL")
                self._set("idle")
        elif self.mode == "listening":
            combo = agent if self.listen_kind == "agent" else dictate
            if self.listen_kind == "dictation" and combo and space_edge and not self.locked:
                self.locked = True                      # Ctrl+Shift+Space: hands-free dictation
                self._lock_up = False
            if self.locked:
                if not combo:
                    self._lock_up = True
                self._update_wave(now)
                if combo and self._lock_up and (agent_edge or dict_edge):
                    self.locked = False
                    self.need_release = True
                    self._end_listening(force=True)
            elif not combo:
                held = now - self.hold_start
                if (self.listen_kind == "agent" and held < self.TAP_S) or \
                        (self.listen_kind == "dictation" and held < self.ACCIDENTAL_S):
                    self.log("tap (%s, %.0f ms)" % (self.listen_kind, held * 1000))
                    self.helper.send("STOP")             # a tap, not a hold: nothing to transcribe
                    self.discard_results += 1
                    self.tap_pending = (self.hold_start + self.TAP_S, self.listen_kind)
                    self._set("idle")
                else:
                    self._end_listening()
            else:
                self._update_wave(now)
        elif self.mode == "transcribing":
            if now - self.mode_since > getattr(self, "_tlimit", TRANSCRIBE_TIMEOUT_S):
                self.pending_results = 0
                self._set("error", "Didn't catch that", ERROR_S)

    _FILE_DRAG_WINDOWS = ("CabinetWClass", "Progman", "WorkerW", "ExploreWClass", "SHELLDLL_DefView")

    def _track_file_drag(self):
        """True while you drag something out of an Explorer window or the desktop over the top-centre of the screen (clicks elsewhere don't count)."""
        down = w.key_down(0x01)
        pt = w.POINT()
        w.user32.GetCursorPos(ctypes.byref(pt))
        if down and not self._lmb_prev:                                   # press: where, and in which window?
            self._press, self._drag_cand = (pt.x, pt.y), False
            try:
                root = w.user32.GetAncestor(w.user32.WindowFromPoint(pt), 2)
                buf = ctypes.create_unicode_buffer(64)
                w.user32.GetClassNameW(root, buf, 64)
                self._press_cls = buf.value
            except Exception:
                self._press_cls = ""
        if down and not self._drag_cand and getattr(self, "_press_cls", "") in self._FILE_DRAG_WINDOWS:
            if abs(pt.x - self._press[0]) + abs(pt.y - self._press[1]) > 24:
                self._drag_cand = True                                    # it is being dragged, not just clicked
        if not down:
            self._drag_cand = False
        self._lmb_prev = down
        if not (self._drag_cand and self.mode == "idle" and self.bar):
            return False
        sc = self.bar.scale
        cx = w.user32.GetSystemMetrics(w.SM_CXSCREEN) / 2.0
        return abs(pt.x - cx) <= 190 * sc and pt.y <= 80 * sc

    def file_dropped(self, path):
        """A file was dropped on the bar: summarise it like a copied one."""
        self.drop_on = False
        self._drag_cand = False
        if self.mode not in ("idle", "message", "error", "card"):
            return
        import vo_extra
        vo_extra.DROP[0] = path
        import vo_print
        vo_print.LAST[0] = path if vo_print.printable(path) else vo_print.LAST[0]
        self.log("file dropped on the bar: %s" % os.path.basename(path))
        import vo_viewer
        self._dropped = None
        if vo_viewer.can_show(path):                         # start on the 3D shape now, so View in 3D has little left to do
            threading.Thread(target=vo_viewer.prebuild, args=(path,), daemon=True).start()
        q = "Summarize this file"
        self.listen_kind, self.target_app, self.shot = "agent", "", None
        self._req = getattr(self, "_req", 0) + 1
        vo_print.prepare(path)
        if vo_viewer.can_show(path):
            self._dropped = (self._req, path)
        self._set("thinking", q)
        threading.Thread(target=self._run_agent, args=(q, "", None, self._req), name="agent", daemon=True).start()

    def _update_hover(self, now):
        dt = min(0.1, now - self._hover_t)
        self._hover_t = now
        inside = False
        try:
            self.drop_on = self._track_file_drag()
        except Exception as exc:
            self.drop_on = False
            self.log("drag check failed: %r" % (exc,))
        if self.mode == "idle" and self.bar and not self.drop_on:
            pt = w.POINT()
            w.user32.GetCursorPos(ctypes.byref(pt))
            sc = self.bar.scale
            cx = w.user32.GetSystemMetrics(w.SM_CXSCREEN) / 2.0
            open_ = self.hover_e > 0.5
            wide = vo_bar.REC_W if self.notes else 440
            half = ((wide / 2.0 + 31 + 8) if self.dock_on else ((vo_bar.PEEK_W / 2.0 + vo_bar.PEEK_SH + 6) if open_ else (75 + 2))) * sc
            ymax = ((vo_bar.PEEK_H + 8) if open_ else ((vo_bar.REC_H + 6 if self.notes else 102) if self.dock_on else 7)) * sc
            inside = abs(pt.x - cx) <= half and pt.y <= ymax
        target = 1.0 if inside else 0.0
        step = dt / 0.30
        if self.hover_e < target:
            self.hover_e = min(target, self.hover_e + step)
        elif self.hover_e > target:
            self.hover_e = max(target, self.hover_e - step)

    def cancel_all(self):
        """Escape: drop whatever is happening and go back to the idle bar."""
        if self.mode == "thinking":
            self._seen.add(getattr(self, "_req", 0))                     # Escape drops what you are waiting for, not earlier requests
        self._req = getattr(self, "_req", 0) + 1                         # any answer still being worked out is now stale
        self.speaker.stop()
        if self.mode == "listening" and self.waking:
            self.waking = False
            self.helper.send("WAKE CANCEL")
        elif self.mode == "listening":
            self.helper.send("STOP")
            self.discard_results += 1
        elif self.mode == "transcribing":
            self.discard_results += max(1, self.pending_results)
        if self.mode == "compose" and self.bar:
            self.bar.release_focus()
        self.locked = False
        self.card = None
        self.tap_pending = None
        self.compose_text = ""
        self.need_release = self._combo_down("alt+control") or self._combo_down()
        self._set("idle")

    # -- type-to-ask box (a tap on the Agent shortcut) --
    def open_composer(self):
        self.log("opening the type-to-ask box")
        self.compose_text = ""
        self.card = None
        self.compose_since = time.monotonic()
        self._set("compose", "")
        if self.bar:
            self.compose_prev = self.bar.take_focus()
            hwnd = self.compose_prev
            self.target_hwnd = hwnd
            self.target_app = w.app_name_for_window(hwnd) if hwnd else "Unknown app"

    def _end_edit(self, release=True):
        if self.card and self.card.get("editing"):
            self.card["editing"] = None
            if release and self.bar:
                self.bar.release_focus()

    def _card_input(self, ch):
        c, key = self.card, self.card.get("editing")
        field = {"to": "to", "subject": "subject", "body": "draft"}[key]
        self.mode_since = time.monotonic()                      # keep the card open while typing
        if ch == "\x1b" or (ch == "\r" and key != "body"):
            self._end_edit()
        elif ch == "\r":
            c[field] += "\n"
        elif ch == "\x08":
            c[field] = c[field][:-1]
        elif ch >= " " and ch != "\x7f" and len(c[field]) < (120 if key != "body" else 1500):
            c[field] += ch
        if key == "to":
            c["to_name"] = ""
            c["alts"] = []

    def compose_input(self, ch):
        if ch == "\x16":                                          # Ctrl+V: paste the clipboard (one line) into the box or the field being edited
            try:
                clip = w.get_clipboard_text()
                if self.mode == "compose" and (vo_music.adding(self.compose_text) or vo_music.adding(clip.strip())):     # a list of songs: keep them apart
                    clip = ", ".join(line.strip(" ,;") for line in clip.splitlines() if line.strip(" ,;")).replace(":, ", ": ")
                clip = " ".join(clip.split())
            except Exception as exc:
                self.log("paste failed: %r" % (exc,))
                return
            for c in clip[:600]:
                self.compose_input(c)
            return
        if self.mode == "card" and self.card and self.card.get("editing"):
            self._card_input(ch)
            return
        if self.mode != "compose":
            return
        if ch == "\r":
            self.submit_compose()
        elif ch == "\x08":
            self.compose_text = self.compose_text[:-1]
        elif ch >= " " and ch != "\x7f" and len(self.compose_text) < 600:
            self.compose_text += ch

    def card_scroll(self, delta):
        """Mouse wheel over a long answer: scroll its text (and keep the card open while reading)."""
        c = self.card
        if self.mode == "card" and c and c.get("kind") in ("answer", "error", "recap", "music") and c.get("_smax"):
            c["scroll"] = max(0.0, min(float(c["_smax"]), float(c.get("scroll", 0)) - delta / 120.0 * 44))
            self.mode_since = time.monotonic()

    def compose_lost_focus(self):
        if self.mode == "card" and self.card and self.card.get("editing"):
            self.card["editing"] = None
            return
        if self.mode == "compose" and time.monotonic() - self.compose_since > 0.5:
            self.cancel_all()

    def submit_compose(self):
        q = capitalise_first(self.compose_text.strip())
        if self.bar:
            self.bar.release_focus()
        self.compose_text = ""
        if not q:
            self._set("idle")
            return
        self._req = getattr(self, "_req", 0) + 1
        self._set("thinking", q)
        threading.Thread(target=self._run_agent, args=(q, self.target_app, None, self._req), name="agent", daemon=True).start()

    # -- Alt+Shift+Z / tray: type the last dictation again --
    def health_check(self):
        """A few seconds after start: is Ollama up, are the models there, is web search set up? Logged; a bar message if the AI is missing."""
        time.sleep(6.0)
        try:
            import vo_claude
            import vo_local
            free = not vo_claude.available()                     # only free mode needs Ollama; Claude users may not have it at all
            if free and not vo_local.start():
                self.log("health: ollama is not reachable")
                self.events.put(("message", "Open Ollama for AI answers"))
            found = vo_local.models()
            if found is not None:
                self.log("health: ollama up, models: %s" % ", ".join(found))
            if free and found is not None:
                if not vo_local.have(vo_agent.MODEL):
                    self.events.put(("message", "AI model %s not installed" % vo_agent.MODEL))
                else:
                    vo_local.warm(vo_agent.MODEL)                # so the first question isn't the slow one
        except Exception as exc:
            self.log("health: %r" % (exc,))
        try:
            import vo_web
            self.log("health: web search engine = %s%s" % (vo_web.engine(), ", local only is ON" if vo_web.local_only() else ""))
            import vo_claude
            import vo_past
            vo_past.fill(os.path.dirname(vo_agent.CHAT_FILE), vo_agent.CHAT["turns"], vo_agent.CHAT.get("first", ""))     # once: keep the chats saved so far
            self.log("health: AI brain = %s" % ({"api": "Claude API (%s)" % vo_claude.model(), "cli": "Claude on your subscription (%s)" % (vo_claude._cli_model())}.get(vo_claude.mode(), "local %s" % vo_agent.MODEL) if vo_claude.available() else "local %s" % vo_agent.MODEL))
        except Exception:
            pass

    def paste_last(self):
        try:
            rows = [r for r in self.store.history() if "  ->  " not in (r.get("text") or "")]     # dictations only, never an AI answer row
            text = (rows[0]["text"] if rows else "").strip()
        except Exception:
            text = ""
        if not text or self.typing:
            return
        self.typing = True
        threading.Thread(target=self._paste_text, args=(text,), name="paste", daemon=True).start()

    def _paste_text(self, text):
        try:
            end = time.monotonic() + 3.0
            while time.monotonic() < end and (w.key_down(w.VK_MENU) or w.key_down(w.VK_SHIFT) or w.key_down(w.VK_CONTROL)):
                time.sleep(0.02)
            w.send_unicode_text(text + " ")
        finally:
            self.typing = False

    def restart(self):
        try:
            pyw = sys.executable.replace("python.exe", "pythonw.exe")
            code = "import time,subprocess;time.sleep(4);subprocess.Popen([%r,%r],cwd=%r)" % (pyw, os.path.join(HERE, "main.py"), HERE)
            subprocess.Popen([pyw, "-c", code], cwd=HERE, creationflags=0x00000008 | 0x08000000)    # starts the new copy after this one has let go of the single-instance lock
        except Exception as exc:
            self.log("restart failed: %r" % (exc,))
            return
        self.quit()

    def _begin_listening(self, kind="dictation", locked=False):
        self._req = getattr(self, "_req", 0) + 1                  # an answer still being written is dropped, and the voice stops at once
        self.speaker.stop()
        self.listen_kind = kind
        self.locked = locked
        self.waking = False
        self._lock_up = False
        if self.mode == "compose" and self.bar:
            self.bar.release_focus()
        self.compose_text = ""
        self.card = None
        if self.helper.dead or not self.helper.ready:
            if self.helper.dead:
                self._set("error", "Speech engine unavailable", ERROR_S)
            else:
                self._set("message", "Starting up, try again", MESSAGE_S)
            self._wait_release_guard()
            return
        hwnd = w.user32.GetForegroundWindow()
        self.target_hwnd = hwnd
        self.target_app = w.app_name_for_window(hwnd) if hwnd else "Unknown app"
        self.hold_start = time.monotonic()
        # cancel the "Alt pressed alone" gesture so the target app's menu bar will not open
        w.tap_mask_key()
        self.wave = collections.deque([WAVE_MIN] * 40, maxlen=40)
        self._vol_raw = self._vol_smooth = 0.0
        self.pending_results += 1
        import vo_print
        import vo_viewer
        printing = vo_viewer.is_open() and isinstance(vo_viewer.BOARD[0], vo_print.Print)
        self.helper.send("WORDS " + (vo_print.WORDS if printing else ""))         # what is likely to be said now
        self.helper.send("START")
        self._set("listening", "release to ask" if kind == "agent" else "release to type")

    def _wait_release_guard(self):
        # require the keys to be released before another attempt (avoids retrigger spam)
        self.need_release = True

    # -- "Hey Edith" --
    def _tell_wake(self):
        """Keep the listener in step: on or off as Settings say, and deaf while the keys are held or she is talking."""
        if not self.helper.ready or getattr(self.helper, "engine", "") != "whisper":
            self._wake_told = (None, None)
            return
        on = bool(self.settings().get("wakeWord"))
        listens = on or self.notes is not None
        quiet = self.speaker.quiet_for()
        deaf = not self.waking and (self.mode in ("listening", "transcribing", "compose") or quiet is not None and quiet < 0.8)
        told_on, told_deaf = self._wake_told
        if on != told_on:
            self.helper.send("WAKE ON" if on else "WAKE OFF")
            told_deaf = None
        if listens and deaf != told_deaf:
            self.helper.send("WAKE PAUSE" if deaf else "WAKE GO")
        if deaf:
            self._level_t = time.monotonic()                      # silent on purpose
        self._wake_told = (on, deaf if listens else None)

    def _woke(self):
        """Your name for her was heard: listen, as if the keys were held."""
        if self.waking or self.mode not in ("idle", "message", "error", "card") or (self.card or {}).get("editing"):
            return
        self._req = getattr(self, "_req", 0) + 1
        self.speaker.stop()
        hwnd = w.user32.GetForegroundWindow()
        self.target_hwnd, self.target_app = hwnd, w.app_name_for_window(hwnd) if hwnd else "Unknown app"
        self.listen_kind, self.card, self.shot, self.locked, self.waking = "agent", None, None, False, True
        self.wave = collections.deque([WAVE_MIN] * 40, maxlen=40)
        self._vol_raw = self._vol_smooth = 0.0
        self.hold_start = time.monotonic()
        self._set("listening", "listening")

    def _asked(self, text):
        if not self.waking:
            return
        self.waking = False
        q = capitalise_first(text.strip())
        self._req = getattr(self, "_req", 0) + 1
        self._set("thinking", q)
        threading.Thread(target=self._run_agent, args=(q, self.target_app, None, self._req), name="agent", daemon=True).start()

    def _switch_wake(self, on):
        """"Turn on Hey Edith" and "stop listening", however they were asked. -> the answer to give."""
        self.store.update_settings({"wakeWord": on})
        self._settings_cache = (0.0, self.store.settings())
        said = "Say Hey Edith whenever you need me." if on else "I've stopped listening for my name."
        return {"kind": "answer", "title": "Hey Edith", "text": said, "reply": said, "live": True}

    def _switch_notes(self, on, q=""):
        """Start or end a recording. -> the answer to give."""
        def say(text):
            return {"kind": "answer", "title": "Recording", "text": text, "reply": text, "live": True}
        if on:
            if self.notes:
                return say("I'm already recording. Say stop recording when you're done.")
            if getattr(self.helper, "engine", "") != "whisper" or not self.helper.ready:
                return say("I can't write things down right now. The speech engine isn't ready.")
            if self._ending:
                return say("One moment, I'm still finishing the last recording.")
            self._level_t = time.monotonic()
            self.notes = vo_notes.Notes(kind="Class notes" if vo_notes.is_class(q) else "Recording")
            self.helper.send("NOTES ON")
            self.log("recording started")
            return dict(say("I'm listening."), dock_only=True)         # nothing to read: the recording pill is the answer
        return say("I wasn't recording.")

    def _write_up(self, ended, app, rid, t0):
        """A recording that has just been stopped, or the last one again: written on the big screen. -> the card to show on the bar instead, or None when the big screen has it."""
        import vo_screens
        ai, notes, path = vo_claude.available(), self.notes, None
        self._patience = 600
        with vo_status.doing("Writing it up"):
            if ended:
                if not notes:
                    return self._switch_notes(False)
                self._ending, self.notes = notes, None               # the pill goes at once; the last words still come in
                try:
                    if not self.helper.dead:
                        self.helper.send("NOTES OFF")
                        notes.done.wait(60)
                    seconds = notes.seconds()
                    self.log("recording stopped after %d s, %d words" % (seconds, notes.words))
                finally:
                    self._ending = None
                if notes.words >= vo_notes.ENOUGH:
                    path, kind = notes.path, notes.kind
            else:
                path, kind, seconds = vo_notes.newest() or (None, "", 0)
            small = lambda: notes.finish(vo_agent._llm, ai) if ended else vo_notes.last(vo_agent._llm, at_once=ai)
            if not path or not self._answering(rid):                 # nothing to show, or you have asked something else since
                return small()

            def after(summary, text):
                if ended:
                    self._remember_notes(text)
                self._save_history("Stop recording" if ended else "Show my last recording", summary, app, t0)
            screen = vo_screens.Recap(path, kind, seconds, vo_agent._llm, ai, after)
            if not self._show_screen(screen):
                return small()
        self._seen.add(rid)
        self._tell_board(screen, None, app, rid, t0)
        return None

    @staticmethod
    def _remember_notes(text):
        """"What did we say about the price?" afterwards: the notes are part of today's chat."""
        if vo_agent.CHAT["turns"] and not vo_agent._same_topic("Stop recording"):
            vo_agent.new_chat()
        vo_agent._record_turn("(I recorded a conversation. These are the notes.)", text, learn=False)

    def _heard_note(self, text):
        """Something said during a recording. "Stop recording" out loud ends it, no keys needed."""
        notes = self.notes or self._ending
        if not notes:
            return
        before = vo_notes.spoken_stop(text) if self.notes else None
        try:
            notes.add(text if before is None else before)
        except OSError as exc:
            self.log("couldn't write the recording down: %r" % (exc,))
        if before is not None:
            self._stop_soon = True

    def _stop_recording(self):
        """The Stop button, or "stop recording" said out loud."""
        self._stop_soon = False
        if not self.notes:
            return
        self._req = getattr(self, "_req", 0) + 1
        self.speaker.stop()
        self.listen_kind, self.card, self.shot, self.hits = "agent", None, None, []
        self._set("thinking", "Stop recording")
        threading.Thread(target=self._run_agent, args=("Stop recording", "", None, self._req), name="agent", daemon=True).start()

    def _end_listening(self, force=False):
        held = time.monotonic() - self.hold_start
        self.helper.send("STOP")
        if held < MIN_HOLD_S and not force:
            self.discard_results += 1
            self._set("message", "hold a little longer", MESSAGE_S)
        else:
            self._tlimit = 14.0 + 2.0 * held                   # a long dictation needs longer than a short question to transcribe
            self._set("transcribing", "transcribing")

    def _update_wave(self, now):
        # level 0..100 from the recogniser -> volume 0..1 (estimated mapping)
        # laptop mics are quiet (speech is roughly 8-40 on the 0-100 scale), so use a gentle curve with a low noise gate
        raw = min(1.0, (self._level_seen / 100.0) ** 0.55)
        gate = 0.14
        comp = (raw - gate) / (1.0 - gate) if raw > gate else 0.0
        alpha = 0.55 if comp > self._vol_smooth else 0.16
        self._vol_smooth += (comp - self._vol_smooth) * alpha
        if now - self._wave_last >= WAVE_TICK_S:
            self._wave_last = now
            vol = self._vol_smooth
            base = min(1.0, vol * 1.7)
            jitter = 0.8 + random.random() * 0.4 if vol > 0.02 else 1.0
            scale = min(1.0, base * jitter)
            self.wave.append(WAVE_MIN + scale * (WAVE_MAX - WAVE_MIN))
            self._level_seen *= 0.8  # recogniser only reports changes; let the level fall back

    # -- helper events --
    def _drain(self):
        while True:
            try:
                kind, val = self.events.get_nowait()
            except queue.Empty:
                return
            if kind == "error":
                self._set("error", val, ERROR_S)
                continue
            if kind == "message":
                self._set("message", val, MESSAGE_S)
                continue
            if kind == "board":
                if self.mode == "thinking" and val == getattr(self, "_req", 0):      # the big board shows that it's coming, so the bar has nothing more to say
                    self._set("idle")
                continue
            if kind == "view3d":
                if self.mode == "card":
                    self.card = None
                    self._set("idle")
                continue
            line = val
            if line == "WOKE":
                self._woke()
                continue
            if line.startswith("ASKED "):
                self._asked(line[6:])
                continue
            if line.startswith("NOTE "):
                self._heard_note(line[5:])
                continue
            if line == "NOTESDONE":
                if self._ending:
                    self._ending.done.set()
                continue
            if line.startswith("NOTESFAIL"):
                self.log("helper: " + line)
                self.notes = None
                self._set("error", "I can't use the microphone", ERROR_S)
                continue
            if line == "UNWOKE":
                if self.waking:
                    self.waking = False
                    self._set("idle")
                continue
            if line == "READY":
                self.helper.ready = True
                self.log("speech helper ready")
            elif line == "DEAD":
                self.log("speech helper stopped")
                self.pending_results = 0
                if self._ending:
                    self._ending.done.set()
                if self.notes and not self.quitting:             # it can't hear any more: write up what there is
                    self._stop_soon = True
                if not self.quitting and self.mode in ("listening", "transcribing"):
                    self._set("error", "Speech engine stopped", ERROR_S)
            elif line.startswith("LEVEL "):
                try:
                    self._level_seen = max(self._level_seen, float(line[6:]))
                    self._level_t = time.monotonic()
                except ValueError:
                    pass
            elif line == "LISTENING":
                pass
            elif line.startswith("MODEL "):
                self.log("speech model: " + line[6:])
            elif line.startswith("DEVICE "):
                self.helper.device, _, why = line[7:].strip().partition(" ")
                self.log("speech recognition runs on the %s" % ("graphics card" if self.helper.device == "cuda" else "processor (%s)" % why))
            elif line.startswith("HEARD "):
                self.heard = line[6:].strip()
            elif line.startswith("RESULT "):
                self._on_result(line[7:].strip())
            elif line == "NONE":
                self._on_result("")
            elif line.startswith("ERROR"):
                self._on_error(line)

    def _consume_pending(self):
        if self.pending_results > 0:
            self.pending_results -= 1
        if self.discard_results > 0:
            self.discard_results -= 1
            return False
        return True

    def _ask_from_screen(self, q, kind):
        """The Try button on "what can you do": asked as if you had said it."""
        self.try_next = (q, kind)

    def _typed_question(self):
        """A question dropped into data\\ask.txt is answered like a spoken one (handy for testing without a microphone)."""
        tried = getattr(self, "try_next", None)
        if tried and self.mode in ("idle", "message", "error", "card"):
            self.try_next = None
            q, kind = tried
            if kind != "screen":                                 # the answer is a card on the bar: the big screen folds away first
                import vo_viewer
                vo_viewer.close()
            self.speaker.stop()
            self.listen_kind, self.target_app, self.shot = "agent", "", None
            self._req = getattr(self, "_req", 0) + 1
            self._set("thinking", q)
            threading.Thread(target=self._run_agent, args=(q, "", None, self._req), name="agent", daemon=True).start()
            return
        dpath = os.path.join(os.path.dirname(self.log_path), "drop.txt")        # test hook: a file path in data\drop.txt acts like a file dropped on the bar
        try:
            with open(dpath, encoding="utf-8") as f:
                dropped = f.read().strip()
            os.remove(dpath)
            if dropped:
                self.file_dropped(dropped)
                return
        except OSError:
            pass
        path = os.path.join(os.path.dirname(self.log_path), "ask.txt")
        try:
            with open(path, encoding="utf-8") as f:
                q = f.read().strip()
            os.remove(path)
        except OSError:
            return
        if q and self.mode in ("idle", "message", "error", "card"):
            self.listen_kind, self.target_app, self.shot = "agent", "", None
            self._req = getattr(self, "_req", 0) + 1
            self._set("thinking", q)
            threading.Thread(target=self._run_agent, args=(q, "", None, self._req), name="agent", daemon=True).start()

    def _on_result(self, text):
        if not self._consume_pending():
            return
        if self.mode != "transcribing":
            return
        if vo_parts.nothing_said(text):                      # silence that the speech model filled with "thank you for watching"
            text = ""
        if not text.strip() and self.listen_kind == "agent" and self.shot:
            text = "What is this?"                           # you drew around something and said nothing: that is the question
        if not text.strip():
            self._set("error", "No speech detected", ERROR_S)
            return
        if self.listen_kind == "agent":
            q = capitalise_first(text.strip())
            shot, self.shot = self.shot, None
            self._req = getattr(self, "_req", 0) + 1
            self._set("thinking", q)
            threading.Thread(target=self._run_agent, args=(q, self.target_app, shot, self._req), name="agent", daemon=True).start()
            return
        try:
            text = vo_user.process_dictation(text) or text
        except Exception as exc:
            self.log("dictation cleanup failed: %r" % (exc,))
        out = capitalise_first(text)
        duration = int((time.monotonic() - self.hold_start) * 1000)
        app = self.target_app
        self.typing = True
        self._set("idle")
        threading.Thread(target=self._type_and_save, args=(out, app, duration), name="typer",
                         daemon=True).start()

    def _answering(self, rid):
        """True while question `rid` is still the one being answered: thinking, or already showing the answer as it is written."""
        if rid != getattr(self, "_req", 0):
            return False
        return self.mode == "thinking" or (self.mode == "card" and bool(self.card) and bool(self.card.get("streaming")))

    def _voice_expected(self):
        try:
            return bool(self.settings().get("agentVoice", True)) and self.speaker._kokoro_alive() and vo_lang.voice(self.speaker.language) is not None
        except Exception:
            return False

    def _voice_done(self):
        """True once the voice has said (nearly) everything it was given."""
        if not (self._sent_q and self._voice_expected()):
            return False
        sp, base = self.speaker, getattr(self, "_play_base", 0)
        if sp.plays - base <= 0:
            return False
        queued = sum(len(" ".join(s.split())) + 1 for s in self._sent_q)
        entry = sp.play_log.get(sp.plays)
        if not entry:
            return False
        return (sp.char_total - getattr(self, "_char_base", 0)) >= queued * 0.9 and time.monotonic() > entry[0] + entry[1] + 0.3

    def _voice_target(self, text, now):
        """How many characters of the answer the voice has reached: what it has already said, plus how far into the piece it is saying now.
        (The voice helper cuts sentences into short pieces; it reports each piece's length and duration when it starts playing.)"""
        sp = self.speaker
        if sp.plays - getattr(self, "_play_base", 0) <= 0:
            return None
        return sp.spoken(getattr(self, "_char_base", 0), now)

    def _with_voice(self, text, show, always=False):
        """The rule for everything EDITH says: what is shown and what is heard begin at the same moment. Says text, and calls show(typed) when the voice starts
        (at once when there is no voice). typed: the answer itself is being read out, so it has to be written at the pace of the voice.
        always: show it even when something else has come up meanwhile, such as a reminder."""
        old, self._cue = self._cue, None
        if old and (old["always"] or old["since"] == self.mode_since):
            old["show"](False)                               # its turn to speak is being taken: it is shown now rather than lost
        spoken = bool(self.settings().get("agentVoice", True))
        if spoken and self.speaker.can_say(text):
            plays, base = self.speaker.plays, self.speaker.char_total
            self.speaker.say(text)
            self._cue = {"plays": plays, "base": base, "until": time.monotonic() + 3.0, "show": show, "since": self.mode_since, "always": always}
            return
        if spoken:
            self.speaker.say(text)
        show(False)

    def _show_cue(self):
        """Every tick: shows what was waiting for the voice, and writes it out as it is said."""
        cue = self._cue
        if cue:
            if self.mode_since != cue["since"] and not cue["always"]:
                self._cue = None                             # you have gone on to something else
            elif self.speaker.plays > cue["plays"] or time.monotonic() > cue["until"]:
                self._cue = None
                cue["show"](self.speaker.plays > cue["plays"])
                card = self.card
                if card and card.pop("_typed", None):
                    self._follow = (card, cue["base"])
        if self._follow:
            card, base = self._follow
            at, quiet, whole = self.speaker.spoken(base), self.speaker.quiet_for(), len(" ".join(card["text"].split()))
            if self.card is not card or self.mode != "card" or at is None or at >= whole - 1 or quiet > 5.0:       # said, closed, or the voice was needed elsewhere
                self._follow = None
                for k in ("streaming", "reveal"):
                    card.pop(k, None)
                card["scroll"] = card.get("_smax", 0)
                if self.card is card and self.mode == "card":
                    self.mode_since = time.monotonic()
                    if card.get("autoclose"):
                        self.mode_until = time.monotonic() + card["autoclose"]
            else:
                card["reveal"], card["scroll"] = max(card["reveal"], int(at)), 10 ** 6

    def _show_live(self):
        """Called every tick: puts the answer text written so far on the card, so it appears while the AI is still typing."""
        lv = getattr(self, "_live", None)
        if not lv or lv[0] != getattr(self, "_req", 0) or len(lv[1]) < 3 or self._cue or self._follow:       # (a finished card is about to be, or is being, read out)
            return
        now = time.monotonic()
        dt = min(0.1, now - getattr(self, "_type_t", now))
        self._type_t = now
        if self.mode == "thinking":
            if self._voice_expected() and self.speaker.plays <= getattr(self, "_play_base", 0) and now - getattr(self, "_live_t", now) < 8.0:
                return                                         # the text starts when the voice does, so both begin together
            self.hits = []
            self._shown = 0.0
            self._seen.add(lv[0])                              # you have seen this one: interrupting it means you're done with it
            self.card = {"kind": "answer", "title": "Answer", "text": lv[1], "reply": lv[1], "live": True, "streaming": True, "scroll": 10 ** 6, "reveal": 0}
            if self._dropped and self._dropped[0] == lv[0]:    # a dropped 3D file can be opened while it is still being described
                import vo_print
                self.card["buttons"] = [("View in 3D", "view3d:" + self._dropped[1])] + vo_print.button(self._dropped[1])
            self._set("card", "")
            self.log("answer text started showing %.1f s after the question, still being written" % (time.monotonic() - getattr(self, "_t_ask", time.monotonic())))
        elif self.mode == "card" and self.card and self.card.get("streaming"):
            c = self.card
            c["text"] = lv[1]
            vt = self._voice_target(lv[1], now) if self._voice_expected() else None
            if vt is not None:                                  # the text follows the voice: each sentence is typed over the time it takes to say
                self._shown = max(self._shown, min(float(len(" ".join(lv[1].split()))), vt))
            else:
                backlog = len(lv[1]) - self._shown              # typed at an even pace that speeds up when the text is arriving faster than it is shown
                rate = min(700.0, 28.0 + backlog * (6.0 if getattr(self, "_finishing", False) else 0.35))
                self._shown = min(float(len(lv[1])), self._shown + rate * dt)
            n = int(self._shown)
            if c.get("reveal") != n:
                c["reveal"] = n
            c["scroll"] = 10 ** 6                              # long answers follow the newest line

    def _run_agent(self, q, app, shot=None, rid=0, again=False):
        t0 = time.monotonic()
        setting = self.settings().get("speechLanguage", "en")
        vo_lang.NOW[0] = self.speaker.language = vo_lang.current(setting, getattr(self, "heard", None), q)
        self.heard = None
        wake = None if shot else vo_wake.switch(q)
        plain_q = vo_wake.match(q) or q
        noting = None if shot else vo_notes.switch(plain_q, self.notes is not None)
        if noting is False:
            wake = None                                       # "stop listening" while it is recording means the recording
        old_notes = not shot and noting is None and vo_notes.wants_last(plain_q)
        import vo_past
        if not shot and wake is None and noting is None and not old_notes and not vo_past.wants(plain_q) and (self._screen(q, app, rid) or self._explain(q, app, rid)):
            return
        written = None
        if noting is False or old_notes:
            try:
                written = self._write_up(noting is False, app, rid, t0)
            finally:
                self._patience = 150
            if written is None:
                return
        vo_agent.STREAMED[0] = False
        self._said_first = False
        if self.settings().get("agentVoice", True) and not shot:
            self.speaker.stop()

            def _say_now(sentence, rid=rid):                 # each finished sentence is spoken while the rest is still being written
                if self._answering(rid):
                    self._sent_q.append(sentence)
                    if not getattr(self, "_said_first", False):
                        self._said_first = True
                        self.log("speaking started %.1f s after the question, answer still being written" % (time.monotonic() - t0))
                    self.speaker.queue(sentence)
            vo_agent.SPEAK_CB[0] = _say_now
        vo_agent.SELECTION[0] = ""
        # asked about a part while in EasyEDA: look at that window
        seen = getattr(self, "target_hwnd", None)
        vo_parts.DESIGN[0] = bool(seen) and vo_parts.is_design_window(w.window_title(seen))
        if vo_parts.DESIGN[0] and vo_parts.wants_picture(q):
            whole = vo_parts.snapshot(seen)                    # the side panel has the value and footprint
            shot = vo_parts.join(shot, whole) if shot else whole
        if app and not shot and vo_bench.selection_trigger(q):      # "explain this": copy what is highlighted where you were
            try:
                vo_agent.SELECTION[0] = w.copy_selection(getattr(self, "target_hwnd", None)).strip()
                self.log("highlighted text: %d characters" % len(vo_agent.SELECTION[0]))
            except Exception as exc:
                self.log("could not read the highlighted text: %r" % (exc,))
        self._live = None
        self._t_ask = t0
        hwnd = getattr(self, "target_hwnd", None)        # where you were when you asked; a later question may be somewhere else
        self._play_base = self.speaker.plays
        self._char_base = self.speaker.char_total
        self._sent_q = []
        if not shot:
            def _write(text, rid=rid):                                                        # the card shows the answer as it is written
                if rid == getattr(self, "_req", 0):
                    if not self._live:
                        self._live_t = time.monotonic()
                    self._live = (rid, text)
            vo_agent.LIVE_CB[0] = _write
        try:
            if app and not shot and vo_bench.needs_selection(q) and not vo_agent.SELECTION[0]:
                card = {"kind": "answer", "title": "Highlighted text", "live": True,
                        "text": "I don't see anything highlighted. Select the text, then ask again.", "reply": "I don't see anything highlighted."}
            else:
                selected = vo_agent.SELECTION[0]
                card = self._switch_wake(wake) if wake is not None else written if written else self._switch_notes(noting, plain_q) if noting is not None else vo_agent.ask_about_picture(q, shot) if shot else vo_agent.ask(q)
                if selected and card.get("edit"):                 # offered, never automatic: pasting where nothing can be typed would press shortcuts
                    card["replace"] = hwnd
            if not card.get("noted"):                        # what "that didn't work" refers to
                vo_daily.LAST[0] = (q, card.get("text") or card.get("reply") or "")
        finally:
            vo_agent.SPEAK_CB[0] = None
            vo_agent.LIVE_CB[0] = None
            self._patience = 150
        if card.get("kind") == "redirect":                  # Claude worked out which feature you meant: run that command
            if again or not self._answering(rid):
                return
            self.log("understood as one of EDITH's own commands")
            vo_agent.NO_REDIRECT.on = True
            try:
                return self._run_agent(card["command"], app, None, rid, again=True)
            finally:
                vo_agent.NO_REDIRECT.on = False
        if card.get("kind") == "recap" and noting is False:
            self._remember_notes(card["text"])
        if self._answering(rid) and self.card and self.card.get("streaming"):       # let the typing catch up with the finished text before the card is swapped
            self._finishing = True
            end = time.monotonic() + 6.0
            while (time.monotonic() < end or self._sent_q and self._voice_expected() and (self.speaker.quiet_for() or 0) < 5.0) and self._answering(rid) and self.card and self.card.get("streaming") \
                    and self._shown < len(" ".join(self.card.get("text", "").split())) - 1 and not self._voice_done():
                time.sleep(0.03)
            self._finishing = False
        streamed = vo_agent.STREAMED[0] and rid == getattr(self, "_req", 0)
        if shot:
            try:
                os.remove(shot)                      # the picture of your screen isn't kept once it has been used
            except OSError:
                pass
        if not self._answering(rid):                 # you asked something else meanwhile: keep this answer and show it when the bar is free
            if rid != getattr(self, "_req", 0) and rid not in self._seen:
                self._later.append((q, card, app, t0))
                self.log("an earlier request finished; its answer is waiting")
            return
        self._deliver(q, card, app, t0, streamed)

    def _show_later(self):
        """An answer that finished while you were busy with something else comes up once the bar is free."""
        if self._later and self.mode == "idle" and not self.typing and not self.tap_pending:
            q, card, app, t0 = self._later.pop(0)
            self._deliver(q, card, app, t0, False)

    def _deliver(self, q, card, app, t0, streamed):
        """Put a finished answer on the bar, say it, and save it in the history."""
        self.hits = []
        if card.get("open"):                         # "connect my Gmail": bring up the control app there
            self.open_dashboard(card["open"])
        if card.get("dock_only"):                    # a new timer goes straight to the docked bar
            def dock(typed):
                self.card = None
                self._set("idle")
            self._with_voice(card.get("reply", ""), dock)
            return
        say = vo_voice.summary(card)

        def show(typed):
            if typed and card.get("kind") in ("answer", "error") and " ".join(say.split()) == " ".join((card.get("text") or "").split()):
                card.update(streaming=True, reveal=0, _typed=True)
            self.hits = []
            self.card = card
            self._set("card", card.get("head") or q)
            if card.get("autoclose") and not card.get("streaming"):
                self.mode_until = time.monotonic() + card["autoclose"]
        if streamed and card.get("kind") == "answer" or card.get("kind") == "recap":        # it has been written out and said already; notes are never read out
            show(False)
        else:
            self._with_voice(say, show)
        self._save_history(q, card.get("reply") or card.get("text") or card.get("title", ""), app, t0)

    def _save_history(self, q, reply, app, t0):
        try:
            ch = vo_agent.CHAT
            ms = int((time.monotonic() - t0) * 1000)
            if ch.get("new_chat") and ch.get("turns"):               # first answer of a new chat: one history row for the whole chat
                ch["entry"] = self.store.add_entry(app, ch["first"] + "  ->  " + reply, ms)["id"]
                ch["new_chat"] = False
                vo_agent.save_chat()
            elif ch.get("entry") and not ch.get("new_chat"):         # a follow-up: the same row, showing the latest answer
                if not self.store.update_entry(ch["entry"], ch["first"] + "  ->  " + reply, ms):
                    ch["entry"] = self.store.add_entry(app, q + "  ->  " + reply, ms)["id"]
            else:
                self.store.add_entry(app, q + "  ->  " + reply, ms)
        except Exception as exc:
            self.log("history save failed: %r" % (exc,))

    def _explain(self, q, app, rid):
        """"How does a motor work": the bar stretches out into a whiteboard, and EDITH draws it while saying it. False when this isn't that kind of question."""
        import vo_board
        import vo_claude
        import vo_pcb
        import vo_viewer
        import vo_classroom
        if vo_pcb.wants(q) or vo_classroom.wants(q):             # "draw me a PCB" is a board to make, not something to explain
            return False
        before = vo_viewer.BOARD[0] if vo_viewer.is_open() else None
        before = before if before and before.__class__ is vo_board.Board and before.now >= 0 and vo_board.follows(q, before) else None
        what = vo_board.topic(q) or (q if before else None)
        if not what or not vo_claude.available() or vo_web.local_only():
            return False
        t0 = time.monotonic()
        if before and before.room():                         # there is space left: answer on the same board, then carry on with the explanation
            self.log("whiteboard: answering on the same board, %d x %d free" % before.room()[2:])
            return self._answer_there(before, q, app, rid, t0)
        board = vo_board.Board(q, what, vo_viewer.tell, before)
        try:
            vo_viewer.show_board(board)
        except (ValueError, OSError) as exc:
            self.log("whiteboard not shown: %s" % exc)
            return False
        self.log("whiteboard: %s" % ("a new one, the last was full" if before else "new"))
        self._seen.add(rid)

        self._tell_board(board, q, app, rid, t0)
        return True

    @staticmethod
    def _ask_claude(system, messages, feed):
        vo_claude.stream(system, messages, max_tokens=6000, on_text=feed, timeout=150)

    @staticmethod
    def _past(q):
        if not vo_agent._same_topic(q):
            vo_agent.new_chat()
        return [{"role": r, "content": t} for turn in vo_agent.CHAT["turns"][-3:] for r, t in zip(("user", "assistant"), turn)]

    def _told(self, q, reply, app, t0):
        vo_daily.LAST[0] = (q, reply)
        vo_agent._record_turn(q, reply)
        self._save_history(q, reply, app, t0)

    def _answer_there(self, board, q, app, rid, t0):
        """Answer a question on the board it is about."""
        import vo_screens
        self._seen.add(rid)
        self.events.put(("board", rid))
        try:
            self._told(q, board.answer(q, self._ask_claude, lambda: rid == getattr(self, "_req", 0), self._past(q)), app, t0)
            self.log("%s: answered in %.1f s" % (getattr(board, "kind", "whiteboard"), time.monotonic() - t0))
            if board.saved:
                vo_screens.keep(board)
        except Exception as exc:
            self.log("whiteboard: no answer: %s" % exc)
            self.events.put(("message", "I couldn't answer that. Try again."))
        return True

    def _screen(self, q, app, rid):
        """"Good morning", "compare these", "open my robot arm project", "show my boards": one of the big everyday screens. False when it is none of them."""
        import vo_board
        import vo_screens
        import vo_viewer
        t0, here = time.monotonic(), vo_viewer.BOARD[0] if vo_viewer.is_open() else None
        ai = vo_claude.available() and not vo_web.local_only()
        import vo_classroom
        asked = vo_classroom.wants(q)
        if asked:                                            # a picture of your Classroom, taken before anything covers it
            shot = vo_classroom.picture(getattr(self, "target_hwnd", None)) if asked == "look" and ai else None
            if not shot:
                return False                                 # no browser in front: the page is opened instead
            self._seen.add(rid)
            screen = vo_screens.Projects(q, picture=shot)
            screen.tell = vo_viewer.tell
            if not self._show_screen(screen):
                os.remove(shot)
                self.events.put(("message", "I couldn't open the big screen."))
                return True
            self._tell_board(screen, q, app, rid, t0)
            return True
        if ai and isinstance(here, (vo_screens.Compare, vo_screens.Recap)) and here.steps and here.follows(q):
            self.log("%s: answering there" % here.kind)
            return self._answer_there(here, q, app, rid, t0)
        try:
            screen = vo_screens.ask(q, here, vo_viewer.tell, w.get_clipboard_files, ai)
        except Exception as exc:
            self.log("screen: %r" % (exc,))
            return False
        import vo_print
        if not screen and ai and isinstance(here, vo_print.Print) and here.whole is not None:
            self._seen.add(rid)
            self.events.put(("board", rid))
            try:
                said = here.talk(q, self._ask_claude, self._past(q))
            except Exception as exc:
                self.log("print: no answer: %s" % exc)
                here.step("I couldn't work that out. Try again.")
                here.order("go", here.steps[-1])
                return True
            if said:
                self._told(q, said, app, t0)
                self.log("print: answered in %.1f s" % (time.monotonic() - t0))
                return True
            self._seen.discard(rid)
        if not screen:
            return False
        self._seen.add(rid)
        if screen is here:                                   # "save this board": done, and it goes on with what it was saying
            self.events.put(("board", rid))
            if here.state == "paused":
                here.order("play")
            return True
        if not self._show_screen(screen):
            self.events.put(("message", "I couldn't open the big screen."))
            return True
        self._tell_board(screen, q, app, rid, t0)
        return True

    def _show_screen(self, screen):
        import vo_viewer
        try:
            vo_viewer.show_board(screen)
            return True
        except (ValueError, OSError) as exc:
            self.log("screen not shown: %s" % exc)
            return False

    def _from_screen(self, screen):
        """A button on one screen opens another, such as a saved board."""
        self.speaker.stop()
        self._req = rid = getattr(self, "_req", 0) + 1
        if self._show_screen(screen):
            threading.Thread(target=self._tell_board, args=(screen, None, None, rid, time.monotonic()), name="screen", daemon=True).start()

    def _tell_board(self, board, q, app, rid, t0):
        """Have a board that is on show written, and say it while it is drawn. Blocking until it is closed or replaced."""
        import vo_screens
        import vo_viewer
        hold, name = [rid], getattr(board, "kind", "whiteboard")

        def write():
            board.write(self._ask_claude, self._past(q) if q else ())
            self.log("%s: %d steps written in %.1f s%s" % (name, len(board.steps), time.monotonic() - t0, ", then %s" % board.error if board.error else ""))
            if board.steps and q and not getattr(board, "private", False):
                self._told(q, " ".join(s["say"] for s in board.steps if not s.get("private")), app, t0)
            if board.saved:                                  # kept while it was still being written
                vo_screens.keep(board)

        def mine(take=False):                                # is the voice still for this board, or have you asked something else since
            if take and self.mode != "listening":
                self._req = getattr(self, "_req", 0) + 1
                hold[0] = self._req
            return hold[0] == getattr(self, "_req", 0)
        if (q or getattr(board, "writes", False)) and not board.still:
            threading.Thread(target=write, name="whiteboard", daemon=True).start()
        time.sleep(0.12)                                     # the stretching shape covers the bar by now
        self.events.put(("board", rid))
        here = lambda: vo_viewer.is_open() and vo_viewer.BOARD[0] is board
        if getattr(board, "silent", False):                  # it neither uses the voice nor waits for it
            board.play(vo_screens.Silent(), False, here, lambda take=False: True)
        else:
            board.play(self.speaker, self._voice_expected(), here, mine)
        if board.error and not board.steps and vo_viewer.is_open() and vo_viewer.BOARD[0] is board:
            vo_viewer.close()
            if name == "recap":
                self._later.append(("Stop recording", vo_notes.failed(board.path, board.what), app, t0))
                return
            self.events.put(("message", board.error if board.error.startswith("Tell me") else "I couldn't compare those. Try again." if name == "compare" else "I couldn't draw that. Try again."))

    def _view_3d(self, path):
        import vo_viewer
        import vo_print
        vo_print.LAST[0] = path if vo_print.printable(path) else vo_print.LAST[0]        # "print this" while looking at it
        try:
            vo_viewer.show(path)
            self.log("3D view: %s" % os.path.basename(path))
            time.sleep(0.12)                                     # the stretching shape covers the card by now
            self.events.put(("view3d", ""))
        except ValueError as exc:
            self.log("3D view failed: %s" % exc)
            self.events.put(("message", str(exc)[:44]))

    def new_chat(self):
        """From the history bar's New chat button: today's chat is closed, the next question starts a new one."""
        vo_agent.new_chat()
        self.log("new chat started from the history bar")
        t = "New chat. I won't remember the earlier ones."
        self.speaker.stop()
        self.hits = []
        self.card = {"kind": "answer", "title": "New chat", "text": t, "reply": t, "live": True, "autoclose": 3}
        self._set("card", "New chat")
        self.mode_until = time.monotonic() + 3

    def show_history_entry(self, question, reply, app=""):
        """Opened from the history bar: show an old chat's answer on the top bar."""
        self.speaker.stop()
        self.hits = []
        self.card = {"kind": "answer", "title": question, "text": reply, "live": True, "reply": reply}
        self._set("card", question)

    def _music_button(self, op):
        """A button on the record player, big or small."""
        c = self.card if self.card and self.card.get("kind") == "music" else None
        if c:
            self.mode_since = time.monotonic()                   # in use: it stays open
        what, _, n = op.partition(":")
        if op == "open":                                         # from the small player to the whole one
            self.card, self.hits = vo_music.card(), []
            self._set("card", "Music")
        elif what == "tab" and c:
            c["tab"], c["scroll"] = n, 0
        elif what == "add":                                      # the type box, ready for your list
            self.open_composer()
            self.compose_text = "Add to my songs: "
        elif what == "mine":
            vo_music.play_mine_from(int(n))
        elif what == "drop":
            songs = vo_music.liked()
            if int(n) < len(songs):
                vo_music.unlike(songs[int(n)])
        elif what == "save":
            ideas = vo_music.suggestions()[0]
            if int(n) < len(ideas):
                vo_music.like([ideas[int(n)]])
        else:
            vo_music.control(op)
            if op == "stop" and c:
                self.card = None
                self._set("idle")

    def card_action(self, action):
        if isinstance(action, str) and action.startswith("connect:"):
            self.card = None
            self._set("idle")
            self.open_dashboard("apps/" + action[8:] if action[8:] else "apps")
        elif action == "copy" and self.card:
            text = self.card.get("text", "")
            links = [src[2] for src in (self.card.get("sources") or [])[:4] if src[2].startswith("http")]
            if links:
                text += "\n\n" + "\n".join("[%d] %s" % (i + 1, u) for i, u in enumerate(links))
            if w.set_clipboard_text(text):
                self.card["copied"] = time.monotonic()
        elif isinstance(action, str) and action.startswith("copycode:") and self.card:
            try:
                with open(action[9:], encoding="utf-8") as f:
                    if w.set_clipboard_text(f.read()):
                        self.card["copied"] = time.monotonic()
            except OSError as exc:
                self.log("could not copy the sketch: %r" % (exc,))
        elif isinstance(action, str) and action.startswith("copytext:") and self.card:
            if w.set_clipboard_text(action[9:]):
                self.card["note"] = "Copied %s. Paste it into EasyEDA's library search." % action[9:]
        elif action == "replace" and self.card and self.card.get("replace"):
            threading.Thread(target=self._replace_selection, args=(self.card,), name="replace", daemon=True).start()
        elif action == "problem" and self.card and not self.card.get("noted"):
            vo_daily.report(self.text, self.card.get("text", ""))
            self.card["noted"] = True
        elif action == "plan:open":
            import vo_screens
            import vo_viewer
            screen = vo_screens.Projects("show my projects")
            screen.tell = vo_viewer.tell
            self.card = None
            self._set("idle")
            self._from_screen(screen)
        elif isinstance(action, str) and action.startswith("todo:") and self.card:
            _, op, item_id = action.split(":", 2)
            self.hits = []
            self.card = vo_bench.tick(item_id, op == "done")
            self.mode_since = time.monotonic()
        elif action == "rec:stop":
            self._stop_recording()
        elif action == "recap:todo" and self.card and self.card.get("todo"):
            card = self.card
            for thing in card.pop("todo"):
                vo_bench.add(thing)
                time.sleep(0.002)                              # their ids are made from the time
            card["todo"] = []
            card["buttons"] = [("Added to your list", "")] + card["buttons"][1:]
            self.mode_since = time.monotonic()
        elif isinstance(action, str) and action.startswith("music:"):
            self._music_button(action[6:])
        elif action == "close":
            self.speaker.stop()
            self.card = None
            self._set("idle")
        elif isinstance(action, str) and action.startswith("edit:") and self.card and self.card.get("send_email"):
            key = action[5:]
            if self.card.get("done"):
                return
            if not self.card.get("editing") and self.bar:
                self.bar.take_focus()
            self.card["editing"] = key
            self.mode_since = time.monotonic()
        elif action == "done_edit" and self.card and self.card.get("editing"):
            self._end_edit()
        elif action == "directions" and self.card and self.card.get("kind") == "place" and not self.card.get("routes"):
            old = self.card
            if old.get("busy"):
                return
            old["busy"] = True

            def _go():
                try:
                    import vo_agent
                    c = vo_agent.t_travel(old["title"], "", (old["lat"], old["lon"]))
                    c["question"] = old.get("question", "")
                    if self.card is old:
                        self.card = c
                        self.mode_since = time.monotonic()
                except Exception as exc:
                    old["busy"] = False
                    self.log("directions failed: %r" % (exc,))
            threading.Thread(target=_go, daemon=True).start()
        elif isinstance(action, str) and action.startswith("timer:"):
            parts = action.split(":", 3)
            op, arg = parts[1], (parts[2] if len(parts) > 2 else "")
            if op in ("pause", "add", "cancel"):
                vo_user.timer_op(arg, op)
                if op == "cancel" and self.mode == "card" and self.card and self.card.get("kind") == "timer":
                    self.card = None
                    self._set("idle")
            elif op == "stop":
                self.speaker.stop()
                self.card = None
                self._set("idle")
            elif op == "again":
                lab = parts[3] if len(parts) > 3 else "Timer"
                vo_user.add_timer(lab, float(arg))
                self.speaker.stop()
                self.card = None
                self._set("idle")
        elif isinstance(action, str) and action.startswith("route:") and self.card and self.card.get("geo"):
            self.card["sel"] = action[6:]
        elif isinstance(action, str) and action.startswith("to:") and self.card:
            self.card.update(to=action[3:], to_name="", alts=[])
        elif isinstance(action, str) and action.startswith("ask:") and self.mode == "card":
            q = action[4:].strip()
            if q:
                self.speaker.stop()
                self.card = None
                self._req = getattr(self, "_req", 0) + 1
                self._set("thinking", q)
                threading.Thread(target=self._run_agent, args=(q, self.target_app, None, self._req), name="agent", daemon=True).start()
        elif isinstance(action, str) and action.startswith(("openfile:", "showfile:")):
            import vo_extra
            try:
                self.log("find a file: " + vo_extra.open_found(action[9:], show=action.startswith("showfile:")))
            except Exception as exc:
                self.log("find a file failed: %r" % (exc,))
        elif isinstance(action, str) and action.startswith("drawing:"):
            path = vo_parts.drawing_file(action[8:])            # only a part drawing EDITH saved herself
            if path:
                os.startfile(path)
        elif isinstance(action, str) and action.startswith("view3d:"):
            self.speaker.stop()                              # you want to look now, not listen
            self._req = getattr(self, "_req", 0) + 1         # and nothing more of that answer is said
            threading.Thread(target=self._view_3d, args=(action[7:],), name="viewer", daemon=True).start()
        elif isinstance(action, str) and action.startswith("print3d:"):
            import vo_print
            vo_print.LAST[0] = action[8:]
            self._from_screen(vo_print.screen("", action[8:]))
        elif action == "runcmd" and self.card and self.card.get("command"):
            card = self.card
            cmd = card.pop("command")                      # one press, one run
            card.update(title="Running...", buttons=None)
            threading.Thread(target=self._run_command, args=(card, cmd), name="command", daemon=True).start()
        elif action in ("move:do", "move:undo") and self.card:
            import vo_extra
            msg = vo_extra.do_move() if action == "move:do" else vo_extra.undo_move()
            ok = msg.startswith("Done")
            self.hits = []
            self.card = {"kind": "answer", "title": "Filed" if ok else "File", "text": msg, "reply": msg, "live": True,
                         "buttons": [("Undo", "move:undo")] if ok else None, "autoclose": 0 if ok else 5}
            self.log("organiser: " + msg)
            self._set("card", "File")
            if not ok:
                self.mode_until = time.monotonic() + 5
        elif isinstance(action, str) and action.startswith("open:"):
            import webbrowser
            webbrowser.open(action[5:])
        elif action == "confirm" and self.card:
            card = self.card
            if card.get("done"):
                return
            if card.get("send_email"):
                self._end_edit()
                m = {"to": (card.get("to") or "").strip(), "subject": card.get("subject", ""), "body": card.get("draft", "")}
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", m["to"]):
                    card["done"] = ""
                    card["to"] = m["to"]
                    card["editing"] = "to"
                    if self.bar:
                        self.bar.take_focus()
                    self.log("send blocked: invalid address")
                    return
                card["done"] = "Sending..."
                threading.Thread(target=self._send_real, args=(card, lambda: (vo_connect.email_send(m["to"], m["subject"], m["body"]),
                                                                              vo_connect.remember_contact(card.get("asked", ""), m["to"])),
                                                              "Sent to " + m["to"]), daemon=True).start()
            elif card.get("send_discord"):
                text = card["send_discord"].get("text")
                if not text:
                    card["done"] = "Say what to post, e.g. 'post on Discord that I'm late'."
                else:
                    card["done"] = "Posting..."
                    card.pop("send_discord")                      # one press, one message
                    threading.Thread(target=self._send_real, args=(card, lambda: vo_connect.discord_post(text), "Posted to Discord"), daemon=True).start()
            elif card.get("send_slack"):
                m = card["send_slack"]
                if not m.get("text"):
                    card["done"] = "Say what to post, e.g. 'post to Slack that I'm late'."
                else:
                    card["done"] = "Posting..."
                    threading.Thread(target=self._send_real, args=(card, lambda: vo_connect.slack_post(m["text"], m["channel"]),
                                                                  "Posted to #" + m["channel"]), daemon=True).start()
            else:
                card["done"] = "Not sent: this is a sample card."

    def _send_real(self, card, fn, ok_msg):
        try:
            fn()
            card["done"] = ok_msg
        except Exception as exc:
            card["done"] = "Failed: " + (str(exc) if isinstance(exc, RuntimeError) else vo_connect._err(exc))[:60]
            self.log("send failed: %r" % (exc,))

    def _run_command(self, card, cmd):
        import vo_computer
        try:
            ok, out = vo_computer.run(cmd)
        except Exception as exc:
            ok, out = False, str(exc)[:200]
        self.log("command %s: %s" % ("ran" if ok else "failed", cmd[:200]))
        card.update(title="Done" if ok else "That didn't work", text=out or ("Finished." if ok else "No details given."))

    def _finish_dictation(self, text, app):
        """The "Polished" clean-up and your writing style for this kind of app. Any trouble leaves the words as they were."""
        try:
            profile = vo_user.load()
            if profile["polish"] == "polished":
                text = vo_style.polish(text, vo_agent._llm)
            if profile["polish"] != "none":
                title = w.window_title(self.target_hwnd) if getattr(self, "target_hwnd", None) else ""
                style = profile["styles"].get(vo_style.place_of(app, title), "normal")
                text = vo_style.apply(text, style, [e["word"] for e in profile["dictionary"]])
        except Exception as exc:
            self.log("writing style failed: %r" % (exc,))
        return text + " "

    def _replace_selection(self, card):
        """Put the rewritten text where the highlighted text was (it is still selected: the bar never takes the focus)."""
        hwnd = card.pop("replace", None)
        if not hwnd or not w.user32.IsWindow(hwnd):
            card["replaced"] = "Window closed"
            return
        card["replaced"] = "Replaced" if w.paste_over(hwnd, card.get("text", "")) else "Press Copy"

    def _type_and_save(self, text, app, duration):
        try:
            # wait until the hotkey keys are released so they do not modify the typed characters
            end = time.monotonic() + 3.0
            while time.monotonic() < end and (self._combo_down() or w.key_down(w.VK_MENU)
                                              or w.key_down(w.VK_CONTROL)):
                time.sleep(0.02)
            text = self._finish_dictation(text, app)
            fg = w.user32.GetForegroundWindow()
            tgt = getattr(self, "target_hwnd", None)
            if tgt and fg != tgt and w.user32.IsWindow(tgt):
                w.user32.SetForegroundWindow(tgt)                        # you moved on while it was transcribing: go back to where you spoke
                time.sleep(0.15)
                fg = w.user32.GetForegroundWindow()
            if tgt and fg != tgt:
                w.set_clipboard_text(text)
                self.events.put(("message", "Copied - you switched windows"))
                self.store.add_entry(app, text.strip(), duration)
                self.log("window changed - copied %d chars to the clipboard" % len(text))
            elif not w.send_unicode_text(text):
                w.set_clipboard_text(text)
                self.events.put(("message", "Couldn't type here - copied"))
                self.log("typing was blocked - copied to the clipboard")
            else:
                self.store.add_entry(app, text.strip(), duration)
                self.log("typed %d chars into %s" % (len(text), app))
        except Exception as exc:
            self.log("typing failed: %r" % (exc,))
        finally:
            self.typing = False

    def _on_error(self, line):
        discard = not self._consume_pending()
        self.log("helper: " + line)
        if discard or self.mode not in ("listening", "transcribing"):
            return
        low = line.lower()
        if "nomic" in low or "audio" in low or "device" in low or "input" in low:
            self._set("error", "No microphone found", ERROR_S)
        else:
            self._set("error", "Speech engine error", ERROR_S)

    # -- dashboard window --
    def open_dashboard(self, page="home"):
        try:
            wins = w.find_windows("EDITH", "Chrome_WidgetWin_1")
            if wins:
                self.server.request_nav(page)
                hwnd = wins[0]
                if w.user32.IsIconic(hwnd):
                    w.user32.ShowWindow(hwnd, w.SW_RESTORE)
                w.user32.SetForegroundWindow(hwnd)
                return
            if not self.edge_exe:
                self.log("Edge not found")
                self._set("error", "Edge not found", ERROR_S)
                return
            self.server.nav_page = page
            profile = os.path.join(self.data_dir, "dashboard-profile")
            args = [self.edge_exe, "--app=" + self.server.url(page), "--user-data-dir=" + profile,
                    "--no-first-run", "--no-default-browser-check", "--window-size=1180,780",
                    "--disable-features=Translate,msEdgeSidebar", "--disable-sync"]
            self.edge_proc = subprocess.Popen(args, creationflags=0)
        except Exception as exc:
            self.log("open dashboard failed: %r" % (exc,))

    def close_dashboard(self):
        try:
            for hwnd in w.find_windows("EDITH", "Chrome_WidgetWin_1"):
                w.user32.PostMessageW(hwnd, w.WM_CLOSE, 0, 0)
        except Exception:
            pass

    def quit_all(self):
        """Close every bar (top bar, history bar), the helper and the dashboard."""
        try:
            for hwnd in w.find_windows("3D View", "Chrome_WidgetWin_1"):
                w.user32.PostMessageW(hwnd, w.WM_CLOSE, 0, 0)
        except Exception:
            pass
        self.quit()
        try:
            w.user32.PostMessageW(None, w.WM_QUIT, 0, 0)
        except Exception:
            pass

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        self.speaker.close()
        self.close_dashboard()
        try:
            self.helper.quit()
        except Exception:
            pass
        if self.server:
            self.server.stop()
        hb = getattr(self, "history_bar", None)
        if hb:
            try:
                hb.destroy()
            except Exception:
                pass
        if self.bar:
            self.bar.destroy()

"""Local files: dictation history and settings (JSON, written atomically)."""
import copy
import json
import os
import threading
import uuid
from datetime import datetime

import vo_lang

LOCK = threading.RLock()

DEFAULT_SETTINGS = {
    "dictationEnabled": True,
    "hotkey": "alt+control",
    "theme": "auto",          # light | dark | auto
    "agentVoice": True,       # the bar reads answers aloud
    "speechLanguage": "en",   # what you speak to it: a code from vo_lang.LANGUAGES, or "auto"
    "speechModel": "small",   # speech recognition: small (fast) or medium (more accurate)
    "speechDevice": "auto",   # auto (graphics card when it can) or cpu
    "wakeWord": False,        # "Hey Edith": the microphone stays open and listens for the name (only on this PC)
    "localOnly": False,       # nothing leaves this PC except weather/maps/stock lookups you ask for: no web search, no cloud AI, no location lookup
}
HOTKEYS = {
    "alt+control": {"label": ["alt", "control"], "vks": [(0xA4, 0xA5, 0x12), (0xA2, 0xA3, 0x11)]},
    "control+shift": {"label": ["control", "shift"], "vks": [(0xA2, 0xA3, 0x11), (0xA0, 0xA1, 0x10)]},
    "alt+shift": {"label": ["alt", "shift"], "vks": [(0xA4, 0xA5, 0x12), (0xA0, 0xA1, 0x10)]},
}


class Store:
    def __init__(self, data_dir):
        self.dir = data_dir
        self._cache = {}
        os.makedirs(self.dir, exist_ok=True)
        self.history_path = os.path.join(self.dir, "history.json")
        self.settings_path = os.path.join(self.dir, "settings.json")

    # -- generic JSON --
    def _read(self, path, default):
        try:
            st = os.stat(path)
            key = (st.st_mtime_ns, st.st_size)
            hit = self._cache.get(path)
            if hit and hit[0] == key:                    # unchanged on disk: no need to read and parse it again
                return copy.deepcopy(hit[1])
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._cache[path] = (key, data)
            return copy.deepcopy(data)
        except (OSError, ValueError):
            return default

    def _write(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    # -- history --
    def history(self):
        """Newest first."""
        with LOCK:
            items = self._read(self.history_path, [])
        if not isinstance(items, list):
            items = []
        items = [i for i in items if isinstance(i, dict) and i.get("id")]
        items.sort(key=lambda i: i.get("time", ""), reverse=True)
        return items

    def add_entry(self, app, text, duration_ms=0):
        entry = {
            "id": uuid.uuid4().hex,
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "app": app or "Unknown app",
            "text": text,
            "durationMs": int(duration_ms),
        }
        with LOCK:
            items = self._read(self.history_path, [])
            if not isinstance(items, list):
                items = []
            items.append(entry)
            self._write(self.history_path, items)
        return entry

    def update_entry(self, entry_id, text, duration_ms=0):
        """Replace the text of an existing history row (a chat grows as you keep talking)."""
        with LOCK:
            items = self._read(self.history_path, [])
            if not isinstance(items, list):
                return False
            for i in items:
                if isinstance(i, dict) and i.get("id") == entry_id:
                    i["text"] = text
                    i["time"] = datetime.now().astimezone().isoformat(timespec="seconds")
                    i["durationMs"] = int(duration_ms)
                    self._write(self.history_path, items)
                    return True
        return False

    def delete_entry(self, entry_id):
        with LOCK:
            items = self._read(self.history_path, [])
            if not isinstance(items, list):
                return False
            keep = [i for i in items if not (isinstance(i, dict) and i.get("id") == entry_id)]
            if len(keep) == len(items):
                return False
            self._write(self.history_path, keep)
            return True

    # -- settings --
    def settings(self):
        with LOCK:
            data = self._read(self.settings_path, {})
        out = dict(DEFAULT_SETTINGS)
        if isinstance(data, dict):
            out.update(data)                  # keys this version doesn't know stay in the file when it is rewritten
        if out["hotkey"] not in HOTKEYS:
            out["hotkey"] = DEFAULT_SETTINGS["hotkey"]
        if out["theme"] not in ("light", "dark", "auto"):
            out["theme"] = "auto"
        out["dictationEnabled"] = bool(out["dictationEnabled"])
        if out["speechLanguage"] not in vo_lang.CODES:
            out["speechLanguage"] = "en"
        if out["speechModel"] not in ("small", "medium"):
            out["speechModel"] = "small"
        return out

    def update_settings(self, patch):
        with LOCK:
            cur = self.settings()
            for k, v in (patch or {}).items():
                if k == "dictationEnabled":
                    cur[k] = bool(v)
                elif k == "hotkey" and v in HOTKEYS:
                    cur[k] = v
                elif k in ("agentVoice", "localOnly", "wakeWord"):
                    cur[k] = bool(v)
                elif k == "speechLanguage" and v in vo_lang.CODES:
                    cur[k] = v
                elif k == "speechDevice" and v in ("auto", "cpu"):
                    cur[k] = v
                elif k == "speechModel" and v in ("small", "medium"):
                    cur[k] = v
                elif k == "theme" and v in ("light", "dark", "auto"):
                    cur[k] = v
            self._write(self.settings_path, cur)
            return cur

"""Spoken answers: the agent reads its answer aloud with an offline voice (no internet)."""
import subprocess
import time

import vo_lang

_PS = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
       "try { $s.SelectVoice('Microsoft Zira Desktop') } catch {}; $s.Rate = 1; "
       "$t = [Console]::In.ReadToEnd(); $s.Speak($t)")


def summary(card):
    """One or two plain sentences for an answer card."""
    if not card:
        return ""
    k = card.get("kind")
    if k in ("weather", "place", "stock") and card.get("reply"):
        return card["reply"]                        # the card already carries the sentence worth saying (day, currency, travel times...)
    if k == "weather":
        city = (card.get("title") or "").split(",")[0]
        return "It's %d degrees and %s in %s. Today's high is %s, low %s." % (
            card.get("temp", 0), (card.get("label") or "").lower(), city, card.get("hi"), card.get("lo"))
    if k == "place":
        return "%s. %s." % (card.get("title", ""), card.get("address", "")) if card.get("address") else card.get("title", "")
    if k == "stock":
        return "%s is at %s." % (card.get("title", ""), card.get("price"))
    if k == "email":
        if card.get("action") != "draft":
            return card.get("reply") or "Here is your inbox."
        return "Here's your draft to %s. Subject: %s. Check it, then press Send." % (card.get("to_name") or card.get("to") or "someone", card.get("subject"))
    if k in ("calendar", "slack", "jira", "shop"):
        return "Here's your %s." % (card.get("title") or k)
    return card.get("reply") or card.get("text") or ""


class Speaker:
    """Speaks through the offline Kokoro voice (kokoro_speak.py); falls back to the Windows voice if it is missing."""

    def __init__(self):
        import os
        import sys
        self.proc = None          # Windows-voice fallback process
        self.language = "en"      # the language being spoken; the bar sets it for each question
        self.k = None             # Kokoro helper process
        self.plays = 0            # how many sentences have actually started playing (the helper says so): the card types its text when the voice starts
        self.play_log = {}        # play number -> (time it started, how long it lasts, letters said before it, letters in it) for each piece of speech
        self.char_total = 0       # letters (plus a space between pieces) the voice has started saying in all: the card types each sentence over exactly that time
        here = os.path.dirname(os.path.abspath(__file__))
        if os.path.isfile(os.path.join(here, "models", "kokoro", "kokoro-v1.0.int8.onnx")):
            py = os.path.join(os.path.dirname(sys.executable), "python.exe")
            try:
                self.k = subprocess.Popen([py if os.path.isfile(py) else sys.executable, os.path.join(here, "kokoro_speak.py")],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          creationflags=0x08000000)
                import threading
                threading.Thread(target=self._read_helper, args=(self.k,), daemon=True).start()
            except Exception:
                self.k = None

    def _read_helper(self, proc):
        try:
            for raw in proc.stdout:
                if raw.startswith(b"PLAY "):
                    try:
                        dur = float(raw.split()[1])
                    except (ValueError, IndexError):
                        dur = 2.0
                    try:
                        nch = int(raw.split()[2])
                    except (ValueError, IndexError):
                        nch = 0
                    try:
                        lead, tail = map(float, raw.split()[3:5])
                    except ValueError:
                        lead = tail = 0.0
                    self.play_log[self.plays + 1] = (time.monotonic() + lead, max(0.2, dur - lead - tail), self.char_total, nch)
                    self.play_log.pop(self.plays - 300, None)
                    self.char_total += nch + 1
                    self.plays += 1
        except Exception:
            pass

    # -- the clock: everything that shows text while it is spoken follows this, never a speed of its own
    def spoken(self, base=0, now=None):
        """The letter the voice has got to, counted from char_total == base. None when it hasn't begun."""
        entry = self.play_log.get(self.plays)
        if not entry or entry[2] < base:
            return None
        start, dur, before, nch = entry
        return before - base + nch * min(1.0, max(0.0, ((now or time.monotonic()) - start) / dur))

    def quiet_for(self, now=None):
        """Seconds since the last piece ended (below 0 while it is still being said). None when nothing was said yet."""
        entry = self.play_log.get(self.plays)
        return (now or time.monotonic()) - entry[0] - entry[1] if entry else None

    def can_say(self, text):
        """Will this be said by a voice that reports how far it is?"""
        return bool((text or "").strip()) and self._kokoro_alive() and vo_lang.speakable(self.language, text) is not None

    def _kokoro_alive(self):
        return self.k is not None and self.k.poll() is None

    def _send(self, verb, text, voice):
        self.k.stdin.write(("VOICE %s %s\n%s %s\n" % (voice[0], voice[1], verb, text)).encode("utf-8"))
        self.k.stdin.flush()

    def say(self, text):
        self.stop()
        text = " ".join((text or "").split())
        voice = vo_lang.speakable(self.language, text)
        if not text or not voice:                  # no voice for this language: the answer is only shown
            return
        if self._kokoro_alive():
            try:
                self._send("SAY", text, voice)
                return
            except Exception:
                pass
        if voice[0] != "en-us":                    # the Windows voice below only reads English
            return
        try:
            self.proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS],
                                         stdin=subprocess.PIPE, creationflags=0x08000000)
            self.proc.stdin.write(text.encode("utf-8"))
            self.proc.stdin.close()
        except Exception:
            self.proc = None

    def queue(self, text):
        """Add the next sentence to what is being said (used while an answer is still being written)."""
        text = " ".join((text or "").split())
        voice = vo_lang.speakable(self.language, text)
        if text and voice and self._kokoro_alive():
            try:
                self._send("QUEUE", text, voice)
            except Exception:
                pass

    def stop(self):
        if self._kokoro_alive():
            try:
                self.k.stdin.write(b"STOP\n")
                self.k.stdin.flush()
            except Exception:
                pass
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass

    def close(self):
        self.stop()
        if self._kokoro_alive():
            try:
                self.k.stdin.write(b"QUIT\n")
                self.k.stdin.flush()
                self.k.wait(timeout=1.5)
            except Exception:
                try:
                    self.k.kill()
                except Exception:
                    pass

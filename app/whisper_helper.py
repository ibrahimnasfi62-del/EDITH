"""Local speech-to-text engine for the bar (Whisper through faster-whisper, fully offline).

Talks to the bar over stdin/stdout, same protocol as speech_helper.ps1:
  in : START | STOP | QUIT | FILE <wav path>  (FILE is for self-tests) | WAKE ON|OFF|PAUSE|GO|CANCEL ("Hey Edith") | NOTES ON|OFF
  out: READY | LISTENING | LEVEL <0-100> | RESULT <text> | NONE | ERROR <message> | WOKE | ASKED <text> | UNWOKE | NOTE <text> | NOTESDONE
"""
import ctypes
import gc
import glob
import os
import queue
import sys
import threading
import time
import wave
from ctypes import wintypes as wt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "libs"))
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

import numpy as np  # noqa: E402
import vo_notes  # noqa: E402
import vo_wake  # noqa: E402

RATE = 16000
CHUNK = 1600  # 100 ms
LOCK = threading.Lock()


def say(line):
    with LOCK:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


# ---- microphone capture through winmm (no extra packages) -----------------------------------
winmm = ctypes.WinDLL("winmm")


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wt.WORD), ("nChannels", wt.WORD), ("nSamplesPerSec", wt.DWORD),
                ("nAvgBytesPerSec", wt.DWORD), ("nBlockAlign", wt.WORD), ("wBitsPerSample", wt.WORD),
                ("cbSize", wt.WORD)]


class WAVEHDR(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wt.DWORD), ("dwBytesRecorded", wt.DWORD),
                ("dwUser", ctypes.c_size_t), ("dwFlags", wt.DWORD), ("dwLoops", wt.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


winmm.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wt.UINT, ctypes.POINTER(WAVEFORMATEX),
                             ctypes.c_size_t, ctypes.c_size_t, wt.DWORD]
for fn in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
    getattr(winmm, fn).argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wt.UINT]
for fn in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
    getattr(winmm, fn).argtypes = [ctypes.c_void_p]


class Mic:
    N = 8

    def __init__(self, heard=None):
        self.heard = heard                     # given: each tenth of a second goes there as it comes, and nothing is kept
        self.h = ctypes.c_void_p()
        self.hdrs = []
        self.bufs = []
        self.frames = []
        self.running = False
        self.thread = None

    def open(self):
        fmt = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
        rc = winmm.waveInOpen(ctypes.byref(self.h), 0xFFFFFFFF, ctypes.byref(fmt), 0, 0, 0)
        if rc != 0:
            raise OSError("no microphone (waveInOpen %d)" % rc)
        for _ in range(self.N):
            buf = ctypes.create_string_buffer(CHUNK * 2)
            hdr = WAVEHDR()
            hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
            hdr.dwBufferLength = CHUNK * 2
            winmm.waveInPrepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            winmm.waveInAddBuffer(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.bufs.append(buf)
            self.hdrs.append(hdr)
        self.frames = []
        self.running = True
        winmm.waveInStart(self.h)
        self.thread = threading.Thread(target=self._pump, daemon=True)
        self.thread.start()

    def _pump(self):
        while self.running:
            for hdr, buf in zip(self.hdrs, self.bufs):
                if hdr.dwFlags & 1:  # WHDR_DONE
                    n = hdr.dwBytesRecorded
                    data = bytes(buf.raw[:n])
                    s = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
                    if self.heard:
                        if s.size:
                            self.heard(s, float(np.sqrt(np.mean(s * s))))
                    elif s.size:
                        self.frames.append(data)
                        rms = float(np.sqrt(np.mean(s * s)))
                        say("LEVEL %d" % min(100, int(rms * 450)))
                    hdr.dwFlags &= ~1
                    hdr.dwBytesRecorded = 0
                    winmm.waveInAddBuffer(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            time.sleep(0.02)

    def close(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=1)
        winmm.waveInReset(self.h)
        for hdr in self.hdrs:
            winmm.waveInUnprepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
        winmm.waveInClose(self.h)
        self.hdrs, self.bufs = [], []
        pcm = b"".join(self.frames)
        return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


# ---- the model -------------------------------------------------------------------------------
model = None


SETTINGS = os.path.join(HERE, "data", "settings.json")
LOADED = [None]                      # the model in memory
BUSY = threading.Lock()


def _setting(key, default):
    try:
        import json as _j
        with open(SETTINGS, encoding="utf-8") as f:
            return str(_j.load(f).get(key) or default).strip().lower()
    except Exception:
        return default


MEETING_MODEL = "large-v3"           # hears dialects best: used while a recording runs, when it is on this PC
RECORDING = [False]
BIG_FAILED = [False]                 # it didn't fit on the graphics card: don't try again until the next start


def _model_name():
    """"small" (fast) or "medium" (more accurate, about 3x slower), if that model is on this PC. A recording gets the
    large one, on the graphics card only: on the processor it can't keep up with people talking."""
    if (RECORDING[0] and not BIG_FAILED[0] and _wanted_device() == "cuda"
            and os.path.isfile(os.path.join(HERE, "models", MEETING_MODEL, "model.bin"))):
        return MEETING_MODEL
    name = _setting("speechModel", "small")
    return name if os.path.isfile(os.path.join(HERE, "models", name, "model.bin")) else "small"


DEVICE = ["cpu"]                     # where the model in memory runs: "cuda" (graphics card) or "cpu"
GPU_BROKEN = [False]                 # set when the graphics card failed once: stay on the processor
GPU_DIR = os.path.join(HERE, "gpu_libs", "nvidia")


def _add_gpu_libraries():
    """NVIDIA's libraries, kept in gpu_libs inside this folder: Windows has to be told where they are."""
    found = [d for d in glob.glob(os.path.join(GPU_DIR, "*", "bin")) if os.path.isdir(d)]
    for d in found:
        os.add_dll_directory(d)
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    return bool(found)


HAS_GPU_LIBS = _add_gpu_libraries()
GPU_MARK = os.path.join(HERE, "data", "gpu_trying.txt")       # there only while the card is being started
GPU_BROKEN[0] = os.path.exists(GPU_MARK)


def _wanted_device():
    return "cuda" if HAS_GPU_LIBS and not GPU_BROKEN[0] and _setting("speechDevice", "auto") != "cpu" else "cpu"


def _open(name, device):
    from faster_whisper import WhisperModel
    kind = "int8_float16" if device == "cuda" else "int8"
    m = WhisperModel(os.path.join(HERE, "models", name), device=device, compute_type=kind, cpu_threads=4)
    list(m.transcribe(np.zeros(RATE, dtype=np.float32), beam_size=1, language="en")[0])     # warm-up; a missing library shows up here
    return m


def load():
    global model
    name, device = _model_name(), _wanted_device()
    model, why = None, ""
    gc.collect()                                            # free the old one first: the card's memory is shared with other programs
    try:
        if device == "cuda":
            os.makedirs(os.path.dirname(GPU_MARK), exist_ok=True)
            open(GPU_MARK, "w").close()
        try:
            model = _open(name, device)
        except Exception:
            if name != MEETING_MODEL:
                raise
            BIG_FAILED[0] = True                        # other programs hold too much of the card: the usual model still fits
            gc.collect()
            name = _model_name()
            model = _open(name, device)
        if device == "cuda":
            os.remove(GPU_MARK)
    except Exception as exc:
        if device != "cuda":
            raise
        why = "the graphics card failed: %s" % " ".join(str(exc).split())[:160]
        GPU_BROKEN[0], device = True, "cpu"
        name = _model_name()                            # never the large one on the processor
        model = _open(name, device)
    LOADED[0], DEVICE[0] = name, device
    if device == "cpu" and not why:
        why = ("no NVIDIA libraries" if not HAS_GPU_LIBS else "it failed last time" if GPU_BROKEN[0] else "turned off in Settings")
    say(("DEVICE %s %s" % (device, why)).strip())
    say("MODEL " + name)


_VOCAB = {"key": None, "prompt": None}


def _vocab_prompt():
    """The user's dictionary as a hint for Whisper; the file is only read again when it changes."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "user.json")
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
        if _VOCAB["key"] != key:
            import json as _j
            with open(path, encoding="utf-8") as f:
                _w = [e["word"] for e in _j.load(f).get("dictionary", [])][:60]
            _VOCAB["key"], _VOCAB["prompt"] = key, (("Vocabulary: " + ", ".join(_w) + ".") if _w else None)
    except Exception:
        _VOCAB["prompt"] = None
    return _VOCAB["prompt"]


# Hints that make Whisper spell the words you actually say: gear, apps, units. Your own dictionary is added after them.
BASE_PROMPT = ("Technical vocabulary: Arduino, ESP32, Raspberry Pi, NEMA 17, stepper motor, servo, MG90S, MG996R, torque, gearbox, "
               "Claude, EDITH, Gmail, CAD, 3D printing, PETG.")


WORDS = [""]                                                 # what is likely to be said just now, from the bar: printing words while a print is on show


SWAP = threading.Lock()


def swap():
    """Into or out of a recording: the other model is loaded beside the one at work, which goes on listening meanwhile."""
    global model
    with SWAP:
        name = _model_name()
        if model is None or name == LOADED[0] or DEVICE[0] != "cuda" or _wanted_device() != "cuda":
            return
        try:
            new = _open(name, "cuda")
        except Exception:
            if name == MEETING_MODEL:
                BIG_FAILED[0] = True                    # other programs hold too much of the card: the usual model carries on
            return
        with BUSY:
            model, LOADED[0] = new, name
        gc.collect()
    say("MODEL " + name)


def refresh():
    """Load the other model if you changed it: done while you are still talking, so the answer is not held up."""
    if SWAP.locked():                                   # one is on its way; the one in memory answers until then
        return
    with BUSY:
        if model is None or _model_name() != LOADED[0] or _wanted_device() != DEVICE[0]:
            load()


def _language():
    """'en' by default (faster and more accurate than auto-detect). Chosen in the control app; None means detect it."""
    lang = _setting("speechLanguage", "en")
    return None if lang == "auto" else lang


MEETING = ("en", "ar")               # a recording listens for these besides your chosen language: meetings switch between them
TOO_SHORT = 2 * RATE                 # under two seconds there is too little to tell the language from


def _meeting_language(audio, before):
    """Which language is this piece of a meeting in? Arabic of any dialect counts as Arabic. None: let Whisper pick from all of them."""
    chosen = _language()
    if chosen is None:
        return None
    if before and audio.size < TOO_SHORT:
        return before
    odds = dict(model.detect_language(audio)[2])
    return max(dict.fromkeys((chosen,) + MEETING), key=lambda code: odds.get(code, 0.0))


def transcribe(audio):
    if audio.size < RATE * 0.25 or float(np.sqrt(np.mean(audio * audio))) < 0.003:
        say("NONE")
        return
    try:
        lang = _language()
        mine = _vocab_prompt()
        hints = [BASE_PROMPT if lang == "en" else None, WORDS[0] if lang == "en" else None, mine]                     # English hints would pull other languages towards English
        refresh()

        def hear():
            segs, info = model.transcribe(audio, beam_size=5, best_of=5, temperature=(0.0, 0.2, 0.4), language=lang, vad_filter=True,
                                          condition_on_previous_text=False, initial_prompt=" ".join(h for h in hints if h) or None,
                                          vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 250})
            return " ".join(s.text.strip() for s in segs).strip(), info

        with BUSY:
            try:
                text, info = hear()
            except Exception:
                if DEVICE[0] != "cuda":
                    raise
                GPU_BROKEN[0] = True                        # the card ran out of memory or stopped: do this one on the processor
                load()
                text, info = hear()
    except Exception as exc:
        say("ERROR transcribe: %s" % exc)
        return
    if text:
        say("HEARD " + (lang or info.language))
    say("RESULT " + text.replace("\n", " ") if text else "NONE")


# ---- "Hey Edith": the microphone stays open and each thing said is checked for her name ----
class Wake:
    def __init__(self):
        self.mic, self.paused, self.until = None, False, 0.0      # until: she has been called and is waiting for what you want
        self.wake, self.notes = False, False                      # why the microphone is open: her name, class notes
        self.said_in = None                                       # the language of the last thing heard in a recording
        self.heard = queue.Queue()
        self.cutter = vo_wake.Cutter()
        threading.Thread(target=self._run, daemon=True).start()

    def _follow(self):
        """The microphone is open exactly while there is a reason for it."""
        if (self.wake or self.notes) and self.mic is None:
            self.cutter.reset()
            mic = Mic(heard=lambda s, rms: self.heard.put((s, rms)))
            mic.open()
            self.mic = mic
        elif not (self.wake or self.notes) and self.mic is not None:
            mic, self.mic, self.until = self.mic, None, 0.0
            mic.close()

    def command(self, what):
        try:
            if what in ("ON", "OFF"):
                self.wake = what == "ON"
                self._follow()
            elif what == "PAUSE":                                 # you are holding the keys, or she is talking
                self.paused, self.until = True, 0.0
            elif what == "GO":
                self.paused = False
            elif what == "CANCEL":
                self.until = 0.0
                self.cutter.reset()
            elif what == "NOTES ON":
                self.notes, self.said_in = True, None
                RECORDING[0] = True
                threading.Thread(target=swap, daemon=True).start()
                self.cutter.far(True)
                try:
                    self._follow()
                except OSError as exc:
                    self.notes = RECORDING[0] = False
                    threading.Thread(target=swap, daemon=True).start()
                    self.cutter.far(False)
                    say("NOTESFAIL %s" % exc)
            elif what == "NOTES OFF":
                self.heard.put((None, "last"))                    # after everything already heard
        except OSError as exc:
            self.wake = self.notes = False
            say("ERROR wake: %s" % exc)

    def _run(self):
        while True:
            try:
                chunk, rms = self.heard.get(timeout=0.2)
            except queue.Empty:
                chunk, rms = None, 0.0
            try:
                if isinstance(rms, str):                          # the lesson is over: what is half said counts too
                    said = self.cutter.said
                    self.cutter.reset()
                    if said:
                        self._understand(np.concatenate(said))
                    self.notes = False
                    self.cutter.far(False)
                    self._follow()
                    say("NOTESDONE")
                    RECORDING[0] = False
                    threading.Thread(target=swap, daemon=True).start()        # back to the usual model
                    continue
                if self.paused or self.mic is None:
                    said = self.cutter.said
                    self.cutter.reset()
                    if self.notes and len(said) > 3:              # cut off by the keys or her voice: the words before that still count
                        self._understand(np.concatenate(said))
                    continue
                if chunk is not None:
                    if self.until or self.notes:                  # the bar shows that it hears you
                        say("LEVEL %d" % min(100, int(rms * 450)))
                    said = self.cutter.feed(chunk, rms)
                    if said is not None:
                        self._understand(np.concatenate(said))
                if self.until and not self.cutter.busy and time.monotonic() > self.until:
                    self.until = 0.0
                    say("UNWOKE")
            except Exception as exc:                              # one bad moment must not stop the listening
                self.cutter.reset()
                say("ERROR wake: %s" % type(exc).__name__)

    def _understand(self, audio):
        lang = _language()
        meeting = self.notes and not self.until
        if meeting:                                               # someone on the other side of the table: bring them up to a normal loudness
            audio = audio * min(8.0, 0.5 / max(0.02, float(np.abs(audio).max())))
        with BUSY:
            if model is None:
                return
            if meeting:
                lang = self.said_in = _meeting_language(audio, self.said_in)
            hint = "The assistant is called Edith." if lang in (None, "en") else None    # her name, for the spelling; not the call itself, or Whisper leaves it out
            if self.notes:
                hint = _VOCAB["prompt"] if lang in (None, "en") else None                # an English word list would pull Arabic into English
            segs, info = model.transcribe(audio, beam_size=5 if self.until or self.notes else 1, language=lang, vad_filter=True,
                                          condition_on_previous_text=False, initial_prompt=hint)
            unsure = -1.4 if info.language == "ar" else -1.1      # dialects score lower even when they are heard right
            text = " ".join(s.text.strip() for s in segs if s.no_speech_prob < 0.6 and not (self.notes and s.avg_logprob < unsure)).strip()
        if (self.paused or self.mic is None) and not self.notes:
            return
        if self.until:                                            # this is what you wanted
            self.until = 0.0
            again = vo_wake.match(text)
            text = text if again is None else again
            say("ASKED " + text.replace("\n", " ") if text else "UNWOKE")
            return
        asked = vo_wake.match(text)
        if self.notes and (asked is None or vo_notes.switch(asked, True) is None and not self.wake):
            if text:
                say("NOTE " + text.replace("\n", " "))
            return
        if asked is None:
            return                                                # not for her: forgotten
        say("HEARD " + (lang or info.language))
        say("WOKE")
        if len(asked.split()) >= 2:
            say("ASKED " + asked.replace("\n", " "))
        else:
            self.until = time.monotonic() + 6.0


def read_wav(path):
    with wave.open(path, "rb") as w:
        raw = w.readframes(w.getnframes())
        ch, rate = w.getnchannels(), w.getframerate()
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if rate != RATE:
        a = np.interp(np.linspace(0, a.size, int(a.size * RATE / rate), endpoint=False), np.arange(a.size), a).astype(np.float32)
    return a


def main():
    try:
        load()
    except Exception as exc:
        say("ERROR engine: %s" % exc)
        return
    say("READY")
    mic, wake = None, Wake()
    for line in sys.stdin:
        cmd = line.strip()
        if cmd.startswith("WAKE "):
            wake.command(cmd[5:])
        elif cmd in ("NOTES ON", "NOTES OFF"):
            wake.command(cmd)
        elif cmd == "START":
            wake.command("PAUSE")
            try:
                mic = Mic()
                mic.open()
                say("LISTENING")
                threading.Thread(target=refresh, daemon=True).start()
            except Exception as exc:
                mic = None
                say("ERROR nomic: %s" % exc)
        elif cmd == "STOP" and mic:
            time.sleep(0.25)          # keep the last syllable
            m, mic = mic, None
            audio = m.close()
            threading.Thread(target=transcribe, args=(audio,), daemon=True).start()
        elif cmd.startswith("WORDS"):
            WORDS[0] = cmd[5:].strip()
        elif cmd.startswith("FILE "):
            threading.Thread(target=transcribe, args=(read_wav(cmd[5:]),), daemon=True).start()
        elif cmd == "QUIT":
            break


if __name__ == "__main__":
    main()

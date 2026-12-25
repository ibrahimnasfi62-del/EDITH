"""Offline neural voice (Kokoro) for the bar. Reads lines on stdin:  SAY <text> | VOICE <language> <voice> | STOP | QUIT   Prints READY / ERROR."""
import glob
import os
import tempfile
import sys
import threading
import wave
import winsound

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "libs"))
sys.path.append(os.path.join(HERE, "piper_libs"))
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
sys.stdin.reconfigure(encoding="utf-8")

import numpy as np  # noqa: E402

VOICE = "af_heart"
latest = [0]


def main():
    try:
        from kokoro_onnx import Kokoro
        k = Kokoro(os.path.join(HERE, "models", "kokoro", "kokoro-v1.0.int8.onnx"),
                   os.path.join(HERE, "models", "kokoro", "voices-v1.0.bin"))
        voices = k.get_voices()
        voice = VOICE if VOICE in voices else voices[0]
        k.create("Ready.", voice=voice, speed=1.0, lang="en-us")       # warm-up
    except Exception as exc:
        print("ERROR " + str(exc), flush=True)
        return
    print("READY", flush=True)
    piper = {}                                    # model name -> loaded Piper voice (the languages Kokoro can't speak)

    def piper_voice(name):
        if name not in piper:
            from piper import PiperVoice
            piper.clear()                         # keep one in memory
            piper[name] = PiperVoice.load(os.path.join(HERE, "models", "piper", name + ".onnx"))
        return piper[name]

    import queue
    import re
    todo = queue.Queue()          # (ticket, sentence) waiting to be turned into sound
    ready = queue.Queue()         # (ticket, wav path) waiting to be played, in order

    def quiet(path):
        """Seconds of silence before the first and after the last sound, so the text can follow the words themselves."""
        with wave.open(path, "rb") as wf:
            s, rate = np.abs(np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)), float(wf.getframerate() * wf.getnchannels())
        loud = np.flatnonzero(s > 650)
        return (loud[0] / rate, (len(s) - loud[-1]) / rate) if len(loud) else (0.0, 0.0)

    def synth_loop():
        n = 0
        while True:
            ticket, text, lang, who = todo.get()
            if ticket != latest[0]:
                continue
            try:
                n += 1
                path = os.path.join(tempfile.gettempdir(), "edith_say_%d_%d.wav" % (ticket, n))
                if lang == "piper":
                    with wave.open(path, "wb") as w:
                        piper_voice(who).synthesize_wav(text, w)
                else:
                    samples, rate = k.create(text, voice=who if who in voices else voice, speed=1.0, lang=lang)
                    with wave.open(path, "wb") as w:
                        w.setnchannels(1)
                        w.setsampwidth(2)
                        w.setframerate(rate)
                        w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
                if ticket != latest[0]:
                    os.remove(path)
                    continue
                ready.put((ticket, path, len(text)) + quiet(path))
            except Exception as exc:
                print("ERROR " + str(exc), flush=True)

    def play_loop():
        while True:
            ticket, path, nchars, lead, tail = ready.get()          # the next sentence is already being made while this one plays
            try:
                if ticket == latest[0]:
                    import time as _t
                    with wave.open(path, "rb") as wf:
                        dur = wf.getnframes() / float(wf.getframerate())
                    # asynchronous play, so a STOP (purge) really cuts it off; this loop just waits out the length of the sound
                    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                    t0 = _t.time()
                    print("PLAY %.2f %d %.2f %.2f" % (dur, nchars, lead, tail), flush=True)
                    while _t.time() - t0 < dur + 0.05 and ticket == latest[0]:
                        _t.sleep(0.02)
                    print("PLAYED %.1f of %.1f" % (_t.time() - t0, dur), flush=True)
            except Exception:
                pass
            try:
                os.remove(path)
            except OSError:
                pass

    threading.Thread(target=synth_loop, daemon=True).start()
    threading.Thread(target=play_loop, daemon=True).start()
    for old in glob.glob(os.path.join(tempfile.gettempdir(), "edith_say_*.wav")):
        try:
            os.remove(old)
        except OSError:
            pass

    first_of_answer = [True]
    speaking = ["en-us", voice]                 # changed by "VOICE <language> <voice>"

    def sentences(text):
        """Cut text into short chunks at sentence ends, then at commas or conjunctions. The voice makes sound about 3x faster than it plays it,
        so a short first chunk (about 40 characters) starts playing within half a second and the rest is made while it plays."""
        parts = [p.strip() for p in re.split(r"(?<=[.!?\u061f\u06d4])\s+|(?<=[\u3002\uff01\uff1f])", text) if p.strip()]
        out = []
        for p in parts:
            limit = 42 if first_of_answer[0] else 95
            while len(p) > limit:
                cut = -1
                for m in re.finditer(r"[,;:]\s|\s(?:and|but|which|because|so|while|where|when|that|or)\s", p):
                    if 22 <= m.start() <= limit + 15:
                        cut = m.end() if p[m.start()] in ",;:" else m.start() + 1
                        break
                if cut < 0:
                    cut = p.rfind(" ", 0, limit)
                    if cut < 15:
                        break
                out.append(p[:cut].strip())
                p = p[cut:].strip()
                first_of_answer[0] = False
                limit = 95
            out.append(p)
            first_of_answer[0] = False
        return out

    for line in sys.stdin:
        line = line.rstrip("\n")
        if line.startswith("VOICE "):
            speaking[:] = line.split()[1:3]
        elif line.startswith("SAY ") or line.startswith("QUEUE "):
            if line.startswith("SAY "):
                latest[0] += 1                   # a new answer: drop whatever was being said
                first_of_answer[0] = True
                winsound.PlaySound(None, winsound.SND_PURGE)
                text = line[4:]
            else:
                text = line[6:]                  # the next sentence of the answer being said
            for sent in sentences(text):
                todo.put((latest[0], sent, speaking[0], speaking[1]))
        elif line == "STOP":
            first_of_answer[0] = True
            latest[0] += 1
            winsound.PlaySound(None, winsound.SND_PURGE)
        elif line == "QUIT":
            break


if __name__ == "__main__":
    main()

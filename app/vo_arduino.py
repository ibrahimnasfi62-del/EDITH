"""Arduino helper: say what you want it to do, get a sketch with its wiring, checked by the Arduino program's own compiler.
Nothing is uploaded to a board; that stays in your hands, in the Arduino program."""
import glob
import os
import re
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(HERE, "data", "arduino")
CLI = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Arduino IDE", "resources", "app", "lib", "backend", "resources", "arduino-cli.exe")
BUILTIN = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Arduino15", "libraries")       # Servo, Stepper... the Arduino program adds these itself
BOARDS = {"uno": "arduino:avr:uno", "nano": "arduino:avr:nano", "mega": "arduino:avr:mega"}       # the ones that are quick to check
NAMES = {"uno": "Uno", "nano": "Nano", "mega": "Mega", "esp32": "ESP32"}

_BOARD = r"(?:arduino|esp ?32)"
_ASK = re.compile(r"\b(?:write|make|give|create|generate|code|program|need)\b.*\b" + _BOARD + r"\b.*\b(?:code|sketch|program)\b"
                  r"|\b(?:write|make|give|create|generate|need)\b.*\b(?:code|sketch|program)\b.*\b(?:" + _BOARD + r"|servos?|stepper)\b"
                  r"|^\W*(?:can you |could you |please )?(?:write|make|give me|create|generate)\b.*\b" + _BOARD + r" (?:code|sketch|program)\b"
                  r"|^\W*(?:can you |could you |please )?(?:program|code) (?:my |the |an? )?" + _BOARD + r"\b", re.I)

ASK = ("You write Arduino sketches for a student. Unless they name another board it is an Arduino Uno. Use only the libraries that come with "
       "the Arduino program (Servo, Stepper, Wire, EEPROM, LiquidCrystal) unless they ask for more. Keep it short and clear, with a few comments. "
       "Answer in exactly this form and nothing else:\n"
       "NAME: two or three words\nBOARD: uno, nano, mega or esp32\nABOUT: one or two plain sentences on what it does\n"
       "WIRING:\n- one line for each connection, with the pin; say when a motor needs its own power\n"
       "CODE:\n```cpp\nthe whole sketch\n```")


def wants(q):
    return bool(_ASK.search(q or ""))


def parse(answer):
    """-> {"name", "board", "about", "wiring", "code"}, or None when it isn't a sketch."""
    code = re.search(r"```[a-z+]*\s*\n(.*?)```", answer or "", re.S)
    if not code or "setup" not in code.group(1):
        return None
    head = answer[:code.start()]
    part = lambda key: (re.search(r"^\W*%s\s*:\s*(.*)$" % key, head, re.M | re.I) or [None, ""])[1].strip(" *")
    wiring = re.search(r"WIRING\s*:?\**\s*\n(.*?)(?:\n\W*CODE\b|\Z)", head, re.S | re.I)
    name = " ".join(re.sub(r"[^A-Za-z0-9 ]+", " ", part("NAME")).split()[:4]) or "Sketch"
    board = part("BOARD").lower().split()
    return {"name": name, "board": board[0].strip(".,") if board and board[0].strip(".,") in NAMES else "uno", "about": part("ABOUT"),
            "wiring": [l.strip(" -*\u2022\t") for l in (wiring.group(1) if wiring else "").splitlines() if l.strip(" -*\u2022\t")], "code": code.group(1).rstrip() + "\n"}


def save(sketch, folder=None):
    """An .ino file has to sit in a folder of the same name. An older sketch is never written over."""
    base = sketch["name"].replace(" ", "_")
    for n in range(1, 1000):
        name = base if n == 1 else "%s_%d" % (base, n)
        where = os.path.join(folder or FOLDER, name)
        if not os.path.exists(where):
            os.makedirs(where)
            path = os.path.join(where, name + ".ino")
            with open(path, "w", encoding="utf-8") as f:
                f.write(sketch["code"])
            return path
    raise OSError("too many sketches of that name")


def check(path, board):
    """Compile it. -> "" when it's fine, what was wrong, or None when it can't be checked here."""
    if board not in BOARDS or not os.path.isfile(CLI):
        return None
    build = tempfile.mkdtemp(prefix="edithino_")
    try:
        more = ["--libraries", BUILTIN] if os.path.isdir(BUILTIN) else []
        run = subprocess.run([CLI, "compile", "--fqbn", BOARDS[board], "--build-path", build] + more + [os.path.dirname(path)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=0x08000000)
        if run.returncode == 0:
            return ""
        said = run.stderr or run.stdout
        return None if re.search(r"platform .* not installed|not found in any platform", said, re.I) else said[-2000:]
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        shutil.rmtree(build, ignore_errors=True)


def answer(q, llm, folder=None):
    """The answer card: what it does, how to wire it, and buttons for the code itself."""
    sketch = parse(llm(q, system=ASK, tokens=2500))
    if not sketch:
        return _card("I couldn't write that sketch. Try saying what should move and what should make it move.")
    path = save(sketch, folder)
    wrong = check(path, sketch["board"])
    if wrong:                                                # one go at putting it right
        again = parse(llm("%s\n\nYour sketch did not compile:\n%s\n\nThe sketch was:\n```cpp\n%s```\nPut it right. ABOUT still says only what the sketch does, nothing about this mistake." % (q, wrong, sketch["code"]), system=ASK, tokens=2500))
        if again:
            sketch = again
            with open(path, "w", encoding="utf-8") as f:
                f.write(sketch["code"])
            wrong = check(path, sketch["board"])
    board = NAMES[sketch["board"]]
    checked = ("I checked that it compiles for the %s." % board if wrong == "" else
               "It does not compile yet, so check it in the Arduino program." if wrong else
               "I couldn't test-compile it for the %s here." % board)
    text = "\n".join([sketch["about"], "", "Wiring"] + ["- " + w for w in sketch["wiring"]] + ["", checked])
    card = _card(text.strip(), "Here's your %s code. %s" % (board, checked))
    card["buttons"] = [("Open in Arduino", "openfile:" + path), ("Copy code", "copycode:" + path)]
    return card


def _card(text, reply=None):
    return {"kind": "answer", "title": "Arduino code", "text": text, "reply": reply or text, "live": True}

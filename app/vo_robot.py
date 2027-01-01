"""The robot calculator: how fast the drive goes, whether an arm or elevator can lift, and what to gear it. All arithmetic, on this PC.

Motor figures are WPILib's (wpimath DCMotor.java, main branch, read 30 December 2026), which follows the makers' own tests."""
import math
import re

import vo_screens

# name: (stall torque N*m, stall current A, free current A, free speed RPM), all at 12 V
MOTORS = {"x60": ("Kraken X60", 7.157, 374.4, 2.0, 6065), "x44": ("Kraken X44", 4.113, 279.1, 2.0, 7758), "vortex": ("NEO Vortex", 3.60, 211.0, 3.6, 6784),
          "neo": ("NEO", 2.6, 105.0, 1.8, 5676), "neo550": ("NEO 550", 0.97, 100.0, 1.4, 11000), "falcon": ("Falcon 500", 4.69, 257.0, 1.5, 6380),
          "cim": ("CIM", 2.42, 133.0, 2.7, 5310)}
EFFICIENCY = 0.85          # gears and belts lose a little: an estimate
GRIP = 1.1                 # tread on carpet: an estimate
LB, INCH, G = 0.45359237, 0.0254, 9.80665

# key: (label, unit, least, most, step, start)
INPUTS = {
    "drive": [("ratio", "Gear ratio", ": 1", 1, 20, 0.05, 6.75), ("wheel", "Wheel size", "in", 2, 8, 0.25, 4), ("weight", "Robot weight", "lb", 20, 160, 1, 135),
              ("count", "Drive motors", "", 1, 8, 1, 4), ("limit", "Current limit (stator)", "A each", 10, 120, 5, 60)],
    "arm": [("weight", "Weight being lifted", "lb", 1, 60, 0.5, 10), ("length", "Pivot to the middle of the weight", "in", 2, 60, 0.5, 20),
            ("ratio", "Gear ratio", ": 1", 1, 300, 1, 60), ("count", "Motors", "", 1, 4, 1, 1), ("limit", "Current limit (stator)", "A each", 10, 120, 5, 40)],
    "elevator": [("weight", "Weight being lifted", "lb", 1, 80, 0.5, 15), ("drum", "Drum or sprocket size", "in", 0.5, 5, 0.05, 1.75),
                 ("travel", "How far it goes up", "in", 5, 80, 1, 50), ("ratio", "Gear ratio", ": 1", 1, 60, 0.5, 9), ("count", "Motors", "", 1, 4, 1, 2),
                 ("limit", "Current limit (stator)", "A each", 10, 120, 5, 40)],
}
NAMES = {"drive": "Drive", "arm": "Arm", "elevator": "Elevator"}


def _motor(key, limit):
    """-> (torque per amp, most torque one motor gives with this current limit, stall torque, free rad/s, free current)"""
    _name, stall, amps, idle, rpm = MOTORS[key]
    per_amp = stall / amps
    return per_amp, min(stall, max(0, limit - idle) * per_amp), stall, rpm * math.pi / 30, idle


def _round(x):
    return "%d" % round(x) if abs(x) >= 100 else ("%.1f" % x if abs(x) >= 10 else "%.2f" % x)


def result(label, value, unit, note=""):
    return {"label": label, "value": value if isinstance(value, str) else _round(value), "unit": unit, "note": note}


def work(mode, motor, v):
    """-> (results, verdict, how good: "ok" | "tight" | "no", a sentence to say)"""
    per_amp, most, stall, free, idle = _motor(motor, v["limit"])
    n = int(v["count"])
    name = MOTORS[motor][0]
    if mode == "drive":
        top = free / v["ratio"] * v["wheel"] * INCH / 2 / (12 * INCH)                    # ft/s with nothing to push
        push = n * most * v["ratio"] * EFFICIENCY / (v["wheel"] * INCH / 2) / (LB * G)  # lb of force
        slip = GRIP * v["weight"]
        accel = min(push, slip) / v["weight"] * G / (12 * INCH)
        rows = [result("Top speed", top * 0.85, "ft/s", "about 85% of free speed, on carpet"), result("Free speed", top, "ft/s", "wheels off the ground"),
                result("Hardest push", min(push, slip), "lb", "wheels slip above %d lb" % round(slip)), result("Quickest start", accel, "ft/s\u00b2", "from standing still")]
        if push >= slip * 1.3:
            verdict, grade = "Enough power to spin the wheels. You could gear it a little faster.", "ok"
        elif push >= slip:
            verdict, grade = "Good balance: it can push as hard as the wheels grip.", "ok"
        elif push >= slip * 0.7:
            verdict, grade = "Geared fast: in a pushing match the motors give up before the wheels slip.", "tight"
        else:
            verdict, grade = "Geared too fast for this weight. It will feel slow to start and run hot.", "no"
        say = "With %s motors it tops out at about %s feet per second. %s" % (name, rows[0]["value"], verdict)
        return rows, verdict, grade, say
    if mode == "arm":
        need = v["weight"] * LB * G * v["length"] * INCH                                  # N*m, arm straight out
        have = n * most * v["ratio"] * EFFICIENCY
        each = need / (v["ratio"] * EFFICIENCY * n)
        margin = have / need
        turn = free * max(0, 1 - each / stall) / v["ratio"]
        lifts = margin > 1
        rows = [result("Strength to spare", margin, "\u00d7", "with the arm straight out"),
                result("Holding current", idle + each / per_amp, "A each", "while holding it straight out"),
                result("Swing of 90\u00b0", math.pi / 2 / turn if lifts and turn else "\u2014", "s" if lifts and turn else "", "leaving out speeding up"),
                result("Gear at least", "%d" % math.ceil(2 * need / (n * most * EFFICIENCY)), ": 1", "for twice the strength needed")]
        verdict, grade = (("Strong enough, with room to spare.", "ok") if margin >= 2 else ("It lifts, but with little to spare. Gear it higher or add a spring.", "tight")
                          if margin > 1 else ("It can't lift this. Gear it higher or add a motor.", "no"))
        say = "The arm has %s times the strength it needs. %s" % (rows[0]["value"], verdict)
        return rows, verdict, grade, say
    radius = v["drum"] * INCH / 2
    need = v["weight"] * LB * G
    each = need * radius / (v["ratio"] * EFFICIENCY * n)
    margin = most / each
    speed = free * max(0, 1 - each / stall) / v["ratio"] * radius / INCH                  # in/s
    lifts = margin > 1
    rows = [result("Time to the top", v["travel"] / speed if lifts and speed else "\u2014", "s" if lifts and speed else "", "leaving out speeding up"),
            result("Speed", speed if lifts else 0, "in/s"), result("Strength to spare", margin, "\u00d7"),
            result("Holding current", idle + each / per_amp, "A each")]
    verdict, grade = (("Strong enough, with room to spare.", "ok") if margin >= 2 else ("It lifts, but with little to spare. Gear it higher or add a spring.", "tight")
                      if margin > 1 else ("It can't lift this. Gear it higher or add a motor.", "no"))
    say = ("The elevator gets to the top in about %s seconds. %s" % (rows[0]["value"], verdict)) if lifts else verdict
    return rows, verdict, grade, say


class Robot(vo_screens.Screen):
    kind, writes = "robot", True

    def __init__(self, question, mode="drive", motor="x60", speed=None, **given):
        super().__init__(question, "Robot calculator")
        self.mode, self.motor, self.speed = mode, motor, speed
        self.values = {m: {k: start for k, _l, _u, _a, _b, _s, start in rows} for m, rows in INPUTS.items()}
        for k, val in given.items():
            self._set(k, val)
        if speed:                                             # "what ratio for 15 feet per second": solved for the top speed on carpet
            v = self.values["drive"]
            free = MOTORS[motor][4] * math.pi / 30 * v["wheel"] * INCH / 2 / (12 * INCH)
            self._set("ratio", free * 0.85 / speed)
        self._fill()

    def _set(self, key, value):
        for k, _label, _unit, least, most, step, _start in INPUTS[self.mode]:
            if k == key:
                value = min(most, max(least, float(value)))
                self.values[self.mode][k] = round(round(value / step) * step, 2)

    def _fill(self):
        v = self.values[self.mode]
        rows, verdict, grade, say = work(self.mode, self.motor, v)
        self.say = ("Gear it about %s to 1. %s" % (_round(v["ratio"]), say)) if self.speed and self.mode == "drive" else say
        if self.steps and self.state != "playing":
            self.steps[0]["say"] = self.say
        self.changed(mode=self.mode, modes=[{"key": k, "name": n} for k, n in NAMES.items()], motor=self.motor,
                     motors=[{"key": k, "name": m[0]} for k, m in MOTORS.items()],
                     inputs=[{"key": k, "label": l, "unit": u, "min": a, "max": b, "step": s, "value": v[k]} for k, l, u, a, b, s, _d in INPUTS[self.mode]],
                     results=rows, verdict=verdict, grade=grade)

    def write(self, stream=None, history=()):
        self.step(self.say)
        self.done()

    def act(self, verb, d):
        if verb == "mode" and d.get("key") in INPUTS:
            self.mode, self.speed = d["key"], None
        elif verb == "motor" and d.get("key") in MOTORS:
            self.motor = d["key"]
        elif verb == "set":
            try:
                value = float(d.get("value"))
            except (TypeError, ValueError):
                return
            if not math.isfinite(value):
                return
            self._set(str(d.get("key")), value)
        else:
            return
        self._fill()


_OPEN = re.compile(r"(?:(?:open|show|start|bring up)(?: me)?(?: up)? )?(?:the |a |my )?(?P<what>robot|gear(?: ratio)?|gearing|drive(?:train| base)?|swerve|arm|elevator|motor|torque) calculator"
                   r"|calculate (?:the |my |a )?(?P<calc>gear ratio|drive(?:train)? speed|arm torque|elevator)", re.I)
_SPEED = re.compile(r"(\d+(?:\.\d+)?)\s*(?:ft\s*/\s*s|fps|feet (?:per|a) second|ft per second)", re.I)
_WHEEL = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-\s*)?(?:inch(?:es)?|in\b|\")(?:\s*(?:diameter )?wheels?)?", re.I)
_MOTOR = [("neo550", r"neo ?550"), ("vortex", r"vortex"), ("x44", r"x ?44"), ("x60", r"kraken|x ?60"), ("falcon", r"falcon"), ("cim", r"\bcims?\b"), ("neo", r"\bneos?\b")]


def ask(t):
    """The calculator this sentence asks for, or None."""
    motor = next((k for k, rx in _MOTOR if re.search(rx, t, re.I)), "x60")
    m = _OPEN.fullmatch(t)
    if m:
        what = (m["what"] or m["calc"] or "").lower()
        return Robot(t, "arm" if "arm" in what or "torque" in what else "elevator" if "elevator" in what else "drive", motor)
    speed = _SPEED.search(t)
    if speed and re.search(r"\bgear(?:ing| ratio)?\b|\bratio\b", t, re.I) and float(speed[1]) > 0:
        wheel = _WHEEL.search(t)
        return Robot(t, "drive", motor, float(speed[1]), **({"wheel": wheel[1]} if wheel else {}))
    return None

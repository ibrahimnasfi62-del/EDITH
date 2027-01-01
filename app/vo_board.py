"""The whiteboard: EDITH explains how something works by drawing it, step by step, while saying it.

The AI writes the explanation as small steps, each one a sentence or two to say plus what to draw meanwhile. A step can start as soon
as it has arrived. This file asks for them, checks them, and keeps the drawing in step with the voice; viewer/board.js draws them."""
import json
import re
import threading
import time

import vo_lang
import vo_sketch

_LEAD = r"^\W*(?:(?:hey|ok|okay|so|and|edith)[,\s]+)*(?:(?:can|could|would|will) you\s+|please\s+|i want you to\s+|help me understand\s+)?(?:please\s+)?"
_ASK = re.compile(_LEAD + r"(?:"
                  r"explain\s+(?:to me\s+|me\s+)?(?P<a>.+)|teach me\s+(?:about\s+)?(?P<b>.+)|(?:show|tell) me\s+(?P<c>how\s+.+?\s+(?:works?|is made|are made))"
                  r"|(?P<d>how\s+(?:do|does|did)\s+(?!i\b|you\b|we\b).+?\s+(?:works?|fly|flies|move|spin|turn|float|cool|heat|generate.*|make.*|produce.*|store.*|charge.*))"
                  r"|(?P<e>how\s+(?:is|are)\s+.+?\s+made)|(?P<h>how\s+.+?\s+works?)|(?:draw|sketch)\s+(?:me\s+|for me\s+)?(?P<f>.+))\W*$", re.I)
_BOARD = re.compile(r"\b(?:on|use|with|open)\s+(?:the|a|your)\s+(?:white\s?board|board)\b", re.I)
_POINTING = re.compile(r"^(?:to me\s+)?(?:this|that|it|these|those|them|yourself|what (?:this|that|it|these|those)\b.*|why\s*$|more|again|(?:the|my)\s+(?:text|file|email|e-mail|message|"
                       r"document|pdf|page|screen|code|error|selection|clipboard)\b.*)", re.I)
_OTHER = re.compile(r"\b(?:weather|forecast|timer|alarm|remind|calendar|e-?mails?|inbox|stock|price|cost|news|open|play|search|what time|what day|discord|slack|note|file|folder)\b", re.I)
_MORE = re.compile(r"^\W*(?:wait[,\s]+)?(?:why|what|how|where|when|which|and|but|so|then|is|are|does|do|can|could|would|explain|draw|show|again|go|more|i don'?t (?:get|understand))\b", re.I)

COLORS = ("white", "blue", "green", "yellow", "pink", "orange", "grey")
WIDE, HIGH = vo_sketch.WIDE, vo_sketch.HIGH
ROOM = (440, 320)                                            # the least free space worth drawing an answer in
MOST = (720, 440)                                            # and the most one answer gets, so that there is room for the next
CURRENT = [None]                                             # the board on show

SYSTEM = """You are EDITH, a great teacher explaining something to one person at a whiteboard: you talk and draw at the same time. The picture grows, step by step, into one clear drawing.

Write one JSON object per line and nothing else: no markdown, no other text, each object complete on its own line.
First line: {"title": "2 to 5 words"}
Then the steps: {"say": "...", "draw": [...], "focus": ["id", "id"]}

HOW TO EXPLAIN (6 to 9 steps, one idea in each)
1. Start with what it is for, in one sentence, with something they know from daily life, and draw the big outline.
2. Then the main parts, one or two in a step: say its name and what it does, never a name alone.
3. Then what happens, in the real order, each step causing the next: "the gas pushes the piston down, so the crank turns". This is the heart of it: set the parts moving here.
4. Then the one thing people find surprising or get wrong, or an everyday comparison that makes it click.
5. End with the whole idea in one short sentence.
"say" is one or two short spoken sentences, 12 to 32 words, in plain words. Say "this" and "here" about what you are drawing. Explain a technical word the moment you use it. No filler, no lists, nothing about the drawing itself such as "I will draw".
"focus" is the ids being talked about in this step; everything else fades back a little. Leave it out when the whole picture matters, as in the last step.

THE BOARD is 1600 wide and 800 high, x to the right, y down, (0,0) top left. Your drawing goes in x 60 to 1060, y 60 to 740, filling it: the main thing 450 to 600 high. The right side stays empty, for questions later.
Things you can draw ("c" is the colour: white, blue, green, yellow, pink, orange or grey; "fill": true makes it a solid tinted part that hides what is behind it; "thin": true for small details and hidden lines):
{"t":"line","p":[x1,y1,x2,y2],"c":"white"}   more points make it bend: [x1,y1,x2,y2,x3,y3]
{"t":"arrow","p":[x1,y1,x2,y2],"c":"yellow"}   for a force or a direction, never for a label
{"t":"rect","x":0,"y":0,"w":0,"h":0,"c":"blue","fill":true}   x,y is the top left corner
{"t":"circle","x":0,"y":0,"r":0,"c":"white"}   x,y is the centre
{"t":"oval","x":0,"y":0,"rx":0,"ry":0}
{"t":"curve","d":"M 100 200 C 150 100 250 100 300 200","arrow":true}   an SVG path with absolute commands, for any other outline; end it with Z to close it
{"t":"gear","x":0,"y":0,"r":0,"teeth":12}
{"t":"coil","p":[x1,y1,x2,y2],"turns":6,"w":40}   a wire coil or a spring from one point to the other
{"t":"wave","p":[x1,y1,x2,y2],"turns":4,"w":30}
{"t":"rod","p":[x1,y1,x2,y2],"ids":["wheel","piston"]}   a straight rod pinned to two moving things: its first end follows the first id, its second end the second. For joining a crank pin to a piston, or any link
{"t":"label","of":"piston","s":"Piston","c":"blue"}   the name of a part, 1 to 3 words. It finds a free place beside the part by itself, so give no position
{"t":"text","x":0,"y":0,"s":"Low pressure","size":34,"c":"white"}   other writing, only when it isn't the name of a part; x,y is its middle
Give every part an "id" when you draw it. Several shapes that make one part share an id and act as one.
Making things move (put it in "draw" too, in the step where you say it):
{"t":"spin","id":"rotor","x":0,"y":0,"speed":60}   turns round x,y; speed is degrees a second, minus is the other way
{"t":"orbit","id":"planet1","x":0,"y":0,"speed":30}   goes round the point x,y like a planet; the same thing can also spin round its own middle
{"t":"slide","id":"piston","dx":0,"dy":80,"secs":2}   moves there and back, over and over
{"t":"flow","id":"wire"}   dashes run along its lines, for current, air, water or heat
{"t":"pulse","id":"magnet"}   glows on and off
{"t":"stop","id":"rotor"}   ends its movement
{"t":"remove","id":"sketch"}

A GOOD DRAWING
- Before each shape, know where it sits against the ones already there: the same centre line, edges that touch where they touch in real life, a piston exactly as wide as the inside of its cylinder, a shaft that ends in the middle of its wheel. Use round numbers and reuse the same ones.
- Draw what the thing really looks like, cut open if the inside matters. Give each important part 2 to 4 shapes so it can be recognised, instead of a plain box with a name.
- Draw from back to front: housings and big outlines first and without fill, then the parts inside them with fill.
- One colour for each kind of thing, all the way through: housing grey, moving parts blue, what flows yellow or orange, forces pink. A label has the colour of its part.
- Label each main part once, in the step that names it, at most 8 labels in all. Nothing else needs writing.
- Movement explains more than words. Whatever turns, slides, flows or vibrates in real life must do so on the board, and keep moving. Do not draw arrows for movement that is shown.
- Parts that move together must stay joined. Gears that mesh turn opposite ways, have about r/6 teeth, and sit with their middles r1 + r2 - 14 apart. Gears drawn with a gap between them are wrong. In a planetary gearbox the planets touch the sun on one side and the ring on the other: with a sun of r 110 and planets of r 90, the planets' middles are 186 from the sun's middle, and the ring is a circle of r 276 with another of r 310 around it. Each planet gets its own id, a "spin" round its own middle and an "orbit" round the sun's middle; the carrier's arms end exactly on the planets' middles and "orbit" at the same speed as the planets.
- "spin" is for what is seen face-on, as a circle. A wheel, shaft or roller seen from its side, as a rectangle, must not spin: it would tumble. Put "flow" on it instead.
- A plain circle shows no turning, so give wheels and shafts a spoke, a mark or an off-centre pin with the same id. When something that turns drives something that slides, "secs" is 360 divided by "speed"; start the crank pin on the side the slide moves away from, and join the two with a "rod".

EXAMPLE of the style, for a bicycle pump (yours has more steps):
{"title":"How a Pump Works"}
{"say":"A bicycle pump squeezes air into a small space, so it rushes into your tyre. Here is one cut open: just a tube, open at the top.","draw":[{"t":"line","p":[460,160,460,680,700,680,700,160],"c":"grey","id":"tube"},{"t":"label","of":"tube","s":"Tube","c":"grey"}],"focus":["tube"]}
{"say":"Inside slides the piston, a disc that fits so tightly that no air gets past it. This handle pushes it.","draw":[{"t":"rect","x":463,"y":260,"w":234,"h":50,"c":"blue","fill":true,"id":"piston"},{"t":"rect","x":570,"y":100,"w":20,"h":160,"c":"blue","fill":true,"id":"piston"},{"t":"rect","x":500,"y":70,"w":160,"h":30,"c":"blue","fill":true,"id":"piston"},{"t":"label","of":"piston","s":"Piston","c":"blue"}],"focus":["piston"]}
{"say":"Push down, and the air below has nowhere to go, so it is pressed out through this hose into the tyre.","draw":[{"t":"line","p":[700,650,860,650,860,560],"c":"yellow","id":"air"},{"t":"slide","id":"piston","dx":0,"dy":230,"secs":3},{"t":"flow","id":"air"},{"t":"label","of":"air","s":"Air out","c":"yellow"}],"focus":["piston","air"]}

The person is waiting in silence. Begin writing the first line immediately, without any thinking or planning beforehand, however hard the subject is: work out each step as you write it.
"""

ANSWER = """You are in the middle of explaining "%(title)s" on the whiteboard. The person has just interrupted with a question.

What has been said and drawn so far:
%(told)s
%(coming)s
Their question: "%(question)s"

Answer it on this same board, in 1 to 4 steps, in the same one-object-per-line form but without the title line. Answer the question itself in the very first sentence.
- Use what is already drawn whenever it can show the answer: point at it with "focus" and its ids, set it moving, or add a label or an arrow to it.
- If you need a new picture, such as a close-up or a side view, draw it only inside the empty part of the board: x %(x0)d to %(x1)d, y %(y0)d to %(y1)d. Make it fill that part, and give its parts new ids. This replaces the x and y limits given before.
- Never draw over what is there, never remove it, and don't repeat what they know already.
%(back)s"""


def topic(question):
    """What to explain on the board, or None when a normal answer is better."""
    q = " ".join((question or "").split())
    if not q or len(q) > 300 or re.search(r"\bdraw\s+(?:a\s+|any\s+)?(?:conclusions?|blank)\b", q, re.I):
        return None
    asked_board = bool(_BOARD.search(q))
    m = _ASK.match(_BOARD.sub(" ", q).strip(" ,.?!")) if asked_board else _ASK.match(q)
    if not m:
        return _BOARD.sub(" ", q).strip(" ,.?!") or None if asked_board and len(q.split()) > 5 else None
    what = next(g for g in m.groupdict().values() if g).strip(" .?!")
    if _POINTING.match(what) or (not asked_board and _OTHER.search(what)):
        return None
    return what


_SMALL = set("the a an this that these those what why how where when which who does do did is are was were can could would will should it its they them there here then than and or but so for from with "
             "into onto of to in on at by work works working explain show tell draw me you i about happen happens happening if not no yes one two more most very make makes made use used please edith".split())


def _words(text):
    return {re.sub(r"(?:ing|ies|es|ed|s|y)$", "", t) for t in re.findall(r"[^\W\d_]{3,}", (text or "").lower()) if t not in _SMALL}


def follows(question, board=None):
    """With a board open, is this about what is on it? Things like the weather or a timer still go the normal way, and a new subject gets its own board."""
    q = (question or "").strip()
    if not q or len(q) > 300 or _OTHER.search(q):
        return False
    new, on = _words(q), _words(board.words()) if board else set()
    if topic(q) and board:
        return bool(new & on)
    return bool(_MORE.match(q)) or bool(new & on)


# -- checking what the AI wrote -------------------------------------------------------
def _num(v, low, high, default=None):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return round(max(low, min(high, v)), 1) if v == v else default


def _spot(d, *names):
    out = {n: _num(d.get(n), -200, WIDE + 200) for n in names}
    return None if None in out.values() else out


def clean(d):
    """One thing to draw or do, with only what the page knows how to handle; None if it makes no sense."""
    if not isinstance(d, dict):
        return None
    t, out = d.get("t"), None
    if t == "label":
        s, of = " ".join(str(d.get("s") or "").split())[:40], re.sub(r"[^\w-]", "", str(d.get("of") or ""))[:30]
        out = {"s": s, "of": of, "size": 34} if s and of else None
        t = "text"
    elif t in ("line", "arrow", "coil", "wave"):
        p = d.get("p")
        most = 40 if t in ("line", "arrow") else 4
        p = [_num(v, -200, WIDE + 200) for v in p] if isinstance(p, list) and 4 <= len(p) <= most and len(p) % 2 == 0 else [None]
        if None not in p and p[:2] != p[2:]:
            out = {"p": p}
            if t in ("coil", "wave"):
                out.update(turns=int(_num(d.get("turns"), 1, 30, 5)), w=_num(d.get("w"), 6, 300, 36))
    elif t == "rod":
        p, ids = d.get("p"), d.get("ids")
        p = [_num(v, -200, WIDE + 200) for v in p] if isinstance(p, list) and len(p) == 4 else [None]
        if None not in p and p[:2] != p[2:] and isinstance(ids, list) and len(ids) == 2:
            out = {"p": p, "ids": [re.sub(r"[^\w-]", "", str(i or ""))[:30] for i in ids]}
    elif t == "rect":
        out = _spot(d, "x", "y", "w", "h")
        out = out if out and out["w"] > 0 and out["h"] > 0 else None
    elif t in ("circle", "gear"):
        out = _spot(d, "x", "y", "r")
        out = out if out and out["r"] > 0 else None
        if out and t == "gear":
            out["teeth"] = int(_num(d.get("teeth"), 6, 60, 12))
    elif t == "oval":
        out = _spot(d, "x", "y", "rx", "ry")
        out = out if out and out["rx"] > 0 and out["ry"] > 0 else None
    elif t == "curve":
        path = str(d.get("d") or "").strip()
        if len(path) < 4000 and re.fullmatch(r"M[\sMLHVCSQTAZmlhvcsqtaz0-9.,+\-eE]+", path):
            out = {"d": path}
            if d.get("arrow"):
                out["arrow"] = True
    elif t == "text":
        s = " ".join(str(d.get("s") or "").split())[:60]
        out = _spot(d, "x", "y")
        out = dict(out, s=s, size=_num(d.get("size"), 24, 60, 34)) if out and s else None
    elif t in ("spin", "orbit"):
        out = _spot(d, "x", "y")
        out = dict(out, speed=_num(d.get("speed"), -720, 720, 60)) if out else None
    elif t == "slide":
        out = {"dx": _num(d.get("dx"), -WIDE, WIDE, 0), "dy": _num(d.get("dy"), -WIDE, WIDE, 0), "secs": _num(d.get("secs"), 0.3, 20, 2)}
    elif t in ("flow", "pulse", "stop", "remove"):
        out = {}
    if out is None:
        return None
    ident = re.sub(r"[^\w-]", "", str(d.get("id") or ""))[:30]
    if t in ("spin", "orbit", "slide", "flow", "pulse", "stop", "remove") and not ident:
        return None
    out["t"] = t
    if ident:
        out["id"] = ident
    if d.get("c") in COLORS:
        out["c"] = d["c"]
    if d.get("fill") is True and t in ("rect", "circle", "oval", "curve", "gear"):
        out["fill"] = True
    if d.get("thin") is True:
        out["thin"] = True
    return out


class Reader:
    """Takes the AI's text as it arrives and hands over each object once it is complete."""

    def __init__(self, got):
        self.buf, self.got = "", got

    def feed(self, piece):
        self.buf += piece
        if "}" not in piece:
            return
        while True:
            at = self.buf.find("{")
            if at < 0:
                self.buf = ""
                return
            try:
                obj, end = json.JSONDecoder().raw_decode(self.buf, at)
            except ValueError:
                skip = re.search(r"\n\s*\{\s*\"say\"", self.buf[at + 1:])      # a broken line mustn't hold up the good ones after it
                if not skip:
                    return
                self.buf = self.buf[at + 1 + skip.start():]
                continue
            self.buf = self.buf[end:]
            if isinstance(obj, dict):
                self.got(obj)


class Board:
    """One explanation: its steps, and which of them is being said and drawn. Questions about it are answered with more steps in between."""
    _ids = [int(time.time()) % 10 ** 8]
    gap, pace = 0.6, 15.0                                    # without a voice: seconds between two steps, and letters a second

    def __init__(self, question, what, tell, before=None):
        Board._ids[0] += 1
        self.id, self.question, self.what, self.tell, self.before = Board._ids[0], question, what, tell, before
        self.title = before.title if before else what[:1].upper() + what[1:60]          # until the AI has written a better one
        self.steps, self.error, self.asking = [], None, ""
        self.now, self.secs, self.state = -1, 0.0, "thinking"           # thinking, playing, paused, ended
        self._writing, self._main = 1, True                  # how many answers are still being written; whether the explanation itself is
        self._tail = None                                    # the newest step of an answer that isn't finished: nothing after it is said yet
        self._orders, self._lock = [], threading.Lock()
        self.mark = None                                     # where the voice is: (letters of this step before the piece being said, letters in it, seconds it takes, when it began)
        self.saved, self.still, self.snap = "", False, 0        # its name once kept (vo_screens.py); shown finished and silent; how often a picture was asked for

    @property
    def written(self):
        return self._writing == 0

    @written.setter
    def written(self, yes):
        self._writing = 0 if yes else 1

    def words(self):
        return " ".join([self.title, self.what] + [s["say"] for s in self.steps] + [d["s"] for s in self.steps for d in s["draw"] if d.get("s")])

    # -- writing it
    def write(self, stream, history=()):
        """Ask the AI. Blocking; the steps are there one by one while it writes."""
        ask = "Explain this on the whiteboard: %s\n(They said: \"%s\")" % (self.what, self.question)
        if self.before:
            ask = ("On the whiteboard you just explained \"%s\" like this:\n%s\n\nThat board is full. Now they ask: \"%s\"\nAnswer that on a fresh board, in 2 to 8 steps, beginning with the "
                   "answer itself. Don't repeat what they already know." % (self.before.title, "\n".join("- " + s["say"] for s in self.before.steps), self.question))
        try:
            stream(SYSTEM + vo_lang.reply_rule(), list(history) + [{"role": "user", "content": ask}], Reader(self._got).feed)
            if not self.steps:
                self.error = "nothing to draw came back"
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        self._main = False
        self._writing -= 1
        self.tell()

    def _step(self, obj):
        draw = [c for c in map(clean, obj.get("draw") if isinstance(obj.get("draw"), list) else []) if c][:24]
        say = re.sub(r"[*#`_]+", "", " ".join(str(obj["say"]).split()))[:600]
        focus = obj.get("focus") if isinstance(obj.get("focus"), list) else []
        return {"say": say, "draw": draw, "focus": [re.sub(r"[^\w-]", "", str(i))[:30] for i in focus][:12]}

    def _sound(self, step):
        """A box can't turn like a wheel: seen from the side, turning shows as dashes running along it."""
        for d in step["draw"]:
            if d["t"] == "spin":
                same = [q for s in self.steps + [step] for q in s["draw"] if q.get("id") == d["id"] and q["t"] not in ("text", "spin", "orbit", "slide", "flow", "pulse", "stop")]
                if same and all(q["t"] == "rect" and max(q["w"], q["h"]) < 4 * min(q["w"], q["h"]) for q in same):
                    d["t"] = "flow"
                    del d["x"], d["y"], d["speed"]
        return step

    def _got(self, obj):
        if obj.get("title") and not self.steps and not obj.get("say"):
            self.title = " ".join(str(obj["title"]).split())[:60]
        elif obj.get("say") and len(self.steps) < 40:
            self.steps.append(self._sound(self._step(obj)))
            vo_sketch.place(self.steps, self.now + 1)        # labels not on the board yet move aside for what has just come
        else:
            return
        self.tell()

    def room(self):
        """The biggest empty part of the board, or None when it is too small to draw in."""
        x, y, wide, high = vo_sketch.free(self.steps, vo_sketch.MAIN[0] if self._main else 0)
        return (x + 20, y + 20, min(wide - 40, MOST[0]), min(high - 40, MOST[1])) if wide >= ROOM[0] and high >= ROOM[1] else None

    def answer(self, question, stream, wanted, history=()):
        """A question about this board, answered on it. Blocking. The answer goes in right after the step being told, and then the explanation carries on.
        wanted() is false once they have asked something else. Returns what was said; raises when nothing came."""
        after, room = self.steps[max(0, self.now)], self.room()
        at = self.steps.index(after)
        told = "\n".join("- %s   %s" % (s["say"], json.dumps(s["draw"], separators=(",", ":"))) for s in self.steps[:at + 1])
        later = [s["say"] for s in self.steps[at + 1:]]
        ask = ANSWER % {
            "title": self.title, "told": told, "question": question, "x0": room[0], "x1": room[0] + room[2], "y0": room[1], "y1": room[1] + room[3],
            "coming": "\nStill to come after your answer, so don't tell it now:\n%s\n" % "\n".join("- " + t for t in later) if later else "",
            "back": "- End the last step with a few words that lead back to the explanation." if later or self._main else ""}
        return self._reply(SYSTEM, ask, question, stream, wanted, history)

    def _added(self, new):
        """An answer's step has just gone in between the others."""
        self._sound(new)
        for d in new["draw"]:                                # the view backs off to show both pictures, so write a little bigger
            if d["t"] == "text":
                d["size"] = max(d["size"], 40)
        vo_sketch.place(self.steps, self.steps.index(new))

    def _reply(self, system, ask, question, stream, wanted, history):
        """Have the AI answer, and put its steps in after the one being told, as they come."""
        after, said = self.steps[max(0, self.now)], []

        def got(obj):
            nonlocal after
            if not obj.get("say") or len(said) >= 6:
                return
            new = self._step(obj)
            self.steps.insert(self.steps.index(after) + 1, new)
            self._added(new)
            self._tail = after = new
            said.append(new["say"])
            if len(said) == 1:
                self.asking = ""
                if wanted():
                    self.order("go", new)
            self.tell()
        self._writing += 1
        self.asking = question
        self.tell()
        try:
            stream(system + vo_lang.reply_rule(), list(history) + [{"role": "user", "content": ask}], Reader(got).feed)
        finally:
            self.asking, self._tail = "", None
            self._writing -= 1
            self.tell()
        if not said:
            raise RuntimeError("no answer came back")
        return " ".join(said)

    def info(self):
        return {"id": self.id, "title": self.title, "steps": list(self.steps), "written": self.written}

    def brief(self):
        return {"id": self.id, "count": len(self.steps), "now": self.now, "secs": round(self.secs, 2), "state": self.state, "written": self.written, "title": self.title, "asking": self.asking,
                "mark": self.mark and [self.mark[0], self.mark[1], round(self.mark[2], 3), round(time.monotonic() - self.mark[3], 3)],
                "saved": bool(self.saved), "snap": self.snap}

    # -- telling it
    def order(self, what, step=None):
        """From the buttons on the board: pause, play, or go to a step."""
        with self._lock:
            self._orders.append((what, step))

    def play(self, speaker, voiced, here, mine):
        """Say and draw the steps until here() is false (the board was closed or replaced). mine() is false once the voice is needed for something else."""
        base = cum = queued = heard = 0
        starts, moved = {}, time.monotonic()

        def begin(n):
            nonlocal base, cum, queued, starts, moved, heard
            self.mark = None
            speaker.stop()
            time.sleep(0.06)                                 # what the old sentence still had to report
            base, cum, queued, starts, moved = speaker.char_total, 0, n, {}, time.monotonic()
            self.now, self.state, heard = n - 1, "playing", speaker.plays
            if not voiced:
                self.secs = 0.0                              # nothing to wait for

        def reach(n):
            nonlocal moved
            self.now, moved = n, time.monotonic()
            letters, entry = len(self.steps[n]["say"]), speaker.play_log.get(speaker.plays) if voiced else None
            self.secs = entry[1] * letters / entry[3] if entry and entry[3] else self.gap + letters / self.pace
            self.mark = (0, letters, self.secs, moved)
            follow()
            self.tell()

        def follow():                                        # every piece of the sentence sets the clock right again, so the text never drifts from the voice
            nonlocal heard
            entry = speaker.play_log.get(speaker.plays) if voiced else None
            if entry and entry[3] and self.now in starts and entry[2] - base >= starts[self.now]:
                self.mark, heard = (entry[2] - base - starts[self.now], entry[3], entry[1], entry[0]), speaker.plays
        if self.still:                                       # a saved one: all there, and quiet until you press play
            self.now, self.state = len(self.steps) - 1, "ended"
            self.tell()
        else:
            begin(0)
        while here():
            with self._lock:
                orders, self._orders = self._orders, []
            for what, step in orders:
                if what == "pause" and self.state == "playing":
                    speaker.stop()
                    self.state = "paused"
                elif what == "play" and self.state in ("paused", "ended"):
                    begin(0 if self.state == "ended" else max(0, self.now))
                    mine(True)
                elif what == "go" and self.steps:
                    if isinstance(step, dict):
                        step = self.steps.index(step)
                    begin(max(0, min(len(self.steps) - 1, step)))
                    mine(True)
                elif what == "all" and self.steps:           # you'd rather read it yourself: all of it at once, and quiet
                    speaker.stop()
                    self.now, self.state, self.mark = len(self.steps) - 1, "ended", None
                self.tell()
            if self.state == "playing" and not mine():
                self.state = "paused"                        # you are asking something: it has already stopped talking
                self.tell()
            if self.state == "playing":
                now = time.monotonic()
                while queued < len(self.steps) and queued <= self.now + 2 and not (queued and self.steps[queued - 1] is self._tail):       # the next one is made while this one plays, so there is no gap
                    say = self.steps[queued]["say"]
                    if voiced:
                        speaker.queue(say)
                    starts[queued] = cum
                    cum += len(say) + 1
                    queued += 1
                said = speaker.char_total - base
                if voiced:
                    for n in range(self.now + 1, queued):
                        if said > starts[n]:
                            reach(n)
                    if speaker.plays != heard and self.now >= 0:
                        follow()
                        self.tell()
                    entry = speaker.play_log.get(speaker.plays)
                    over = said >= cum - 2 and entry and now > entry[0] + entry[1] + 0.25
                    if queued > self.now + 1 and not said and now - moved > 14:
                        voiced = False                       # the voice isn't coming: go on without it
                    elif said and not over and now - moved > self.secs + 10:
                        self.state = "paused"                # it was needed for something else, such as a timer
                        self.tell()
                else:
                    if self.now < 0 and queued or self.now >= 0 and self.now + 1 < queued and now - moved > self.secs:
                        reach(self.now + 1)
                    over = self.now == queued - 1 and now - moved > self.secs
                if self.written and not self.steps:          # nothing came: whoever opened the board says so
                    return
                if over and self.written and self.now == len(self.steps) - 1 == queued - 1:
                    self.state = "ended"
                    self.tell()
            time.sleep(0.03)
        if self.state == "playing" and mine():
            speaker.stop()
        self.state = "ended"

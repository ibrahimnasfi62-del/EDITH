"""The "what can you do?" screen: everything EDITH does, with words to say for each, and a Try button where trying changes nothing."""
import re

import vo_screens

_ASK = re.compile(r"(?:what (?:can|do) you do(?: for me)?|what (?:can|should) i (?:say|ask)(?: you)?|(?:show|open|list)(?: me)? (?:all )?(?:your |the |edith'?s? )?"
                  r"(?:features|commands|tools|abilities)|(?:your |the )?(?:features|commands|help) (?:screen|page|list)|help me out|help)", re.I)

# (what to say, what it does, "screen" or "card" when the button may run it for you)
GROUPS = [
    ("Every day", [("good morning", "Your day: weather, calendar, email and to-dos", "screen"),
                   ("show my to-do list", "What you still have to do", "card"),
                   ("set a timer for 10 minutes", "A countdown on the bar", None),
                   ("remind me to charge the batteries at 5 pm", "A reminder", None)]),
    ("Robot and making", [("open the robot calculator", "Drive speed, arm torque and elevator lift", "screen"),
                          ("design a PCB with an LED and a button", "A circuit board", None),
                          ("what is this component?", "In EasyEDA: what the selected part is, and its JLCPCB number", None),
                          ("write Arduino code to blink an LED", "Code for a board", None),
                          ("show my bracket in 3D", "Turn a CAD file around, take it apart, test it", None),
                          ("print the bracket in PLA", "Gets a model ready for your printer", None)]),
    ("School and learning", [("explain how a planetary gearbox works", "Drawn and told on a whiteboard", "screen"),
                             ("quiz me on gear ratios", "Questions on a topic, a file or your last recording", "screen"),
                             ("start recording", "Listens to a class or meeting and writes the notes", None),
                             ("summarize this file", "Drop a file on the bar first", None),
                             ("search my old chats for the servo motor", "Something you asked before, even months ago", "card")]),
    ("Choosing and keeping", [("compare PLA and PETG", "Two things side by side", "screen"),
                              ("show my projects", "Notes, next steps and files for each project", "screen"),
                              ("organize this: the robot arm is due Friday, I need to order bolts and print the grip", "Sorts what you say into projects with dates", "screen"),
                              ("am I on track?", "What is late, due today and coming up", "screen"),
                              ("look at my classroom", "Reads what's due off the Classroom page you have open", None),
                              ("show my boards", "Whiteboards you saved", "screen"),
                              ("find my file about motor torque", "When you can't remember its name", None)]),
    ("Your laptop", [("open Spotify", "Apps, websites and files", None),
                     ("play Believer by Imagine Dragons", "Music, free from YouTube", None),
                     ("play my songs", "Your own list, with suggestions under the record", None),
                     ("volume down", "Also pause, next song, mute", None),
                     ("computer: show my free disk space", "Other jobs, asked before they run", None)]),
]


class Help(vo_screens.Screen):
    kind, writes = "help", True

    def __init__(self, question):
        super().__init__(question, "What I can do")
        self.data = {"groups": [{"title": t, "items": [{"say": s, "what": w, "run": bool(r)} for s, w, r in items]} for t, items in GROUPS]}

    def write(self, stream=None, history=()):
        self.step("Here's what I can do. Say any of these, or press Try.")
        self.done()

    def act(self, verb, d):
        if verb != "try":
            return
        for _title, items in GROUPS:
            for say, _what, run in items:
                if say == d.get("say") and run:                 # only the harmless ones, and only word for word
                    vo_screens.APP["ask"](say, run)


def ask(t):
    return Help(t) if _ASK.fullmatch(t) else None

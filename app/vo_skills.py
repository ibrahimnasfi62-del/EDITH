"""EDITH's own features, told to Claude, so that a request in any wording reaches the right one.

The quick word matching stays first. Only when nothing matches does Claude see the request; it can then answer it, use one of its
data tools, or hand back one of the commands below, which the bar runs as if you had said it. So every feature keeps its own
safety step: Run, Send, Move it, Print plate."""

# (the form Claude must use, when to use it, an example that test_skills.py proves reaches the feature)
SKILLS = [
    ("set a timer for <time>", "a countdown", "set a timer for 10 minutes"),
    ("remind me to <thing> at <time>", "also 'in <n> minutes'", "remind me to call Sam at 5 pm"),
    ("add <thing> to my to-do list", "something to do later with no time", "add order servos to my to-do list"),
    ("show my to-do list", "what they still have to do", "show my to-do list"),
    ("take a note: <text>", "something to write down", "take a note: print the bracket"),
    ("open <app, website or file name>", "launch or show one thing on the laptop", "open Spotify"),
    ("find my file about <topic>", "they can't remember a file's name or where it is", "find my file about motor torque"),
    ("computer: <task>", "anything else to do or check on the laptop itself: folders, settings, disk space, running apps", "computer: show my free disk space"),
    ("summarize this file", "a file or text they copied or dropped", "summarize this file"),
    ("organise this file", "put a copied file where it belongs", "organise this file"),
    ("search my drive for <topic>", "Google Drive", "search my drive for invoices"),
    ("good morning", "their morning screen: day, to-dos, email", "good morning"),
    ("compare <a> and <b>", "choosing between things, on the big screen", "compare PLA and PETG"),
    ("show my projects", "their projects screen", "show my projects"),
    ("show my boards", "saved whiteboards", "show my boards"),
    ("quiz me on <topic, 'this file' or 'my last recording'>", "they want to be tested or to study with questions", "quiz me on gear ratios"),
    ("open the robot calculator", "robot drive speed, arm torque or elevator lift, with sliders", "open the robot calculator"),
    ("what gear ratio for <number> feet per second with <number> inch wheels and a <motor>", "gearing a robot drive for a speed",
     "what gear ratio for 14 feet per second with 4 inch wheels and a kraken"),
    ("what can you do", "a list of EDITH's features", "what can you do"),
    ("explain how <thing> works", "they want to understand how something works: drawn on the whiteboard", "explain how a planetary gearbox works"),
    ("start recording", "take meeting notes", "start recording"),
    ("search my old chats for <thing> <when, if they said>", "something they asked or you told them on an earlier day, even months ago, that isn't in this chat",
     "search my old chats for the servo motor from 3 months ago"),
    ("design a PCB with <parts>", "a circuit board", "design a PCB with an LED and a button"),
    ("write Arduino code to <task>", "Arduino or ESP32 sketches", "write Arduino code to blink an LED"),
    ("play <song, artist or kind of music>", "free music from YouTube on the bar's record player; also 'pause', 'next song', 'wrong song', 'stop the music', 'show the music player'", "play Believer by Imagine Dragons"),
    ("connect my <app>", "open the box to link Gmail, calendar, Drive, Slack, Discord, Jira, GitHub or other email", "connect my Gmail"),
    ("play my songs", "their own list of songs; also 'shuffle my songs', 'show my songs'", "play my songs"),
    ("add to my songs: <song>, <song>", "put songs on their list", "add to my songs: Believer, Yellow by Coldplay"),
    ("like this song", "the song that is playing goes on their list", "like this song"),
    ("repeat this song", "the same song again and again; also 'stop repeating'", "repeat this song"),
    ("pause the music", "music and video: also 'next song', 'previous song'", "pause the music"),
    ("volume up", "also 'volume down' or 'mute'", "volume up"),
    ("lock my computer", "lock the screen", "lock my computer"),
    ("show <file name> in 3D", "look at a 3D or CAD file", "show my bracket in 3D"),
    ("print <the model's name, or 'this'> in <material>", "3D print a model; add ', strong' if they want it strong", "print the bracket in PLA, strong"),
    ("post <message> on discord", "a Discord message", "post build night is moved on discord"),
]

TOOL = {"name": "edith",
        "description": ("Use one of EDITH's own features when the user wants something DONE or SHOWN that one of these covers, however they worded it. "
                        "'command' is their request rewritten in exactly one of these forms, keeping their details and filling <...> from what they said "
                        "or from earlier in the chat: " + "; ".join("\"%s\" (%s)" % (form, when) for form, when, _ in SKILLS)
                        + ". For a plain question, just answer it."),
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}

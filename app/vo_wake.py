"""\"Hey Edith\": what counts as calling her, and where one thing said ends and the next begins.
The listening itself is in whisper_helper.py. All of it happens on this computer; what isn't addressed to EDITH is thrown away."""
import collections
import re

_NAME = r"(?:edith|edit|edeth|edyth|edif|eadith|idith|eddith|e dith)"       # how Whisper tends to write it
_CALL = re.compile(r"^\W*(?:(?:hey|hay|hi|hello|ok|okay|yo)\W+" + _NAME + r"|edith|edyth)\b(?:'s)?[\s,.!?:;\-]*(.*)$", re.I | re.S)
_STOP = re.compile(r"^\W*(?:(?:turn|switch) ?(?:off (?:the )?(?:hey edith|wake word)|(?:the )?(?:hey edith|wake word) off)|stop listening(?: (?:for|to) me)?)\W*$", re.I)
_START = re.compile(r"^\W*(?:turn|switch) ?(?:on (?:the )?(?:hey edith|wake word)|(?:the )?(?:hey edith|wake word) on)\W*$", re.I)


def match(text):
    """What was asked of her: "" when she was only called, None when the words weren't for her."""
    m = _CALL.match(text or "")
    return None if m is None else m.group(1).strip()


def switch(text):
    """True: listen for her name from now on. False: stop. None: it's about something else."""
    text = match(text) or text or ""
    return False if _STOP.match(text) else True if _START.match(text) else None


class Cutter:
    """Fed the microphone a tenth of a second at a time, hands back each thing that was said, whole."""

    def __init__(self):
        self.floor, self.quiet_end, self.gate, self.over = 0.004, 8, 0.012, 3.0
        self.reset()

    def far(self, on):
        """A recording: the other person sits further from the microphone, and longer pauses belong to one thing said."""
        self.quiet_end, self.gate, self.over = (11, 0.005, 2.2) if on else (8, 0.012, 3.0)

    def reset(self):
        self.before, self.said, self.silent, self.loud = collections.deque(maxlen=4), [], 0, 0

    @property
    def busy(self):
        return bool(self.said)

    def feed(self, chunk, rms):
        """-> the chunks of something just finished, or None."""
        loud = rms > max(self.gate, self.floor * self.over)
        if not self.said:
            if not loud:
                self.floor = 0.95 * self.floor + 0.05 * rms          # how noisy the room is
                self.before.append(chunk)
                return None
            self.said = list(self.before)
        self.said.append(chunk)
        self.loud += loud
        self.silent = 0 if loud else self.silent + 1
        if self.silent < self.quiet_end and len(self.said) < 150:
            return None
        said, loud_ones = self.said, self.loud
        if len(said) >= 150:
            self.floor = max(self.floor, rms)                        # it never goes quiet: the room got louder
        self.reset()
        return said if loud_ones >= 3 else None                     # a knock or a cough isn't speech

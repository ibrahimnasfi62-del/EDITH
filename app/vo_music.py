"""Music, free: "play Believer" finds the song on YouTube (through the web search you already set up) and plays it in an Edge that has no window
at all, so there is nothing to look at but EDITH's record player (vo_player.py). That Edge has its own folder and its own ad blocker, is run by one
worker thread here over its local control port, and ends when EDITH does."""
import base64
import concurrent.futures
import ctypes
import datetime
import hashlib
import difflib
import json
import os
import queue
import random
import re
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "data", "music-profile")     # kept apart from your own Edge
HISTORY = os.path.join(HERE, "data", "music.json")        # the songs you've played, for going back
LIKED = os.path.join(HERE, "data", "liked.json")          # your own list
COVERS = os.path.join(HERE, "data", "music-covers")
_OWN = [None]                                             # the ad blocker's set-up window
# the ad blocker for the music player only: uBlock Origin Lite from Microsoft's Edge Add-ons store, added by you with its Get button
BLOCKER = "cimighlppcgcoapaliogpjjdehbnofhn"
BLOCKER_PAGE = "https://microsoftedge.microsoft.com/addons/detail/ublock-origin-lite/" + BLOCKER
_BLOCK = re.compile(r"^\s*(?:(?:hey|ok|okay)\s+edith\b[\s,.!]*)?(?:(?:can|could)\s+you\s+)?(?:please\s+)?(?:set\s?up|install|add|get)\s+(?:(?:the|an?)\s+)?"
                    r"(?:music\s+ad[\s-]*blocker|ad[\s-]*blocker\s+(?:for|to|on)\s+(?:the\s+)?music(?:\s+window)?)[\s.!?]*$", re.I)

_LEAD = r"^\s*(?:(?:hey|ok|okay)\s+edith\b[\s,.!]*)?(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
_PLAY = re.compile(_LEAD + r"(?:play|put\s+on)\s+(?:me\s+)?(.+?)(?:\s+(?:on|from)\s+youtube(?:\s+music)?)?(?:\s+for\s+me)?(?:\s+please)?[\s.!?]*$", re.I)
_STOP = re.compile(_LEAD + r"(?:stop|close|turn\s+off)\s+(?:(?:the|my|this)\s+)?(?:music|song|youtube)(?:\s+please)?[\s.!?]*$", re.I)
# "play" that means something else: the media keys, a game, or one of your own files
_NOT = re.compile(r"^(?:(?:(?:it|that|this|them)(?:\s+again)?|again)$|(?:the\s+)?(?:next|previous|last)(?:\s+(?:song|track|one|video))?(?:\s+again)?$"
                  r"|(?:the|my|this|that)\s+(?:\w+\s+)?(?:music|song|track|video|animation|recording|audio|explosion|layers)$"
                  r"|(?:a\s+|the\s+)?(?:game|chess|quiz|hangman|tic[- ]?tac[- ]?toe)\b|devil'?s\s+advocate|along(?:$|\s+with\b)|back(?:$|\s+(?:the|my|our|this|that|it|what)\b)|(?:it|that|this|them)\s+back\b"
                  r"|.*\bwith\s+(?:me|us)$|.*\.(?:mp3|mp4|wav|m4a|mkv|mov)\b|.*\b(?:in|from)\s+(?:my\s+)?(?:downloads|documents|desktop|videos|music\s+folder)\b)", re.I)
_ANY = re.compile(r"^(?:(?:some|any|a)\s+)?(?:music|songs?|something|anything)$", re.I)
_VIDEO = re.compile(r"https?://(?:www\.|m\.|music\.)?(?:youtube\.com/watch\?(?:[^#]*&)?v=|youtu\.be/)([\w-]{11})(?![\w-])")
# other people's versions of a song: passed over unless that is what was asked for
_OTHER = ("karaoke", "reaction", "cover", "tutorial", "lesson", "how to play", "8d", "music lab", "slowed", "sped up", "reverb", "nightcore",
          "remix", "instrumental", "meaning", "explanation", "1 hour", "concert", "extended")
# a kind of music rather than one song: any long mix of it will do
_KIND = re.compile(r"\b(?:lo-?fi|jazz|classical|piano|relaxing|calm|chill|study(?:ing)?|focus|workout|gym|sleep|rain|rap|hip[- ]?hop|pop|rock|country|arabic|french)(?:\s+(?:music|songs|beats|mix))?$", re.I)


_END = r"(?:\s+please)?[\s.!?]*$"
_ITEM = r"(?:\s+(?:the\s+|my\s+|this\s+)?(?:music|song|track|record|it))?"
_CONTROLS = (("pause", re.compile(_LEAD + r"(?:pause|hold)" + _ITEM + _END, re.I)),
             ("resume", re.compile(_LEAD + r"(?:(?:resume|unpause)" + _ITEM + r"|continue\s+(?:the\s+|my\s+)?(?:music|song|track|record)|play\s+(?:the\s+|my\s+)?(?:music|song|track|record|it))" + _END, re.I)),
             ("next", re.compile(_LEAD + r"(?:(?:play\s+(?:the\s+)?)?next\s+(?:song|track|one|record)|skip(?:\s+(?:this|the))?(?:\s+(?:song|track|one))?)" + _END, re.I)),
             ("prev", re.compile(_LEAD + r"(?:(?:play\s+(?:the\s+)?)?(?:previous|last)\s+(?:song|track|one|record)(?:\s+again)?|go back a (?:song|track))" + _END, re.I)),
             ("show", re.compile(_LEAD + r"(?:show|open)\s+(?:me\s+)?(?:(?:the|my)\s+)?(?:music|music player|record player|player|records)" + _END, re.I)))
_WRONG = re.compile(_LEAD + r"(?:(?:no,?\s+)?(?:(?:that(?:s|'s| is| was)?\s+)?(?:the\s+)?wrong\s+(?:song|one)|not\s+(?:that|this)\s+(?:one|song)"
                    r"|that(?:s|'s| is| was)\s+not\s+(?:it|the\s+(?:right\s+)?(?:song|one))|(?:play\s+)?the\s+other\s+(?:one|song)))" + _END, re.I)


_LIST = r"(?:the\s+play\s*list|my\s+(?:play\s*list|songs|liked\s+songs|favou?rites?(?:\s+songs)?|music\s+list|list\s+of\s+songs)|the\s+songs\s+i\s+like|songs\s+i\s+like)"
_THIS = r"(?:this|that|it|this\s+one|(?:this|that|the)\s+(?:song|track))"
_MINE_PLAY = re.compile(_LEAD + r"(play|put\s+on|shuffle)\s+" + _LIST + _END, re.I)
_MINE_SHOW = re.compile(_LEAD + r"(?:show|open)\s+(?:me\s+)?" + _LIST + _END, re.I)
_LIKE = re.compile(_LEAD + r"(?:(?:add|save)\s+" + _THIS + r"\s+(?:to|on|in)\s+" + _LIST + r"|(?:i\s+)?(?:like|love)\s+(?:this|that)\s+(?:song|track|one))" + _END, re.I)
_UNLIKE = re.compile(_LEAD + r"(?:(?:remove|delete|take)\s+" + _THIS + r"\s+(?:from|off(?:\s+of)?|out\s+of)\s+" + _LIST + r"|unlike\s+" + _THIS + r")" + _END, re.I)
_ADD = re.compile(_LEAD + r"(?:add\s+(?:these\s+)?(?:songs?\s+)?to\s+" + _LIST + r"\s*[:\-]?\s*(?P<a>.+?)|add\s+(?P<b>.+?)\s+to\s+" + _LIST
                  + r"|(?:here\s+are\s+|these\s+are\s+)?(?:the\s+)?songs\s+i\s+like\s*:\s*(?P<c>.+?))(?:\s+please)?[\s.!?]*$", re.I | re.S)
_ADDING = re.compile(_LEAD + r"(?:add\s+(?:these\s+)?(?:songs?\s+)?to\s+" + _LIST + r"|(?:here\s+are\s+|these\s+are\s+)?(?:the\s+)?songs\s+i\s+like)", re.I)
_REPEAT_ON = re.compile(_LEAD + r"(?:(?:repeat|loop)\s+(?:this|the|that)?\s*(?:song|track|music|one)|loop\s+(?:this|it)|(?:put|keep)\s+" + _THIS + r"\s+on\s+(?:repeat|loop)"
                        r"|(?:play|keep\s+playing)\s+" + _THIS + r"(?:\s+(?:again\s+and\s+again|over\s+and\s+over|on\s+(?:repeat|loop)))"
                        r"|keep\s+playing\s+(?:this|that|the)\s+(?:song|track|one)|(?:turn\s+(?:on\s+)?)?repeat\s+on|turn\s+on\s+(?:the\s+)?repeat)" + _END, re.I)
_REPEAT_OFF = re.compile(_LEAD + r"(?:(?:stop|turn\s+off|no\s+more)\s+(?:the\s+)?(?:repeat(?:ing)?|loop(?:ing)?)(?:\s+" + _THIS + r")?|repeat\s+off|don'?t\s+repeat(?:\s+" + _THIS + r")?)" + _END, re.I)


def adding(text):
    """Is this the start of a list of songs for your playlist? Then pasted lines are kept apart."""
    return bool(_ADDING.match(text or ""))


def split_songs(text):
    """"A, B by C; D" or one a line -> the songs, without numbering."""
    parts = re.split(r"[\n;,]+", text or "")
    parts = [re.sub(r"^\s*(?:\d+\s*[.)]|[-*\u2022])\s*", "", p).strip(" \"'.") for p in parts]
    parts = [re.sub(r"(?i)^(?:and\s+)?(?:(?:the|a)\s+)?(?:song|track)\s+(?:(?:called|named)\s+)?", "", p) for p in parts]
    return [p for p in parts if p][:40]


def find_song(text):
    """A line of your list -> the song it means, or None."""
    found = which_songs(text)
    if not found and " - " in text:                          # "Singer - Song"
        text = text.replace(" - ", " ")
        found = which_songs(text)
    said = _key_words(text)
    own = lambda title: _words(re.split(r"(?i)\s+(?:ft|feat)\b|[\(\[]", title)[0])                # without "(feat. someone)"
    found = [one for one in found if any(_near(w, own(one["title"])) for w in said)]      # a singer's name alone picks no song
    song = found[0] if found else None
    if song is None or song["rank"] < 250000:                # nothing, or one hardly anyone plays: was a famous one meant?
        song = guess(text, 3 * song["rank"] if song else 0) or song
    return {k: song[k] for k in ("title", "artist", "art")} if song else None


def add_songs(text, say):
    names = split_songs(text)

    def look(name):
        mine = liked()
        at = in_list(name)                                   # close to one you have: it's that one
        return mine[at] if at is not None else find_song(name)

    def apart(name, parts):
        """"Believer and Back and Black": the longest names that are songs, from the left. -> [(what was said, song or None)]"""
        out, i = [], 0
        while i < len(parts):
            for j in range(len(parts), i, -1):
                said = " and ".join(parts[i:j])
                song = look(said) if said != name else None
                if song:
                    break
            else:
                said, j, song = parts[i], i + 1, None
            out.append((said, song))
            i = j
        return out

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        found = list(pool.map(look, names))
    for i in range(len(names) - 1, -1, -1):                  # two songs joined by "and", unless it is one song's name
        parts = re.split(r"(?i)\s+and\s+", names[i])
        if not found[i] and len(parts) > 1:
            pairs = apart(names[i], parts)
            names[i:i + 1], found[i:i + 1] = [n for n, _ in pairs], [one for _, one in pairs]
    have = {key(s) for s in liked()}
    new = [s for s in found if s and key(s) not in have]
    added = like(new)
    missed = [n for n, s in zip(names, found) if not s]
    if not any(found):
        return say("Music", "I couldn't find %s. Say the song and the singer." % (", ".join(missed[:3]) or "any song there"))
    called = lambda song: "%s by %s" % (song["title"], song["artist"]) if song.get("artist") else song["title"]
    if added == 1:                                           # named, so you can see what was understood
        words = "Added %s to your list." % called(new[0])
    elif added:
        words = "Added %d songs to your list." % added
    else:
        here = [s for s in found if s]
        words = "%s is already on your list." % called(here[0]) if len(here) == 1 else "Those are already on your list."
    if missed:
        words += " I couldn't find %s." % ", ".join(missed[:3])
    return dict(card(words), tab="mine")


def wants(q):
    """The song or kind of music asked for, "" for any music, or None when this isn't asking for music."""
    m = _PLAY.match(q or "")
    if not m:
        return None
    name = m.group(1).strip().strip("\"'")
    if _ANY.match(name):
        return ""
    if _NOT.match(name):
        return None
    name = re.sub(r"^(?:(?:the|a)\s+)?(?:song|track)[\s,.:?\-]+(?:(?:called|named)\s+)?", "", name, flags=re.I)
    name = re.sub(r"^(?:some(?:thing)?|anything)\s+", "", name, flags=re.I)
    return name or None


_SMALL = {"by", "the", "a", "an", "song", "music", "from", "track"}
_VERSIONS = ("remix", "live", "version", "acoustic", " mix)", " edit)")     # not what a plain name asks for


def _words(text):
    return re.findall(r"\w+", (text or "").lower().replace("'", "").replace("\u2019", ""))


def _plain(name, whole=False):
    """A song's or singer's name with nothing but its letters, for comparing."""
    name = re.split(r"(?i)\s+(?:ft|feat|featuring)\b\.?", name or "")[0]
    if not whole:
        name = re.sub(r"[\(\[].*?[\)\]]", " ", name).split(" - ")[0]
    return "".join(_words(name.replace("_", " ")))


def _near(word, words):
    """Is the word among them, give or take a typing slip?"""
    return word in words or len(word) > 5 and any(difflib.SequenceMatcher(None, word, other).ratio() >= 0.82 for other in words)


def songs_search(text):
    """Deezer's free music search (it is sent the words asked for, nothing else). -> [{title, artist, rank, art}], or []."""
    url = "https://api.deezer.com/search?" + urllib.parse.urlencode({"q": text, "limit": 100})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "VoiceNotch/1.0"}), timeout=6) as r:
            found = json.load(r).get("data") or []
        return [{"title": one["title"], "artist": one["artist"]["name"], "rank": one.get("rank") or 0,
                 "art": (one.get("album") or {}).get("cover_xl") or (one.get("album") or {}).get("cover_big") or ""} for one in found]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def which_songs(name):
    """The real songs "play <name>" could mean, the likeliest first: every asked word in the song or singer's name, a song of exactly that
    name before others, then the most played one. [] for a kind of music, or when nothing fits."""
    if not name or _KIND.match(name):
        return []
    asked = [w for w in _words(name) if w not in _SMALL] or _words(name)
    fits, seen = [], set()
    for one in songs_search(re.sub(r"(?i)\s+by\s+", " ", name)):
        title, singer, low = _words(one["title"]), _words(one["artist"]), one["title"].lower()
        if not all(_near(w, title + singer) for w in asked):
            continue
        if any(x in low and x.strip(" )") not in name.lower() for x in _OTHER + _VERSIONS):
            continue
        short_title = [w for w in _words(re.sub(r"[\(\[].*?[\)\]]", " ", one["title"]).split(" - ")[0]) if w not in _SMALL]
        said = [w for w in asked if not _near(w, singer)] or asked
        exact = len(said) == len(short_title) and all(_near(w, short_title) for w in said)
        key = (_plain(one["title"]), _plain(one["artist"]))
        if key not in seen:
            seen.add(key)
            fits.append((exact, one["rank"], len(fits), one))
    return [one for _e, _r, _n, one in sorted(fits, key=lambda f: (not f[0], -f[1], f[2]))]


# -- close enough: a name said or typed a bit wrong ----------------------------
def _sound(word):
    """A word roughly as it sounds, so "lites" is "lights" and "yello" is "yellow"."""
    for old, new in (("ight", "it"), ("ph", "f"), ("ck", "k"), ("rh", "r"), ("gh", ""), ("q", "k"), ("z", "s")):
        word = word.replace(old, new)
    word = re.sub(r"c(?=[eiy])", "s", word)                          # "city" starts like "s"
    word = re.sub(r"^kn", "n", re.sub(r"^wr", "r", re.sub(r"c(?!h)", "k", word)))
    return re.sub(r"(.)\1+", r"\1", word[:1] + word[1:].replace("y", "i"))


def _ratio(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def _key_words(text):
    return [w for w in _words(text) if w not in _SMALL] or _words(text)


def _title_score(said, title):
    """Two lists of words, a said name and a song's -> 0 to 1."""
    a, b = "".join(said), "".join(title)
    if not a or not b:
        return 0.0
    plain = _ratio(a, b)
    score = max(plain, 0.97 * _ratio("".join(map(_sound, said)), "".join(map(_sound, title))))
    bare = lambda text: text[:1] + re.sub(r"[aeiou]", "", _sound(text)[1:])
    if min(len(a), len(b)) >= 6 and plain >= 0.6 and bare(a) == bare(b):            # only the vowels differ
        score = max(score, 0.85)
    part = len(a) >= 5 and 2 * len(a) >= len(b)                                      # most of a longer name: "shape", "someone"
    if part and all(w in title or len(w) > 3 and any(_ratio(w, x) >= 0.8 for x in title) for w in said):
        score = max(score, 0.82)
    return score


def closeness(name, title, artist):
    """How likely it is that the name means this song, 0 to 1. A singer's name on its own is not a song."""
    title_words = _key_words(re.sub(r"[\(\[].*?[\)\]]", " ", title or "").split(" - ")[0])
    singer, singer_words = _plain(artist), _words(artist)

    def best(said):
        forms = [said]
        rest = [w for w in said if not _near(w, singer_words)]
        if len(rest) < len(said):
            forms.append(rest)
        joined = "".join(said)
        if len(singer) >= 3 and singer in joined:                                    # "cold play yellow"
            forms.append([joined.replace(singer, "")])
        if not all(forms):                                                           # nothing left but the singer
            return 0.0
        return max(_title_score(f, title_words) for f in forms)

    score = best(_key_words(name))
    m = re.match(r"(?i)^(.+)\s+by\s+(.+)$", name or "")
    if m:                                                                            # "... by someone": the singer must fit too
        by = "".join(_key_words(m.group(2)))
        fits = by in singer or max(_ratio(by, singer), _ratio(_sound(by), _sound(singer))) >= 0.75
        score = max(score, _title_score(_key_words(m.group(1)), title_words)) if fits else (score if score >= 0.95 else 0.0)
    return score


def _enough(score, title):
    return score >= (0.86 if len("".join(_key_words(title))) <= 5 else 0.8)           # short names are easy to mix up


def in_list(name, sure=False):
    """The song on your list that the name means -> its place, or None. sure: you said it is on the list, so a rougher guess will do."""
    if not name or (_KIND.match(name) and not sure):
        return None
    best, place = 0.0, None
    for n, song in enumerate(liked()):
        score = closeness(name, song["title"], song.get("artist", ""))
        if (score >= 0.65 if sure else _enough(score, song["title"])) and score > best:
            best, place = score, n
    return place


def guess(name, over=0):
    """A misspelled or misheard name. -> the closest real song, the better known one first, or None. over: only songs better known than this."""
    words = _key_words(name)
    asked = [re.sub(r"(?i)\s+by\s+", " ", name)]
    if len(words) > 1:                                        # the search copes with most slips; without the shortest word, with more
        short = min(words, key=len)
        asked.append(" ".join(w for w in words if w != short))
    best, found = 0.0, None
    for text in asked:
        for one in songs_search(text):
            low = one["title"].lower()
            if any(x in low and x.strip(" )") not in name.lower() for x in _OTHER + _VERSIONS):
                continue
            score = closeness(name, one["title"], one["artist"])
            if one["rank"] > over and _enough(score, one["title"]) and score + one["rank"] / 1e7 > best:
                best, found = score + one["rank"] / 1e7, one
    return found


def about(vid):
    """Who put the video up, from YouTube's own free lookup. None: it is gone or private, so it wouldn't play. "": can't tell."""
    url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote("https://www.youtube.com/watch?v=" + vid, safe="")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "VoiceNotch/1.0"}), timeout=6) as r:
            return json.load(r).get("author_name") or ""
    except urllib.error.HTTPError as exc:
        return None if exc.code in (403, 404) else ""           # 401 is only "may not be shown inside other sites"
    except (OSError, ValueError):
        return ""


def pick(results, name, who=lambda vid: "", must=None):
    """The search result to play: a YouTube video that exists, with the asked words in its title, best from the artist's own channel.
    must=(song, singer): only a video that names that song and that singer will do. -> (id, title, channel) or None."""
    words = set(re.findall(r"\w+", name.lower())) - {"by", "the", "a", "song", "music"}
    found = []
    for r in results:
        m, title = _VIDEO.match(r.get("url") or ""), r.get("title") or ""
        if not m:
            continue
        low = title.lower()
        if must and not set(_words(re.sub(r"[\(\[].*?[\)\]]", " ", must[0]).split(" - ")[0])) <= set(_words(title)):
            continue
        score = 2 * sum(w in low for w in words) + ("official" in low) - 3 * any(x in low and x not in name.lower() for x in _OTHER)
        found.append((score, m.group(1), title))
    best = None
    top = sorted(found, key=lambda f: -f[0])[:6]
    with concurrent.futures.ThreadPoolExecutor(6) as pool:                       # asked all at once: one after another takes seconds
        owners = list(pool.map(who, [vid for _score, vid, _title in top]))
    for (score, vid, title), by in zip(top, owners):
        if by is None:
            continue
        channel = by.lower().replace(" ", "")
        if must and _plain(must[1]) not in "".join(_words(title + " " + by)):
            continue
        score += 3 * ("vevo" in channel or channel.endswith("-topic") or any(w in channel for w in words if len(w) > 3))
        if best is None or score > best[0]:
            best = (score, vid, title, by)
    return best and best[1:]


def short(title):
    """The video's name without "- YouTube", "(Official Video)" and the like, fit to be said out loud."""
    title = re.sub(r"\s*-\s*YouTube\s*$", "", title)
    title = re.sub(r"\s*[\(\[][^\)\]]*(?:official|lyric|video|audio|visuali[sz]er|\bhd\b|\b4k\b)[^\)\]]*[\)\]]", "", title, flags=re.I).strip(" -|")
    return title if len(title) <= 70 else title[:70].rsplit(" ", 1)[0]


def _videos(query):
    import vo_web
    if vo_web.engine() == "basic" or vo_web.local_only():
        return []
    try:
        return vo_web.search(query, 8, sites=["youtube.com"])
    except Exception:
        return []


def video_of(song):
    """The video of exactly this song by this singer. -> (id, title, channel) or None."""
    name = song["artist"] + " " + re.sub(r"[\(\[].*?[\)\]]", " ", song["title"]).split(" - ")[0].strip()
    return pick(_videos(name + " official music video"), name, about, must=(song["title"], song["artist"]))


def find(name):
    """What to play for "play <name>". -> ({id, title, artist, art}, the other songs it could have meant), or (None, [])."""
    import vo_web
    if vo_web.engine() == "basic" or vo_web.local_only():
        return None, []
    songs = which_songs(name)
    for i, song in enumerate(songs[:2]):
        found = video_of(song)
        if found:
            title = re.sub(r"\s*[\(\[](?:feat|ft|with)\b.*?[\)\]]", "", song["title"], flags=re.I)
            return {"id": found[0], "title": title, "artist": song["artist"], "art": song["art"]}, songs[i + 1:]
    query = "popular music mix" if not name else name + " music mix" if _KIND.match(name) else name + " official music video"
    found = pick(_videos(query), name, about)                   # not a song the music search knows: the best video for the words
    if not found:
        return None, []
    title, artist = split(found[1], found[2])
    return {"id": found[0], "title": title or name or "Music", "artist": artist}, []


def _pids():
    """The program of the ad blocker's set-up window, also when EDITH was restarted since opening it."""
    if _OWN[0] and _OWN[0].poll() is None:
        return {_OWN[0].pid}
    if not os.path.exists(os.path.join(PROFILE, "lockfile")):        # Edge holds this file while it runs
        return set()
    script = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -and $_.CommandLine.Contains('%s')"
              " -and -not $_.CommandLine.Contains('--type=') } | ForEach-Object { $_.ProcessId }") % PROFILE.replace("'", "''")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                             timeout=10, creationflags=0x08000000).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {int(n) for n in out.split() if n.isdigit()}


def _windows(pids):
    user32, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(hwnd, _):
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True
    user32.EnumWindows(look, 0)
    return found


def close_windows():
    """The ad blocker's set-up window uses the same folder as the player, so it has to go before the player can start."""
    pids = _pids()
    hwnds = _windows(pids) if pids else []
    for hwnd in hwnds:
        ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)      # WM_CLOSE, as if you pressed its cross
    if hwnds:
        end = time.monotonic() + 3.0
        while time.monotonic() < end and os.path.exists(os.path.join(PROFILE, "lockfile")):
            time.sleep(0.1)
    _OWN[0] = None


# ================================================================== the player with no window ==
def cdp(url, method, params=None, timeout=6):
    """One request to Edge's control port (a tiny WebSocket client, nothing to install). -> the result."""
    host, path = url[5:].split("/", 1)
    name, port = host.split(":")
    body = json.dumps({"id": 1, "method": method, "params": params or {}}).encode("utf-8")
    mask = os.urandom(4)
    size = bytes([0x80 | len(body)]) if len(body) < 126 else b"\xfe" + struct.pack(">H", len(body))
    with socket.create_connection((name, int(port)), timeout=timeout) as s:
        s.sendall(("GET /%s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                   % (path, host, base64.b64encode(os.urandom(16)).decode())).encode("ascii"))
        f = s.makefile("rb")
        while f.readline() not in (b"\r\n", b""):
            pass
        s.sendall(b"\x81" + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(body)))
        message = b""
        while True:
            first, second = f.read(2)
            n = second & 0x7F
            if n == 126:
                n = struct.unpack(">H", f.read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", f.read(8))[0]
            data = f.read(n)
            if first & 0x0F > 2:                                # a ping or a close, not part of the answer
                continue
            message += data
            if first & 0x80:
                reply, message = json.loads(message.decode("utf-8")), b""
                if reply.get("id") == 1:
                    return reply.get("result") or {}


class Player:
    """The Edge with no window. Everything here runs on the worker thread."""

    def __init__(self):
        self.proc, self.port, self.page = None, 0, ""

    def alive(self):
        return bool(self.proc and self.proc.poll() is None)

    def get(self, path):
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (self.port, path), timeout=3) as r:
            return json.load(r)

    def start(self):
        if self.alive():
            return
        import vo_viewer
        exe = vo_viewer._edge()
        if not exe:
            raise OSError("no Edge")
        close_windows()
        note = os.path.join(PROFILE, "DevToolsActivePort")
        if os.path.exists(note):
            os.remove(note)
        self.page = ""
        self.proc = subprocess.Popen([exe, "--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + PROFILE,
                                      "--autoplay-policy=no-user-gesture-required", "--no-first-run", "--no-default-browser-check",
                                      "--edge-skip-compat-layer-relaunch", "--disable-background-mode", "--disable-sync", "--window-size=640,360", "about:blank"])
        vo_viewer._tie(self.proc)                               # ends with EDITH: music with no window must never outlive its Stop button
        end = time.monotonic() + 12
        while time.monotonic() < end:
            try:
                with open(note, encoding="ascii") as f:
                    self.port = int(f.readline())
                return
            except (OSError, ValueError):
                time.sleep(0.1)
        raise OSError("Edge didn't start")

    def tab(self):
        if not self.page:
            for t in self.get("/json/list"):
                if t.get("type") == "page" and (t.get("url", "").startswith("about:") or "youtube.com" in t.get("url", "")):
                    self.page = t["webSocketDebuggerUrl"]
                    break
        if not self.page:
            raise OSError("no page")
        return self.page

    def open(self, vid):
        self.start()
        cdp(self.tab(), "Page.navigate", {"url": "https://www.youtube.com/watch?v=" + vid})

    def run(self, script):
        return (cdp(self.tab(), "Runtime.evaluate", {"expression": script, "returnByValue": True}).get("result") or {}).get("value")

    def close(self):
        if not self.alive():
            return
        try:
            cdp(self.get("/json/version")["webSocketDebuggerUrl"], "Browser.close")
            self.proc.wait(3)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            self.proc.kill()
        self.proc, self.page = None, ""


_P = Player()
_JOBS = queue.Queue()
_LOCK = threading.Lock()
_SONG = [None]          # what is on: {id, title, artist, paused, at, dur, ad, since}
_REPEAT = [False]       # the same song again and again
_QUEUE = [False]        # playing your own list, in its order
_LIKED = [None, []]     # your list as last read
_SUGGEST = {"for": "", "songs": [], "busy": False}
_ASKED = [""]           # what was asked for when a song came off your list
_OTHERS = []            # other songs the last request could have meant
_VOLUME = [1.0]
_WORKER = [None]

_LOOK = ("(()=>{const v=document.querySelector('video');if(!v)return null;v.muted=false;v.volume=%.2f;"
         "v.loop=%s&&!document.querySelector('.ad-showing');"          # repeat: never loop an ad
         "return{paused:v.paused,at:v.currentTime,dur:v.duration||0,ended:v.ended,ad:!!document.querySelector('.ad-showing'),"
         "id:new URLSearchParams(location.search).get('v')}})()")


def now():
    """What is playing, for drawing: a copy, or None. Cheap: called many times a second."""
    with _LOCK:
        song = dict(_SONG[0]) if _SONG[0] else None
    if song:
        song.update(cover=cover(song["id"]), repeat=_REPEAT[0], liked=is_liked(song))
    return song


def _tag(song):
    return song.get("id") or "s-" + hashlib.sha1("|".join(key(song)).encode("utf-8")).hexdigest()[:12]


def cover(vid):
    return os.path.join(COVERS, vid + ".jpg")


def cover_of(song):
    return cover(_tag(song))


def album_cover(title, artist):
    """The song's own cover art. -> the picture's address, or "" when there is no sure match: a wrong cover is worse than the video's picture."""
    results = songs_search((artist + " " + title).strip())
    for song, singer in ((title, artist), (artist, title)):              # some videos are named "Song - Singer"
        for whole in (True, False):                                       # the very same version first, then any version of it
            for one in results:
                who, mine = _plain(one["artist"]), _plain(singer)
                if _plain(song) and _plain(one["title"], whole) == _plain(song, whole) and (not mine or mine in who or who and who in mine) and one["art"]:
                    return one["art"]
    return ""


def fetch_cover(song):
    """The picture for the middle of the record: the song's cover art, else the video's picture."""
    path = cover_of(song)
    if os.path.exists(path):
        return
    video = "https://i.ytimg.com/vi/%s/mqdefault.jpg" % song["id"] if song.get("id") else ""
    for url in (song.get("art") or album_cover(song.get("title") or "", song.get("artist") or ""), video):
        if not url:
            continue
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "VoiceNotch/1.0"}), timeout=8) as r:
                data = r.read(4000000)
            os.makedirs(COVERS, exist_ok=True)
            with open(path + ".part", "wb") as f:                  # the bar must never see half a picture
                f.write(data)
            os.replace(path + ".part", path)
            return
        except OSError:
            pass                                                    # a plain record is drawn if neither comes


def history():
    try:
        with open(HISTORY, encoding="utf-8") as f:
            return [s for s in json.load(f) if isinstance(s, dict) and s.get("id")]
    except (OSError, ValueError):
        return []


def _remember(song):
    rest = [s for s in history() if s["id"] != song["id"]]
    try:
        with open(HISTORY, "w", encoding="utf-8") as f:
            json.dump([{k: song[k] for k in ("id", "title", "artist", "art") if song.get(k)}] + rest[:11], f)
    except OSError:
        pass


def split(title, channel=""):
    """A video's title -> (song, artist), as well as it can be told."""
    name = short(title).split(" | ")[0]
    parts = re.split(r"\s+[-\u2013\u2014]\s+", name, maxsplit=1)
    if len(parts) == 2:
        return parts[1].strip(), parts[0].strip()
    artist = re.sub(r"(?i)vevo$| - topic$|\bofficial\b", "", channel or "").strip()
    return name, artist


def _begin(song):
    """Worker: put this record on."""
    picture = threading.Thread(target=fetch_cover, args=(dict(song),), name="music cover", daemon=True)
    picture.start()                                            # while the video loads
    _P.open(song["id"])
    picture.join(4.0)
    with _LOCK:
        _SONG[0] = dict(song, paused=False, at=0.0, dur=0.0, ad=False, since=time.monotonic())
    _remember(song)
    suggestions()                                             # start looking for more like it


def _off():
    with _LOCK:
        _SONG[0] = None
    _REPEAT[0] = _QUEUE[0] = False
    _P.close()


# ================================================================== your songs, and more like them ==
def key(song):
    return (_plain(song.get("title")), _plain(song.get("artist")))


def liked():
    """Your list, the newest first. Kept in memory: the bar asks many times a second."""
    with _LOCK:
        if _LIKED[0] != LIKED:
            try:
                with open(LIKED, encoding="utf-8") as f:
                    _LIKED[:] = [LIKED, [s for s in json.load(f) if isinstance(s, dict) and s.get("title")]]
            except (OSError, ValueError):
                _LIKED[:] = [LIKED, []]
        return list(_LIKED[1])


def _keep(songs):
    with _LOCK:
        _LIKED[:] = [LIKED, songs[:300]]
    try:
        with open(LIKED + ".part", "w", encoding="utf-8") as f:
            json.dump([{k: s[k] for k in ("title", "artist", "art", "id") if s.get(k)} for s in songs[:300]], f, ensure_ascii=False)
        os.replace(LIKED + ".part", LIKED)
    except OSError:
        pass


def is_liked(song):
    return key(song) in {key(s) for s in liked()}


def like(songs):
    """Put songs on your list. -> how many weren't on it yet."""
    have, new = {key(s) for s in liked()}, []
    for song in songs:
        if key(song) not in have:
            have.add(key(song))
            new.append({k: song[k] for k in ("title", "artist", "art", "id") if song.get(k)})
    if new:
        _keep(new + liked())
    return len(new)


def unlike(song):
    _keep([s for s in liked() if key(s) != key(song)])


def _deezer(path):
    try:
        with urllib.request.urlopen(urllib.request.Request("https://api.deezer.com/" + path, headers={"User-Agent": "VoiceNotch/1.0"}), timeout=6) as r:
            return json.load(r).get("data") or []
    except (OSError, ValueError, AttributeError):
        return []


def similar(artists, seed=""):
    """Songs you might like, from the singers on your list: more of theirs, and songs by singers like them (Deezer is sent the singers' names).
    -> up to 12 {title, artist, art}, the same ones all day."""
    def number(name):
        found = _deezer("search/artist?" + urllib.parse.urlencode({"q": name, "limit": 1}))
        return found[0]["id"] if found and _plain(found[0].get("name")) == _plain(name) else None

    rng = random.Random(seed or "|".join(artists))
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        ids = [i for i in pool.map(number, artists[:3]) if i]
        related = [one for found in pool.map(lambda i: _deezer("artist/%s/related?limit=8" % i), ids) for one in found]
        rng.shuffle(related)
        theirs = list(pool.map(lambda i: _deezer("artist/%s/top?limit=10" % i), ids))
        others = list(pool.map(lambda one: _deezer("artist/%s/top?limit=4" % one["id"]), related[:6]))

    def songs(groups):
        out = []
        for group in groups:
            tracks = [{"title": t["title"], "artist": t["artist"]["name"], "art": (t.get("album") or {}).get("cover_xl") or ""}
                      for t in group if t.get("title") and t.get("artist")]
            rng.shuffle(tracks)
            out.append(tracks)
        return out

    mine, new = songs(theirs), songs(others)
    out, seen = [], set()
    for turn in range(6):                                    # a singer you know, then one you may not
        for group in (mine[turn % len(mine)] if mine else [], new[turn % len(new)] if new else [], new[(turn + 3) % len(new)] if new else []):
            for song in group:
                if key(song) not in seen and not any(x in song["title"].lower() for x in _VERSIONS):
                    seen.add(key(song))
                    out.append(song)
                    break
    return out[:12]


def _seeds():
    artists = []
    with _LOCK:
        playing = dict(_SONG[0]) if _SONG[0] else None
    for song in liked() or ([playing] if playing else []):
        if song.get("artist") and song["artist"] not in artists:
            artists.append(song["artist"])
    return artists[:3]


def _suggest(seeds, stamp):
    """Its own thread: finding them takes a few seconds, and the bar never waits."""
    found = similar(seeds, stamp)
    for song in found[:8]:
        fetch_cover(song)
    with _LOCK:
        if _SUGGEST["for"] == stamp:
            _SUGGEST.update(songs=found, busy=False)


def suggestions():
    """Up to four songs that aren't on your list or playing. -> (songs, still looking)"""
    seeds = _seeds()
    stamp = "%s|%s" % (datetime.date.today(), "|".join(seeds))
    with _LOCK:
        start = bool(seeds) and _SUGGEST["for"] != stamp
        if start:
            _SUGGEST.update({"for": stamp, "busy": True})
        found, busy = list(_SUGGEST["songs"]), _SUGGEST["busy"] and bool(seeds)
        playing = [key(_SONG[0])] if _SONG[0] else []
    if start:
        threading.Thread(target=_suggest, args=(seeds, stamp), name="music ideas", daemon=True).start()
    skip = {key(s) for s in liked()} | set(playing)
    return [s for s in found if key(s) not in skip][:4] if seeds else [], busy


def library():
    """What the record player lists under the record."""
    songs, busy = suggestions()
    on = now()
    return {"liked": [dict(s, on=bool(on) and key(s) == key(on)) for s in liked()], "suggest": [dict(s, cover=cover_of(s)) for s in songs], "looking": busy}


def _resolve(song):
    """The video for a song from your list or the suggestions. -> the song with its id, or None."""
    if song.get("id") and about(song["id"]) is not None:
        return dict(song)
    found = video_of(song) or pick(_videos(song.get("artist", "") + " " + song["title"] + " official music video"), song["title"], about)
    if not found:
        return None
    mine = liked()
    for one in mine:                                        # remembered, so the next time is quick
        if key(one) == key(song):
            one["id"] = found[0]
            _keep(mine)
    return dict(song, id=found[0])


def _play_from(songs, at, step=1):
    """Worker: songs[at], and past any that can't be found."""
    for n in range(min(len(songs), 4)):
        song = _resolve(songs[(at + n * step) % len(songs)])
        if song:
            _begin(song)
            return True
    return False


def _other(step):
    """Worker: on to the next record (step 1) or back (-1)."""
    with _LOCK:
        song = dict(_SONG[0]) if _SONG[0] else None
    mine = liked()
    if _QUEUE[0] and mine:                                   # playing your list: round and round it
        keys = [key(s) for s in mine]
        at = keys.index(key(song)) + step if song and key(song) in keys else 0
        return _play_from(mine, at % len(mine), step)
    if step > 0:
        ideas = suggestions()[0]
        return bool(ideas) and _play_from(ideas, 0)
    old = history()
    ids = [s["id"] for s in old]
    at = ids.index(song["id"]) if song and song["id"] in ids else -1
    return at + 1 < len(old) and _play_from(old[at + 1:], 0)


def play_mine_from(at):
    """A click on a line of your list: play on from there. Never waits."""
    _send("mine:%d" % at)


def play_mine(shuffle=False, at=0):
    """Play your list. -> False when it is empty."""
    mine = liked()
    if not mine:
        return False
    if shuffle:
        random.shuffle(mine)
        _keep(mine)
    return _send("mine:%d" % at, wait=25.0)


def _do(job):
    op = job[0]
    if op == "begin":
        _QUEUE[0] = False
        _begin(job[1])
    elif op == "stop":
        _off()
    elif op in ("pause", "resume", "toggle"):
        how = {"pause": "v.pause()", "resume": "v.play()", "toggle": "v.paused?v.play():v.pause()"}[op]
        _P.run("(()=>{const v=document.querySelector('video');if(v){%s}})()" % how)
    elif op in ("next", "prev"):
        _other(1 if op == "next" else -1)
    elif op.startswith("seek:"):                              # a click on the progress bar; not while an ad is on
        _P.run("(()=>{const v=document.querySelector('video');if(v&&v.duration&&!document.querySelector('.ad-showing'))v.currentTime=v.duration*%.3f})()"
               % min(0.98, max(0.0, float(op[5:]))))
    elif op.startswith("mine:"):
        _QUEUE[0] = True
        if not _play_from(liked(), int(op[5:])):
            raise OSError("none of them")
    elif op.startswith("pick:"):
        ideas, n = suggestions()[0], int(op[5:])
        if n < len(ideas):
            _QUEUE[0] = False
            _play_from(ideas[n:n + 1], 0)
    _look()


def _look():
    """Worker: how far the record is, and on to the next when it ends."""
    with _LOCK:
        song = _SONG[0]
    if not song:
        return
    if not _P.alive():
        _off()
        return
    state = _P.run(_LOOK % (_VOLUME[0], "true" if _REPEAT[0] else "false"))
    if not state:
        return
    moved = state["id"] and state["id"] != song["id"]           # YouTube went on to a video of its own choosing
    if not state["ad"] and (state["ended"] or moved) and time.monotonic() - song["since"] > 5:
        if _REPEAT[0]:                                        # it ended or wandered off all the same: put it on again
            _begin({k: song[k] for k in ("id", "title", "artist", "art") if song.get(k)})
        elif not _other(1):
            _off()
        return
    with _LOCK:
        if _SONG[0] is song:
            song.update(paused=bool(state["paused"]), at=float(state["at"] or 0), dur=float(state["dur"] or 0), ad=bool(state["ad"]))


def _work():
    while True:
        try:
            job = _JOBS.get(timeout=0.3 if _SONG[0] else None)
        except queue.Empty:
            job = None
        done = job[-1] if job else None
        try:
            if job:
                _do(job[:-1])
                if done:
                    done["ok"] = True
            else:
                _look()
        except Exception as exc:                                # a lost connection is tried again at the next look
            if done:
                done["error"] = repr(exc)
        if done:
            done["event"].set()


def _send(*job, wait=0.0):
    if not _WORKER[0]:
        _WORKER[0] = threading.Thread(target=_work, name="music", daemon=True)
        _WORKER[0].start()
    done = {"event": threading.Event()} if wait else None
    _JOBS.put(job + (done,))
    if done:
        done["event"].wait(wait)
    return bool(done and done.get("ok"))


def control(op):
    """A button on the record player, or a spoken "pause": never waits."""
    if op == "repeat":
        _REPEAT[0] = not _REPEAT[0]
        _send("volume")                                       # any little job: it looks again, which sets the repeat
        return
    if op == "like":
        on = now()
        if on:
            (unlike if on["liked"] else lambda song: like([song]))(on)
        return
    _send(op)


def volume(level):
    """Turned down while you talk or EDITH does, and back up after."""
    if level != _VOLUME[0]:
        _VOLUME[0] = level
        if _SONG[0]:
            _send("volume")


def stop():
    """Stop the music. -> whether anything was on."""
    was = bool(_SONG[0])
    if was:
        _send("stop", wait=5.0)
    return was


def card(reply=""):
    return {"kind": "music", "title": "Music", "reply": reply, "text": reply, "live": True}


def blocked():
    """Is the ad blocker in the music window already?"""
    return os.path.isdir(os.path.join(PROFILE, "Default", "Extensions", BLOCKER))


def add_blocker(say):
    """Opens the blocker's page inside the music window's own Edge, for you to press Get."""
    import vo_viewer
    if blocked():
        return say("Music", "The music player already has its ad blocker.")
    exe = vo_viewer._edge()
    if not exe:
        return say("Music", "I need Microsoft Edge for that.")
    stop()
    close_windows()
    _OWN[0] = subprocess.Popen([exe, "--user-data-dir=" + PROFILE, "--no-first-run", "--no-default-browser-check",
                                "--edge-skip-compat-layer-relaunch", "--disable-background-mode", "--disable-sync", BLOCKER_PAGE])
    return say("Music", "Press Get, then Add extension. It is only for the music player.")


def _put_on(song, say, extra=""):
    if not _send("begin", song, wait=25.0):
        return say("Music", "I couldn't start the music. I need Microsoft Edge for it.")
    by = " by " + song["artist"] if song.get("art") else ""       # only when the singer's name is certain
    return card("Playing %s%s%s." % (song["title"], by, extra))


_FROM_LIST = re.compile(r"\s+(?:from|in|on|off)\s+" + _LIST + r"$", re.I)


def play(name, say):
    sure = bool(_FROM_LIST.search(name))                     # "... from my playlist"
    name = _FROM_LIST.sub("", name)
    at = in_list(name, sure)
    if at is not None:                                       # close to one on your list: that is the one, and then on through the list
        _ASKED[0] = name
        del _OTHERS[:]
        if not _send("mine:%d" % at, wait=25.0):
            return say("Music", "I couldn't start that one.")
        song = now() or liked()[at]
        return card("Playing %s by %s from your songs." % (song["title"], song.get("artist") or "YouTube"))
    _ASKED[0] = ""
    song, others = find(name)
    if not song:
        return say("Music", "I couldn't find %s. Say the song and the singer." % (name or "any music"))
    _OTHERS[:] = others
    return _put_on(song, say)


def wrong_song(say):
    """"Wrong song": the next one the same words could have meant."""
    if _ASKED[0] and not _OTHERS:                             # it came off your list; now look further
        on = now()
        _OTHERS[:] = [s for s in which_songs(_ASKED[0]) if not on or key(s) != key(on)][:5]
        _ASKED[0] = ""
    while _OTHERS:
        meant = _OTHERS.pop(0)
        found = video_of(meant)
        if found:
            return _put_on({"id": found[0], "title": meant["title"], "artist": meant["artist"], "art": meant["art"]}, say, " instead")
    return say("Music", "Say play, then the song and the singer, and I'll get that one.")


def handle(q, say):
    """A card when this was about music, else None (the play, pause and volume keys then do as before)."""
    q = q or ""
    short_answer = lambda text: dict(say("Music", text), dock_only=True)       # said, and the small player on the bar shows the rest
    if _BLOCK.match(q):
        return add_blocker(say)
    on = now()
    if on and _REPEAT_ON.match(q):
        _REPEAT[0] = False
        control("repeat")
        return short_answer("I'll keep playing this one.")
    if on and _REPEAT_OFF.match(q):
        _REPEAT[0] = True
        control("repeat")
        return short_answer("Repeat is off.")
    if on and _LIKE.match(q):
        return short_answer("Added to your songs." if like([on]) else "It's already in your songs.")
    if on and _UNLIKE.match(q):
        unlike(on)
        return short_answer("Removed from your songs.")
    m = _MINE_PLAY.match(q)
    if m:
        if not liked():
            return dict(card("Your list is empty. Add songs, or press the heart on one that's playing."), tab="mine")
        if not play_mine(shuffle=m.group(1).lower() == "shuffle"):
            return say("Music", "I couldn't start your songs.")
        return dict(card("Playing your songs."), tab="mine")
    if _MINE_SHOW.match(q):
        return dict(card("Here are your songs." if liked() else "Your list is empty."), tab="mine")
    m = _ADD.match(q)
    if m:
        return add_songs(m.group("a") or m.group("b") or m.group("c"), say)
    if _SONG[0] and _WRONG.match(q):
        return wrong_song(say)
    if _STOP.match(q):
        return short_answer("Stopped the music.") if stop() else None
    for op, pattern in _CONTROLS:
        if pattern.match(q):
            if op == "show":
                return card()
            if not _SONG[0]:
                return None
            control(op)
            return short_answer({"pause": "Paused.", "resume": "Playing again.", "next": "Next one.", "prev": "The one before."}[op])
    name = wants(q)
    return None if name is None else play(name, say)

"""The language you speak to EDITH: the list, what the voice can read aloud, and the line that tells the AI which language to answer in."""
import os
import re

PIPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "piper")

# code, name in English, name in itself, offline voice (Kokoro language, voice) or None when there is no good voice for it
LANGUAGES = [
    ("auto", "Auto-detect", "", None),
    ("en", "English", "English", ("en-us", "af_heart")),
    ("ar", "Arabic", "\u0627\u0644\u0639\u0631\u0628\u064a\u0629", ("piper", "ar_JO-clartts-medium")),
    ("fr", "French", "Fran\u00e7ais", ("piper", "fr_FR-upmc-medium")),
    ("es", "Spanish", "Espa\u00f1ol", ("es", "ef_dora")),
    ("de", "German", "Deutsch", ("piper", "de_DE-thorsten-medium")),
    ("it", "Italian", "Italiano", ("it", "if_sara")),
    ("pt", "Portuguese", "Portugu\u00eas", ("pt-br", "pf_dora")),
    ("hi", "Hindi", "\u0939\u093f\u0928\u094d\u0926\u0940", ("hi", "hf_alpha")),
    ("ur", "Urdu", "\u0627\u0631\u062f\u0648", ("piper", "ur_PK-aegis_female-medium")),
    ("tr", "Turkish", "T\u00fcrk\u00e7e", ("piper", "tr_TR-dfki-medium")),
    ("ru", "Russian", "\u0420\u0443\u0441\u0441\u043a\u0438\u0439", ("piper", "ru_RU-irina-medium")),
    ("zh", "Chinese", "\u4e2d\u6587", ("piper", "zh_CN-huayan-medium")),
    ("ja", "Japanese", "\u65e5\u672c\u8a9e", None),
    ("ko", "Korean", "\ud55c\uad6d\uc5b4", None),
    ("fa", "Persian", "فارسی", None),
    ("bn", "Bengali", "বাংলা", None),
    ("pa", "Punjabi", "ਪੰਜਾਬੀ", None),
    ("ta", "Tamil", "தமிழ்", None),
    ("te", "Telugu", "తెలుగు", None),
    ("mr", "Marathi", "मराठी", None),
    ("gu", "Gujarati", "ગુજરાતી", None),
    ("ml", "Malayalam", "മലയാളം", None),
    ("kn", "Kannada", "ಕನ್ನಡ", None),
    ("ne", "Nepali", "नेपाली", None),
    ("si", "Sinhala", "සිංහල", None),
    ("id", "Indonesian", "Bahasa Indonesia", None),
    ("ms", "Malay", "Bahasa Melayu", None),
    ("tl", "Filipino", "Tagalog", None),
    ("th", "Thai", "ไทย", None),
    ("vi", "Vietnamese", "Tiếng Việt", None),
    ("he", "Hebrew", "עברית", None),
    ("el", "Greek", "Ελληνικά", None),
    ("nl", "Dutch", "Nederlands", None),
    ("pl", "Polish", "Polski", None),
    ("uk", "Ukrainian", "Українська", None),
    ("sv", "Swedish", "Svenska", None),
    ("no", "Norwegian", "Norsk", None),
    ("da", "Danish", "Dansk", None),
    ("fi", "Finnish", "Suomi", None),
    ("cs", "Czech", "Čeština", None),
    ("sk", "Slovak", "Slovenčina", None),
    ("hu", "Hungarian", "Magyar", None),
    ("ro", "Romanian", "Română", None),
    ("bg", "Bulgarian", "Български", None),
    ("sr", "Serbian", "Српски", None),
    ("hr", "Croatian", "Hrvatski", None),
    ("ca", "Catalan", "Català", None),
    ("sw", "Swahili", "Kiswahili", None),
    ("am", "Amharic", "አማርኛ", None),
    ("so", "Somali", "Soomaali", None),
    ("af", "Afrikaans", "Afrikaans", None),
    ("az", "Azerbaijani", "Azərbaycan", None),
    ("kk", "Kazakh", "Қазақ", None),
    ("uz", "Uzbek", "Oʻzbek", None),
]
CODES = [c for c, _n, _o, _v in LANGUAGES]
NOW = ["en"]                                   # the language of the question being answered; set by the bar before it asks


def name(code):
    return next((n for c, n, _o, _v in LANGUAGES if c == code), "English")


def voice(code):
    """(Kokoro language, voice) or ("piper", model) if that voice is on this PC, else None."""
    v = next((v for c, _n, _o, v in LANGUAGES if c == code), None)
    if v and v[0] == "piper" and not os.path.isfile(os.path.join(PIPER, v[1] + ".onnx")):
        return None
    return v


def options():
    """For the settings screen."""
    return [{"code": c, "name": n, "own": o, "voice": c == "auto" or voice(c) is not None} for c, n, o, _v in LANGUAGES]


_ARABIC = re.compile("[\u0600-\u06ff]")
_HINDI = re.compile("[\u0900-\u097f]")
_OTHER = ((_ARABIC, "ar"), (_HINDI, "hi"), (re.compile("[\u0400-\u04ff]"), "ru"), (re.compile("[\u3040-\u30ff]"), "ja"),
          (re.compile("[\uac00-\ud7af]"), "ko"), (re.compile("[\u4e00-\u9fff]"), "zh"),
          (re.compile("[\u0e00-\u0e7f]"), "th"), (re.compile("[\u0590-\u05ff]"), "he"), (re.compile("[\u0370-\u03ff]"), "el"), (re.compile("[\u0980-\u09ff]"), "bn"), (re.compile("[\u0a00-\u0a7f]"), "pa"), (re.compile("[\u0a80-\u0aff]"), "gu"), (re.compile("[\u0b80-\u0bff]"), "ta"), (re.compile("[\u0c00-\u0c7f]"), "te"), (re.compile("[\u0c80-\u0cff]"), "kn"), (re.compile("[\u0d00-\u0d7f]"), "ml"), (re.compile("[\u0d80-\u0dff]"), "si"), (re.compile("[\u1200-\u137f]"), "am"))


def script_of(text):
    """The language a text is visibly written in, when its alphabet gives it away (not Latin letters)."""
    return next((code for rx, code in _OTHER if rx.search(text or "")), None)


_SHARED = {"ar": ("ur", "fa"), "hi": ("mr", "ne"), "ru": ("uk", "bg", "sr", "kk")}     # languages written with the same letters


def current(setting, heard=None, question=""):
    """The language of this question: the one you chose, or on Auto what was heard (or what the typed letters show)."""
    if setting and setting != "auto":
        return setting
    got = script_of(question)
    if got:
        return heard if heard in _SHARED.get(got, ()) else got
    return heard if heard in CODES else "en"


def speakable(code, text):
    """(Kokoro language, voice) to read this text aloud with, or None to stay quiet."""
    v = voice(code)
    seen = script_of(text)
    if not v or (seen and seen != code and code not in _SHARED.get(seen, ())):
        return None
    if not seen and code in ("ar", "ur", "ru", "zh", "hi") and re.search("[A-Za-z]{2}", text):
        return voice("en")                      # an English reply (a timer, a reminder): read it with the English voice
    return v


def reply_rule(code=None):
    code = code or NOW[0]
    if code == "en":
        return ""
    return " The user is speaking %s. Write your answer in %s, unless they ask for another language." % (name(code), name(code))

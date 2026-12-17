"""Is an AI answer written in the language it should be? Checked by alphabet (script).

Free AI models sometimes answer in English, or in the original language, instead of the language asked for.
YText checks the letters of every answer: a Tamil translation must be mostly Tamil letters, AI-mode notes of a
Malayalam video must be mostly Malayalam letters, and so on. Names and technical terms in other scripts are fine;
the answer only has to be mostly (by default half or more) in the right script.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

# script -> Unicode ranges of its letters
SCRIPTS: dict[str, tuple] = {
    "latin": ((0x41, 0x5A), (0x61, 0x7A), (0xC0, 0x24F), (0x1E00, 0x1EFF)),
    "deva": ((0x900, 0x97F), (0xA8E0, 0xA8FF)),
    "beng": ((0x980, 0x9FF),),
    "guru": ((0xA00, 0xA7F),),
    "gujr": ((0xA80, 0xAFF),),
    "orya": ((0xB00, 0xB7F),),
    "taml": ((0xB80, 0xBFF),),
    "telu": ((0xC00, 0xC7F),),
    "knda": ((0xC80, 0xCFF),),
    "mlym": ((0xD00, 0xD7F),),
    "sinh": ((0xD80, 0xDFF),),
    "thai": ((0xE00, 0xE7F),),
    "laoo": ((0xE80, 0xEFF),),
    "mymr": ((0x1000, 0x109F),),
    "geor": ((0x10A0, 0x10FF),),
    "ethi": ((0x1200, 0x139F),),
    "khmr": ((0x1780, 0x17FF),),
    "grek": ((0x370, 0x3FF), (0x1F00, 0x1FFF)),
    "cyrl": ((0x400, 0x52F),),
    "armn": ((0x530, 0x58F),),
    "hebr": ((0x590, 0x5FF),),
    "arab": ((0x600, 0x6FF), (0x750, 0x77F), (0x8A0, 0x8FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)),
    "hani": ((0x4E00, 0x9FFF), (0x3400, 0x4DBF)),
    "kana": ((0x3040, 0x30FF),),
    "hang": ((0xAC00, 0xD7AF), (0x1100, 0x11FF), (0x3130, 0x318F)),
}
# a language counts its usual companion scripts too (Japanese mixes kana and kanji, Korean may use hanja)
ALSO = {"kana": ("hani",), "hang": ("hani",)}

LANGUAGES: dict[str, str] = {
    **dict.fromkeys(["hindi", "marathi", "nepali", "sanskrit", "konkani", "bhojpuri", "maithili", "dogri", "bodo"], "deva"),
    **dict.fromkeys(["bengali", "bangla", "assamese", "manipuri"], "beng"),
    "punjabi": "guru", "gujarati": "gujr", "odia": "orya", "oriya": "orya", "tamil": "taml", "telugu": "telu",
    "kannada": "knda", "malayalam": "mlym", "sinhala": "sinh", "sinhalese": "sinh", "thai": "thai", "lao": "laoo",
    "burmese": "mymr", "myanmar": "mymr", "georgian": "geor", "amharic": "ethi", "tigrinya": "ethi", "khmer": "khmr",
    "greek": "grek", "armenian": "armn", "hebrew": "hebr", "yiddish": "hebr",
    **dict.fromkeys(["russian", "ukrainian", "belarusian", "bulgarian", "kazakh", "kyrgyz", "mongolian", "tajik",
                     "macedonian"], "cyrl"),
    **dict.fromkeys(["arabic", "urdu", "persian", "farsi", "pashto", "sindhi", "kashmiri", "uyghur", "dari"], "arab"),
    **dict.fromkeys(["chinese", "mandarin", "cantonese"], "hani"),
    "japanese": "kana", "korean": "hang",
    **dict.fromkeys(["english", "spanish", "french", "german", "portuguese", "italian", "indonesian", "malay",
                     "vietnamese", "turkish", "dutch", "polish", "swahili", "filipino", "tagalog", "romanian",
                     "czech", "slovak", "swedish", "norwegian", "danish", "finnish", "hungarian", "croatian",
                     "slovenian", "lithuanian", "latvian", "estonian", "catalan", "basque", "galician", "irish",
                     "welsh", "icelandic", "albanian", "azerbaijani", "uzbek", "turkmen", "somali", "hausa",
                     "yoruba", "igbo", "zulu", "xhosa", "afrikaans", "maltese", "javanese", "sundanese", "cebuano",
                     "hawaiian", "maori", "samoan", "esperanto", "latin", "haitian", "kurdish"], "latin"),
}


def script_of(ch: str) -> Optional[str]:
    o = ord(ch)
    for name, ranges in SCRIPTS.items():
        if any(a <= o <= b for a, b in ranges):
            return name
    return None


def _letters(text: str) -> list[str]:
    text = re.sub(r"⟦/?\d*⟧", "", text)
    return [c for c in text if unicodedata.category(c)[0] in "LM"]  # letters and the vowel signs of Indic scripts


def counts(text: str) -> tuple[dict, int]:
    c: dict = {}
    letters = _letters(text)
    for ch in letters:
        s = script_of(ch)
        if s:
            c[s] = c.get(s, 0) + 1
    return c, len(letters)


def dominant(text: str) -> tuple[Optional[str], float]:
    c, n = counts(text)
    if not c or not n:
        return None, 0.0
    s = max(c, key=c.get)
    return s, c[s] / n


def language_script(name: str) -> Optional[str]:
    """'Tamil' -> 'taml', 'Chinese (Simplified)' -> 'hani', 'Brazilian Portuguese' -> 'latin'; unknown -> None."""
    for w in re.findall(r"[a-z]+", (name or "").lower()):
        if w in LANGUAGES:
            return LANGUAGES[w]
    return None


def in_script(text: str, script: str, share: float = 0.5) -> bool:
    c, n = counts(text)
    if n < 20:  # too short to judge
        return True
    good = c.get(script, 0) + sum(c.get(s, 0) for s in ALSO.get(script, ()))
    return good / n >= share


def check_notes(source: str, answer: str) -> bool:
    """AI-mode notes: in the transcript's own language, and not much shorter (a sign of summarising)."""
    script, share = dominant(source)
    if script and share >= 0.6 and not in_script(answer, script):
        return False
    n = len(_letters(source))
    return n < 60 or len(_letters(answer)) >= 0.35 * n  # very short parts: length says nothing


def check_translation(target: str, answer: str, source: str = "") -> bool:
    """Mostly in the target language, and most lines translated (a few leftovers are repaired afterwards)."""
    script = language_script(target)
    if script is not None and not in_script(answer, script):
        return False
    src, share = dominant(source) if source else (None, 0.0)
    if src and share >= 0.6 and src != script and src not in ALSO.get(script or "", ()):
        judged = bad = 0
        for line in answer.splitlines():
            c, n = counts(line)
            if n >= 10:
                judged += 1
                bad += c.get(src, 0) / n > 0.3  # this line is still (half) in the original language
        if judged and bad / judged > 0.3:      # mostly not translated: ask another model
            return False                       # a few leftover lines are repaired afterwards instead
    return True


def leftover_words(answer: str, source: str, target: str) -> list[str]:
    """Words of the answer in the wrong alphabet: still in the original language (a Malayalam word inside a Tamil
    translation) or in some third one (a stray Bengali word). English words in Latin letters are allowed in
    non-Latin languages (technical terms); for a Latin-script target, any non-Latin word counts."""
    script = language_script(target)
    if script is None:
        src, share = dominant(source)
        if not src or share < 0.6:
            return []
        bad = lambda s: s == src  # unknown target: only the original language's letters are leftovers
    else:
        ok = {script, *ALSO.get(script, ()), "latin"}
        bad = lambda s: s not in ok
    words = []
    # split on spaces and punctuation only: Indic vowel signs are part of a word, not separators
    for w in re.split(r"[\s,.;:!?()\[\]{}\"'“”‘’|/\\#*_<>=+-]+", re.sub(r"⟦/?\d*⟧", " ", answer)):
        c, n = counts(w)
        if n < 2 or not c:
            continue
        s = max(c, key=c.get)
        if bad(s) and c[s] >= 2 and w not in words:
            words.append(w)
    return words


INDIC = {"deva": 0x900, "beng": 0x980, "guru": 0xA00, "gujr": 0xA80, "orya": 0xB00, "taml": 0xB80, "telu": 0xC00,
         "knda": 0xC80, "mlym": 0xD00}


def transliterate(word: str, target: str) -> str:
    """Last resort for a word left in another Indian alphabet: write it in the target's alphabet. Indian scripts share
    one layout (the same letter sits at the same place in each block), so the word becomes readable, not foreign."""
    t = INDIC.get(language_script(target) or "")
    if t is None:
        return word
    out = []
    for ch in word:
        s = script_of(ch)
        if s in INDIC and s != language_script(target):
            c = chr(ord(ch) - INDIC[s] + t)
            try:
                unicodedata.name(c)  # does the target alphabet have this letter?
                out.append(c)
            except ValueError:
                continue
        else:
            out.append(ch)
    return "".join(out)


def tidy(text: str) -> str:
    """Remove brackets a model copied from YText's highlight markers (⟦word⟧), keeping real markers (⟦3⟧ ⟦/3⟧)."""
    import re as _re
    return _re.sub(r"⟦(?!/?\d+⟧)([^⟦⟧\n]*)⟧", r"\1", text)

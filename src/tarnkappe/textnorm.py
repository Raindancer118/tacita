"""Normalisierung für tippfehler- und OCR-tolerante Vergleiche."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
# Typische OCR-Verwechslungen. Buchstaben-Terme lesen Ziffern als Buchstaben, Nummern-Terme umgekehrt.
_ALPHA_FOLD = str.maketrans({"0": "o", "1": "l", "|": "l", "5": "s", "!": "l"})
_DIGIT_FOLD = str.maketrans({"o": "0", "d": "0", "q": "0", "i": "1", "l": "1", "z": "2",
                             "s": "5", "g": "6", "b": "8", "t": "7"})
_SUBTOKEN = re.compile(r"[^\W_]+")
_CAMEL = re.compile(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ])")


def plain(s: str) -> str:
    """Kleinschreibung, Umlaute ausgeschrieben, Akzente weg, nur Buchstaben und Ziffern."""
    s = unicodedata.normalize("NFKC", s).casefold().translate(_UMLAUTE)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return "".join(c for c in s if c.isalnum() or c == "|" or c == "!")


def is_numeric(s: str) -> bool:
    p = plain(s)
    digits = sum(c.isdigit() for c in p)
    return bool(p) and digits * 2 >= len(p)


def fold(s: str, numeric: bool) -> str:
    p = plain(s)
    if numeric:
        return p.translate(_DIGIT_FOLD).replace("|", "1").replace("!", "1")
    return p.translate(_ALPHA_FOLD).replace("rn", "m").replace("vv", "w")


def subtokens(token: str) -> list[str]:
    """Zerlegt zusammengeklebte OCR-Tokens: 'HansMüller' -> Hans, Müller; 'Müller,Hans' -> Müller, Hans."""
    parts = []
    for piece in _CAMEL.split(token):
        parts.extend(_SUBTOKEN.findall(piece))
    return parts


def allowed_edits(length: int, numeric: bool) -> int:
    if numeric:
        return 1 if length >= 8 else 0
    if length <= 4:
        return 0
    if length <= 7:
        return 1
    if length <= 12:
        return 2
    return 3


@lru_cache(maxsize=2)
def common_words(english: bool = True) -> frozenset[str]:
    from wordfreq import top_n_list
    de = frozenset(top_n_list("de", 30000))
    return de | frozenset(top_n_list("en", 30000)) if english else de


# Wörter, die zusammen mit einem Eponym einen Krankheits- oder Verfahrensnamen bilden ("Morbus Parkinson")
MEDIZIN_KONTEXT = frozenset({"morbus", "m", "syndrom", "krankheit", "erkrankung", "typ", "zeichen", "test",
                             "score", "skala", "klassifikation", "stadium", "op", "operation", "reflex", "zyste",
                             "thyreoiditis", "lymphom", "sarkom", "zeichen", "manoever", "probe", "z", "n"})


def is_exception(text: str, exceptions: frozenset[str]) -> bool:
    """Steht der Text (oder bestehen alle seine Wörter aus Ausnahmen und Kontextwörtern) auf der Ausnahmeliste?"""
    if plain(text) in exceptions:
        return True
    parts = [plain(p) for p in re.split(r"[\s\-/]+", text) if plain(p)]
    return bool(parts) and any(p in exceptions for p in parts) and all(
        p in exceptions or p in MEDIZIN_KONTEXT for p in parts)

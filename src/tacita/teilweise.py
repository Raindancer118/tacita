"""Nur einen Teil eines Fundes schwärzen: beim Geburtsdatum den Tag (oder Tag und Monat), bei Telefonnummern alles
außer der Vorwahl.

cuts_for liefert je Wort des Fundes, was schwarz wird: None für das ganze Wort, (a, b) für die Zeichen a bis b.
Wörter, die nicht vorkommen, bleiben sichtbar. Der Schnitt nimmt den Trenner (Punkt, Schrägstrich) mit, damit
im Bild kein angeschnittenes Zeichen stehen bleibt."""
from __future__ import annotations

import re

_DATUM = re.compile(r"^(\d{1,2})([./-])(\d{1,2})([./-])(\d{2,4})$")
_TAG = re.compile(r"^\d{1,2}\.?$")
_MONATSNAME = re.compile(r"^(jan|feb|mär|mar|apr|mai|may|jun|jul|aug|sep|okt|oct|nov|dez|dec)", re.I)
_VORWAHL_GETRENNT = re.compile(r"^(\(?0\d{2,5}\)?)([/\-])\d")


def cuts_for(category: str, words: list[str], options: dict) -> dict[int, tuple[int, int] | None]:
    every = {i: None for i in range(len(words))}
    if category == "GEBURTSDATUM" and options.get("geburtsdatum") in ("tag", "tag_monat"):
        return _birthdate(words, options["geburtsdatum"]) or every
    if category == "TELEFON" and options.get("telefon") == "vorwahl":
        return _phone(words) or every
    return every


def _birthdate(words: list[str], mode: str):
    if len(words) == 1:
        m = _DATUM.match(words[0])
        if not m:
            return None
        end = m.end(2) if mode == "tag" else m.end(4)  # Tag samt Trenner, oder Tag und Monat samt Trennern
        return {0: (0, end)}
    # "14. Juni 1957": Tag ist das erste Wort, der Monat das zweite
    if len(words) >= 3 and _TAG.match(words[0]) and (_MONATSNAME.match(words[1]) or _TAG.match(words[1])):
        return {0: None} if mode == "tag" else {0: None, 1: None}
    return None


_BESCHRIFTUNG = re.compile(r"^[A-Za-zÄÖÜäöü.]+:?$")


def _phone(words: list[str]):
    # "Tel.:", "Fax", "Mobil:" vor der Nummer bleiben sichtbar, geprüft wird ab der ersten Ziffer
    skip = 0
    while skip < len(words) - 1 and _BESCHRIFTUNG.match(words[skip]):
        skip += 1
    if skip:
        inner = _phone(words[skip:])
        if inner is None:
            inner = {i: None for i in range(len(words) - skip)}
        return {i + skip: v for i, v in inner.items()}
    if len(words) == 1:
        m = _VORWAHL_GETRENNT.match(words[0])
        return {0: (len(m.group(1)), len(words[0]))} if m else None
    first = words[0]
    if first in ("+49", "0049", "+43", "0043", "+41", "0041") and len(words) >= 3:
        return {i: None for i in range(2, len(words))}  # Länderkennung und Vorwahl bleiben
    if re.fullmatch(r"\(?0\d{2,5}\)?", first):
        return {i: None for i in range(1, len(words))}
    return None


def text_after(word: str, cut: tuple[int, int], placeholder: str) -> str:
    a, b = cut
    # Den Trenner am Schnitt im Text stehen lassen, im Bild ist er nur mit abgedeckt
    while b > a and word[b - 1] in "./-":
        b -= 1
    while a < b and word[a] in "./-":
        a += 1
    return word[:a] + placeholder + word[b:]


# Typische Zeichenbreiten (Anteil eines Gevierts), damit der Schnitt im Bild an der richtigen Stelle sitzt
_BREITE = {".": 0.28, ",": 0.28, "/": 0.28, "-": 0.33, " ": 0.28, ":": 0.28, "(": 0.33, ")": 0.33}


def x_range(word: str, cut: tuple[int, int]) -> tuple[float, float]:
    """Anteil der Wortbreite (0..1), den die Zeichen a..b einnehmen."""
    widths = [_BREITE.get(c, 0.56) for c in word]
    total = sum(widths) or 1.0
    a, b = cut
    return sum(widths[:a]) / total, sum(widths[:b]) / total

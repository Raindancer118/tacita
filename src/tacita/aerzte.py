"""Namen von Ärztinnen und Ärzten erkennen, damit sie auf Wunsch stehen bleiben (Option »aerzte: behalten«).

Als Arzt gilt nur, wer eindeutig so dasteht: mit Doktor- oder Professorentitel, mit Arztrolle (Oberärztin, Hausarzt)
oder hinter »Arzt:«. Wer irgendwo im Bestand als Patient oder Angehöriger vorkommt oder im Profil steht, bleibt
geschwärzt, auch mit Doktortitel. Im Zweifel wird also geschwärzt."""
from __future__ import annotations

import re

from .detect import _NAME, _NAME_VOR_GEBURT, _NAMENSWORT, _PARTIKEL_SET, _RAND, _TITEL, stream_text, trim_entity
from .textnorm import fold

_ROLLE = (r"(?:Haus|Ober|Chef|Assistenz|Stations|Fach|Zahn|Kinder|Not|Augen|Frauen|Haut)?(?:ärztin|arzt|Ärztin|Arzt)|"
          r"OÄ|OA|CA|FA|Physician|Surgeon|Consultant|Attending")
_DOKTOR = r"(?<![\w.])(?:Dr|Dres|DDr|MUDr|Prof|PD)\."
_ARZT = [
    # »Dr. med. Brigitte Hoffmann«, »Prof. Dr. Weber«, »Frau Dr. Hoffmann«
    re.compile(rf"{_DOKTOR}(?:[ \t]*{_TITEL})*[ \t]+{_NAME}"),
    # »Oberärztin Brigitte Hoffmann«
    re.compile(rf"\b(?:{_ROLLE})[ \t]+(?:{_TITEL}[ \t]+)*{_NAME}"),
    # »Arzt: Hoffmann«, »Behandelnde Ärztin: Dr. Hoffmann«
    re.compile(rf"\b(?:Arzt|Ärztin|Behandler(?:in)?|Untersucher(?:in)?|Befunder(?:in)?|Einsender(?:in)?|"
               rf"Überweiser(?:in)?|Physician)\s*:[ \t]*(?:{_TITEL}[ \t]*)*{_NAME}", re.I),
    # »Brigitte Hoffmann, Oberärztin«, »Weber (Chefarzt)«
    re.compile(rf"{_NAME},?[ \t]*\(?(?:{_ROLLE})\b"),
]
_PATIENT = [
    re.compile(rf"\b(?:Patient(?:in)?|Pat\.|Patientenname|Versicherte[r]?|Name|Nachname|Vorname|Name,\s?Vorname|"
               rf"Patient Name)\s*:[ \t]*(?:{_TITEL}[ \t]*)*({_NAMENSWORT}(?:[ \t]+{_NAMENSWORT}){{0,2}}"
               rf"(?:,[ \t]*{_NAMENSWORT}(?:[ \t]+{_NAMENSWORT})?)?)", re.I),
    _NAME_VOR_GEBURT,
    # Anrede ohne Titel, auch im Anschriftenfeld: »Herrn\nHans-Jürgen Behrendt«. »Frau Dr. X« ist eine Ärztin.
    re.compile(rf"\b(?:Herrn?|Frau|Hr\.|Fr\.)[ \t]*\n?(?![ \t]*{_DOKTOR})[ \t]*{_NAME}"),
    re.compile(rf"\b(?:Ehefrau|Ehemann|Ehegattin|Ehegatte|Lebensgefährtin|Lebensgefährte|Tochter|Sohn|Bruder|"
               rf"Schwester|Mutter|Vater|Enkelin|Enkel|Betreuerin|Betreuer)[ \t]+{_NAME}"),
]


def tokens(name: str) -> set[str]:
    """Namensteile eines Fundes, ohne Titel, Anreden, Partikel und Initialen."""
    out = set()
    for part in re.split(r"[\s,]+", trim_entity(name, "PERSON") or ""):
        t = part.strip(".,;:()·\"'„“")
        key = fold(t, False)
        if len(key) >= 2 and not part.endswith(".") and key not in _RAND and key not in _PARTIKEL_SET:
            out.add(key)
    return out


def names(pages) -> tuple[set[str], set[str]]:
    """(Namensteile von Ärzten, Namensteile von Patienten und Angehörigen) aus dem Text eines Dokuments."""
    doctors, patients = set(), set()
    for p in pages:
        for words in p.streams.values():
            text, _ = stream_text(words)
            for rx in _ARZT:
                for m in rx.finditer(text):
                    doctors |= tokens(m.group(1))
            for rx in _PATIENT:
                for m in rx.finditer(text):
                    patients |= tokens(m.group(1))
    return doctors, patients


def is_doctor(text: str, doctors: set[str]) -> bool:
    """Besteht der Personenfund nur aus Namensteilen von Ärzten?"""
    t = tokens(text)
    return bool(t) and t <= doctors

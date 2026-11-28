"""Erkennung auf Wortströmen: Regeln, Hinweiswörter (Herr, Dr., Klinikum ...) und bekannte Begriffe."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .ocr import Word
from .patterns import find_patterns
from .terms import TermMatcher
from .textnorm import fold, is_numeric, plain

# Reihenfolge = Vorrang bei Überschneidungen (kleiner gewinnt)
SOURCE_PRIORITY = {"profil": 0, "begriff": 1, "regel": 2, "gelernt": 3, "hinweiswort": 4, "sprachmodell": 5,
                   "ki": 6, "nachpruefung": 7}


@dataclass(frozen=True)
class Finding:
    page: int
    stream: str
    words: tuple[int, ...]
    category: str
    entity: str
    source: str
    confidence: float
    text: str
    label: str = ""

    def to_list(self):
        return [self.page, self.stream, list(self.words), self.category, self.entity, self.source,
                self.confidence, self.text, self.label]

    @classmethod
    def from_list(cls, v):
        return cls(v[0], v[1], tuple(v[2]), v[3], v[4], v[5], v[6], v[7], v[8])


def stream_text(words: list[Word]) -> tuple[str, list[tuple[int, int]]]:
    parts, offsets, pos, last_line = [], [], 0, None
    for w in words:
        if last_line is not None:
            sep = " " if w.line == last_line else "\n"
            parts.append(sep)
            pos += 1
        offsets.append((pos, pos + len(w.text)))
        parts.append(w.text)
        pos += len(w.text)
        last_line = w.line
    return "".join(parts), offsets


def words_in_span(offsets: list[tuple[int, int]], start: int, end: int) -> tuple[int, ...]:
    return tuple(i for i, (s, e) in enumerate(offsets) if s < end and start < e)


def entity_key(category: str, text: str) -> str:
    return f"{category}:{fold(text, is_numeric(text))}"


def pattern_findings(page: int, stream: str, words: list[Word], text_offsets=None) -> list[Finding]:
    text, offsets = text_offsets or stream_text(words)
    out = []
    for s in find_patterns(text):
        idx = words_in_span(offsets, s.start, s.end)
        if idx:
            value = text[s.start:s.end]
            out.append(Finding(page, stream, idx, s.category, entity_key(s.category, value), "regel", 1.0, value))
    return out


_TITEL = r"(?:(?:Dr|Prof|med|dent|vet|rer|nat|phil|habil|univ|PD|Dipl|MUDr|Doz)\.?(?:-[\wäöü]+\.?)?|h\.\s?c\.)"
_NAMENSWORT = r"(?:[A-ZÄÖÜ][a-zäöüßéèáç]+(?:-[A-ZÄÖÜ][a-zäöüßéèáç]+)?|[A-ZÄÖÜ]\.(?:-[A-ZÄÖÜ]\.)?)"
_PARTIKEL = r"(?:von|van|de|der|zu|von der|van der|ten|vom)"
_NAME = rf"({_NAMENSWORT}(?:[ \t]+(?:{_PARTIKEL}[ \t]+)?{_NAMENSWORT}){{0,2}})"
_ROLLEN = (r"Ehefrau|Ehemann|Ehegattin|Ehegatte|Lebensgefährtin|Lebensgefährte|Tochter|Sohn|Bruder|Schwester|Mutter|"
           r"Vater|Enkelin|Enkel|Betreuerin|Betreuer|Hausärztin|Hausarzt|Oberärztin|Oberarzt|Chefärztin|Chefarzt|"
           r"Assistenzärztin|Assistenzarzt|Stationsärztin|Stationsarzt|Fachärztin|Facharzt|Kollegin|Kollege|"
           r"Pflegerin|Pfleger|Therapeutin|Therapeut|Physiotherapeutin|Physiotherapeut|OA|OÄ|CA|FA|Dr\.|Prof\.")
# Nach einer Anrede darf der Name in der nächsten Zeile stehen (Anschriftenfeld), nach Rollen nicht.
_PERSON_CUE = re.compile(
    rf"\b(?:(?:Herrn?|Frau|Fr\.|Hr\.|z\.\s?Hd\.?)[ \t]*\n?|(?:{_ROLLEN}))[ \t]*(?:{_TITEL}[ \t]+)*{_NAME}")
_LABEL_CUE = re.compile(
    r"(?:Patient(?:in)?|Pat\.|Name|Nachname|Vorname|Name,\s?Vorname|Patientenname|Versicherte[r]?|Empfänger|"
    r"Rechnungsempfänger|Absender|Unterschrift|Arzt|Ärztin|Behandler(?:in)?|Untersucher(?:in)?|Befunder(?:in)?|"
    r"Einsender(?:in)?|Überweiser(?:in)?|Ansprechpartner(?:in)?)\s*:[ \t]*"
    rf"(?:(?:{_TITEL}[ \t]+)*)({_NAMENSWORT}(?:[ \t]+{_NAMENSWORT}){{0,2}}(?:,[ \t]*{_NAMENSWORT}(?:[ \t]+{_NAMENSWORT})?)?)")
_ORG_CUE = re.compile(
    r"\b(?:Klinikum|Kreiskrankenhaus|Krankenhaus|Kliniken|Klinik|Universitätsklinikum|Uniklinik|Praxis|"
    r"Gemeinschaftspraxis|Praxisgemeinschaft|Gemeinschaftslabor|MVZ|Labor|Apotheke|Pflegedienst|Pflegeheim|"
    r"Seniorenheim|Seniorenzentrum|Sanitätshaus|Rehaklinik|Reha-Klinik|Hospiz|Hospital|Diakonie|Stift)"
    r"[ \t]+((?:St\.[ \t]+|Sankt[ \t]+)?[A-ZÄÖÜ][\wäöüß.-]+(?:[ \t]+(?:am|an[ \t]der|im|in|zu|bei)?[ \t]*[A-ZÄÖÜ][\wäöüß-]+){0,2})")
_ORG_COMPOUND = re.compile(r"\b([A-ZÄÖÜ][\wäöüß]+(?:-[A-ZÄÖÜ][\wäöüß]+)*-(?:Krankenhaus|Klinik|Klinikum|Hospital|"
                           r"Stift|Apotheke|Praxis|Kliniken|Heim))\b")
_NOT_A_NAME = {"Tel", "Telefon", "Fax", "Mobil", "Handy", "Mail", "Email", "Seite", "Datum", "Anlage", "Anlagen",
               "Betreff", "Rechnung", "Herr", "Herrn", "Frau", "Doktor", "Professor", "Kollege", "Kollegin", "Patient", "Patientin", "Station", "Zimmer", "Dank",
               "Mit", "Und", "Der", "Die", "Das", "Bitte", "Sehr", "Liebe", "Lieber", "Für", "Zur", "Zum",
               "Innere", "Medizin", "Allgemeinmedizin", "Kardiologie", "Chirurgie", "Radiologie", "Neurologie",
               "Orthopädie", "Urologie", "Gynäkologie", "Dermatologie", "Psychiatrie", "Onkologie", "Labor",
               "Notaufnahme", "Ambulanz", "Abteilung", "Diagnose", "Diagnosen", "Befund", "Therapie", "Klinik"}


def _clean_name(raw: str) -> str:
    words = [w for w in re.split(r"[ \t]+", raw.strip()) if w]
    while words and words[-1].strip(",") in _NOT_A_NAME:
        words.pop()
    while words and words[0].strip(",") in _NOT_A_NAME:
        words.pop(0)
    return " ".join(words).strip(" ,")


def cue_findings(page: int, stream: str, words: list[Word], exceptions: frozenset[str],
                 keep_orgs: bool, text_offsets=None) -> list[Finding]:
    text, offsets = text_offsets or stream_text(words)
    out = []

    def add(category, start, end, value, conf):
        value = value.strip(" ,")
        if not value or plain(value) in exceptions or all(plain(p) in exceptions for p in value.split()):
            return
        idx = words_in_span(offsets, start, start + len(value))
        if idx:
            out.append(Finding(page, stream, idx, category, entity_key(category, value), "hinweiswort", conf,
                               value))

    for rx in (_PERSON_CUE, _LABEL_CUE):
        for m in rx.finditer(text):
            name = _clean_name(m.group(1))
            if name and len(plain(name)) >= 2:
                add("PERSON", text.index(name, m.start(1)), 0, name, 0.9)
    if not keep_orgs:
        for rx in (_ORG_CUE, _ORG_COMPOUND):
            for m in rx.finditer(text):
                value = m.group(1)
                if re.match(_TITEL + r"\s", value) or value.split()[0] in _NOT_A_NAME:
                    continue
                add("ORGANISATION", m.start(1), 0, value, 0.8)
    return out


def term_findings(page: int, stream: str, words: list[Word], matcher: TermMatcher) -> list[Finding]:
    tokens = [w.text for w in words]
    out = []
    for m in matcher.find(tokens):
        t = m.term
        out.append(Finding(page, stream, tuple(range(m.start, m.end)), t.category, t.entity or entity_key(t.category, t.text),
                           t.source, 1.0 if m.distance == 0 else 0.95, " ".join(tokens[m.start:m.end]), t.label))
    return out

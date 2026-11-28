"""Regelbasierte Erkennung strukturierter personenbezogener Daten, Deutsch und Englisch, OCR-tolerant."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    category: str
    confidence: float = 1.0


# Zeichenklassen, die OCR mit Ziffern verwechselt
_D = r"[0-9OoIlSB]"
_MONATE = (r"(?:Jan(?:uar|uary)?|Feb(?:ruar|ruary)?|M[äa]r(?:z|ch)?|Apr(?:il)?|Ma[iy]|Jun[ie]?|Jul[iy]?|"
           r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|O[ck]t(?:ober)?|Nov(?:ember)?|De[cz](?:ember)?)\.?")
_DATUM = (rf"(?:\d{{1,2}}\s?\.\s?\d{{1,2}}\s?\.\s?(?:\d{{4}}|\d{{2}})|\d{{1,2}}/\d{{1,2}}/(?:\d{{4}}|\d{{2}})|"
          rf"\d{{1,2}}\.?\s?{_MONATE}\s\d{{4}}|{_MONATE}\s\d{{1,2}},?\s\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}})")
_STRASSE_DE = (r"(?i:stra?(?:ß|ss)e|str\.|weg|allee|platz|ring|gasse|damm|ufer|chaussee|steig|pfad|stieg|twiete|"
               r"markt|hof|berg|kamp|deich|wall|graben|feld|redder|tor|garten|park|zeile|anger|grund|winkel)")
_STRASSE_EN = r"(?:Street|St\.|Road|Rd\.|Avenue|Ave\.|Lane|Ln\.|Drive|Boulevard|Blvd\.|Way|Court|Ct\.|Place|Square|Terrace|Close|Crescent|Parkway|Highway)"
_WORT = r"[A-ZÄÖÜ][\wäöüß]*"

_KENN_LABEL = (
    r"Versicherten-?\s?(?:nummer|nr\.?)|Vers\.?-?\s?Nr\.?|Mitglieds-?\s?(?:nummer|nr\.?)|Patienten-?\s?(?:nummer|nr\.?|ID)|"
    r"Pat\.?-?\s?(?:Nr|ID)\.?|Fall-?\s?(?:nummer|nr\.?|zahl)|Fallzahl|FN|PIZ|PID|Auftrags-?\s?(?:nummer|nr\.?)|"
    r"Rechnungs?-?\s?(?:nummer|nr\.?)|Re\.?-?\s?Nr\.?|Kunden-?\s?(?:nummer|nr\.?)|Akten-?\s?zeichen|Az\.?|"
    r"Steuer-?\s?ID|Steuer-?\s?(?:nummer|nr\.?)|Identifikationsnummer|Ausweis-?\s?(?:nummer|nr\.?)|"
    r"Renten-?\s?versicherungs-?\s?(?:nummer|nr\.?)|RV-?\s?Nr\.?|Sozialversicherungs-?\s?(?:nummer|nr\.?)|"
    r"SV-?\s?(?:Nr\.?|Nummer)?|Kassen-?\s?nr\.?|Kostenträgerkennung|IK-?\s?(?:Nr\.?|Nummer)?|LANR|BSNR|Arzt-?\s?nr\.?|"
    r"Betriebsstätten-?\s?nr\.?|Beleg-?\s?(?:nummer|nr\.?)|Vorgangs-?\s?(?:nummer|nr\.?)|Kontonummer|Konto-?\s?Nr\.?|"
    r"Einsender-?\s?(?:nummer|nr\.?)|Proben-?\s?(?:nummer|nr\.?)|Labor-?\s?(?:nummer|nr\.?)|Befund-?\s?(?:nummer|nr\.?)|"
    r"Eingangs-?\s?(?:nummer|nr\.?)|Journal-?\s?(?:nummer|nr\.?)|E-?\s?Nr\.?|H-?\s?Nr\.?|Barcode|Unser Zeichen|Ihr Zeichen|"
    r"Medical Record (?:Number|No\.?)|MRN|Patient (?:ID|Identification Number|Number|No\.?)|Case (?:Number|No\.?|ID)|"
    r"Account (?:Number|No\.?)|Insurance (?:Number|No\.?|ID)|Member (?:ID|Number)|Policy (?:Number|No\.?)|"
    r"Invoice (?:Number|No\.?)|Social Security (?:Number|No\.?)|SSN|NHS (?:Number|No\.?)|Reference (?:Number|No\.?)|"
    r"Ref\.?\s?No\.?|ID")
_KENN_WERT = r"((?:[A-Z]{1,3}[-\s]?)?\d[\dA-Z/._-]*(?:[ ]\d[\dA-Z/._-]*)*)"

_RULES: list[tuple[str, re.Pattern, int]] = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}"), 0),
    ("URL", re.compile(r"(?:https?://|www\.)[^\s,;()<>]+[^\s,;()<>.]", re.I), 0),
    ("IBAN", re.compile(rf"\b[A-Z]{{2}}{_D}{{2}}(?:\s?[0-9A-Z]{{4}}){{3,7}}(?:\s?[0-9A-Z]{{1,3}})?\b"), 0),
    ("TELEFON", re.compile(
        r"(?<![\w,.])(?:\+\d{1,3}\s?(?:\(0\)\s?)?\(?\d{1,5}\)?|\(?0\d{2,5}\)?)(?:\s?[/-]\s?|\s)?\d{2,}(?:[\s-]?\d{1,})*"
        r"(?![\w,.])"), 0),
    ("TELEFON", re.compile(r"(?<![\w,./])\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?![\w,])"), 0),
    ("TELEFON", re.compile(r"(?:Tel(?:efon|ephone)?|Phone|Fax|Mobil(?:e|funk)?|Handy|Cell)\.?\s*(?:Nr\.?|No\.?)?\s*[:.]?"
                           r"\s*(\+?[\d(][\d\s()/-]{4,}\d)", re.I), 1),
    ("GEBURTSDATUM", re.compile(
        rf"(?:geb(?:oren|\.)?|Geburtsdatum|Geb\.?-?Datum|Geburtstag|born(?:\s+on)?|date\s+of\s+birth|D\.?O\.?B\.?|"
        rf"birthday|\*)\s*(?:am\s*)?:?\s*({_DATUM})", re.I), 1),
    ("KENNUMMER", re.compile(rf"\b(?:{_KENN_LABEL})\s*[:.#]?\s*{_KENN_WERT}", re.I), 1),
    ("ADRESSE", re.compile(
        rf"\b(?:{_WORT}(?:-{_WORT})*-?{_STRASSE_DE}|(?:Am|An der|Im|In der|Auf dem|Zum|Zur|Unter den|Hinter dem|Alte[rnm]?)"
        rf"\s(?:{_WORT}\s){{0,2}}{_WORT}|{_WORT}\s(?:Straße|Strasse|Str\.|Weg|Allee|Platz|Ring|Gasse|Damm))"
        rf"\s?\d{{1,4}}\s?[a-zA-Z]?\b"), 0),
    ("ADRESSE", re.compile(rf"\b\d{{1,5}}\s(?:[A-Z][a-z]+\s){{1,3}}{_STRASSE_EN}(?!\w)"), 0),
    ("ADRESSE", re.compile(rf"\b(?:[A-Z][a-z]+\s){{1,3}}{_STRASSE_EN}\s\d{{1,5}}\b"), 0),
    ("ADRESSE", re.compile(r"\b(?:(?:D|A|CH|DE|AT)-\d{4,5}|\d{5})\s(?:[A-ZÄÖÜ][\wäöüß.-]+)"
                           r"(?:\s(?:[a-zA-ZÄÖÜäöü][\wäöüß.()-]+))?(?=[\s,]|$)"), 0),
    ("ADRESSE", re.compile(r"\b[A-Z]{2}\s\d{5}(?:-\d{4})?\b"), 0),
    ("ADRESSE", re.compile(r"(?<=[\s,])[A-Z]{1,2}\d[A-Z\d]?\s\d[A-Z]{2}\b"), 0),
    ("DATUM", re.compile(_DATUM), 0),
    ("NUMMER", re.compile(r"(?<![\w.,/-])(?:[A-Z]{1,2}-?)?\d(?:[/._-]?\d){5,}[A-Za-z]?(?:/\d+)?(?!\w|,\d|/[^\d\s])"), 0),
]

# Kennnummern dürfen nicht auf Wörter überlaufen, die nur noch Text sind
_KENN_STOP = re.compile(r"\s(?=[A-Za-zÄÖÜäöü]{2,})")
_TAUSENDER = re.compile(r"\d{1,3}(?:\.\d{3})+")


def find_patterns(text: str) -> list[Span]:
    spans: list[Span] = []
    for category, rx, group in _RULES:
        for m in rx.finditer(text):
            start, end = m.span(group)
            value = text[start:end]
            if category == "KENNUMMER":
                stop = _KENN_STOP.search(text, start, end)
                if stop:
                    end = stop.start()
                while end > start and text[end - 1] in "._-/ ":
                    end -= 1
                value = text[start:end]
                if sum(c.isdigit() for c in value) < 3:
                    continue
            if category == "TELEFON" and not _plausible_phone(value):
                continue
            if category == "NUMMER":
                if not _TAUSENDER.fullmatch(value):
                    spans.append(Span(start, end, "KENNUMMER", 0.9))
                continue
            if category == "ADRESSE" and re.match(r"(?:[A-Z]{1,2}-)?\d", value):
                end = _trim_place(text, start, end)
            spans.append(Span(start, end, category))
    return _dedupe(spans)


def _plausible_phone(s: str) -> bool:
    digits = sum(c.isdigit() for c in s)
    return 6 <= digits <= 16 and not re.fullmatch(r"\d{1,2}[.,]\d+", s.strip())


def _trim_place(text: str, start: int, end: int) -> int:
    # „26122 Oldenburg Tel“ -> nur PLZ + Ort, zweites Wort nur bei Ortszusätzen wie „(Oldb)“, „am Main“
    words = text[start:end].split()
    if len(words) == 3 and not (words[2][0].islower() or words[2].startswith("(")):
        return start + len(" ".join(words[:2]))
    return end


# Kleinere Zahl gewinnt bei Überschneidung. Allgemeine lange Nummern (confidence < 1) kommen zuletzt.
_PRIORITY = {"GEBURTSDATUM": 0, "KENNUMMER": 1, "IBAN": 1, "EMAIL": 1, "URL": 2, "ADRESSE": 3, "TELEFON": 4,
             "DATUM": 5}


def _dedupe(spans: list[Span]) -> list[Span]:
    spans.sort(key=lambda s: (_PRIORITY.get(s.category, 9) + (6 if s.confidence < 1 else 0), -(s.end - s.start)))
    kept: list[Span] = []
    for s in spans:
        if any(s.start < k.end and k.start < s.end for k in kept):
            continue
        kept.append(s)
    return sorted(kept, key=lambda s: s.start)

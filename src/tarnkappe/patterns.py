"""Regelbasierte Erkennung strukturierter personenbezogener Daten (OCR-tolerant)."""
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
_MONATE = r"(?:Jan(?:uar)?|Feb(?:ruar)?|M[äa]r(?:z)?|Apr(?:il)?|Mai|Jun[i]?|Jul[i]?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Okt(?:ober)?|Nov(?:ember)?|Dez(?:ember)?)\.?"
_DATUM = rf"(?:\d{{1,2}}\s?\.\s?\d{{1,2}}\s?\.\s?(?:\d{{4}}|\d{{2}})|\d{{1,2}}\.\s?{_MONATE}\s\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}})"
_STRASSEN_SUFFIX = r"(?:stra(?:ß|ss)e|str\.|weg|allee|platz|ring|gasse|damm|ufer|chaussee|steig|pfad|stieg|twiete|markt|hof|berg|kamp|deich|wall|graben|feld|redder|tor|garten|park)"

_RULES: list[tuple[str, re.Pattern, int]] = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}"), 0),
    ("URL", re.compile(r"(?:https?://|www\.)[^\s,;()<>]+[^\s,;()<>.]", re.I), 0),
    ("IBAN", re.compile(rf"\b[A-Z]{{2}}{_D}{{2}}(?:\s?[0-9A-Z]{{4}}){{3,7}}(?:\s?[0-9A-Z]{{1,3}})?\b"), 0),
    ("TELEFON", re.compile(
        r"(?<![\w,.])(?:\+\d{2,3}\s?(?:\(0\)\s?)?|\(?0)\d{2,5}\)?(?:\s?[/-]\s?|\s)?\d{2,}(?:[\s-]?\d{1,})*(?![\w,.])"), 0),
    ("GEBURTSDATUM", re.compile(
        rf"(?:geb(?:oren|\.)?|Geburtsdatum|Geb\.?-?Datum|Geburtstag|\*)\s*(?:am\s*)?:?\s*({_DATUM})", re.I), 1),
    ("KENNUMMER", re.compile(
        r"(?:Versicherten-?\s?(?:nummer|nr\.?)|Vers\.?-?\s?Nr\.?|Mitglieds-?\s?(?:nummer|nr\.?)|Patienten-?\s?(?:nummer|nr\.?|ID)|"
        r"Pat\.?-?\s?Nr\.?|Fall-?\s?(?:nummer|nr\.?)|Auftrags-?\s?(?:nummer|nr\.?)|Rechnungs?-?\s?(?:nummer|nr\.?)|Re\.?-?\s?Nr\.?|"
        r"Kunden-?\s?(?:nummer|nr\.?)|Akten-?\s?zeichen|Az\.?|Steuer-?\s?ID|Steuer-?\s?(?:nummer|nr\.?)|Identifikationsnummer|"
        r"Ausweis-?\s?(?:nummer|nr\.?)|Renten-?\s?versicherungs-?\s?(?:nummer|nr\.?)|RV-?\s?Nr\.?|Sozialversicherungs-?\s?(?:nummer|nr\.?)|"
        r"Kassen-?\s?nr\.?|Kostenträgerkennung|IK-?\s?(?:Nr\.?|Nummer)?|LANR|BSNR|Arzt-?\s?nr\.?|Betriebsstätten-?\s?nr\.?|"
        r"Beleg-?\s?(?:nummer|nr\.?)|Vorgangs-?\s?(?:nummer|nr\.?)|Kontonummer|Konto-?\s?Nr\.?|Einsender-?\s?(?:nummer|nr\.?)|"
        r"Proben-?\s?(?:nummer|nr\.?)|Labor-?\s?(?:nummer|nr\.?)|Befund-?\s?(?:nummer|nr\.?)|Unser Zeichen|Ihr Zeichen)"
        r"\s*[:.#]?\s*([A-Z0-9][A-Z0-9 /._-]{2,}[A-Z0-9])", re.I), 1),
    ("ADRESSE", re.compile(
        rf"\b(?:[A-ZÄÖÜ][\wäöüß-]*{_STRASSEN_SUFFIX}|(?:Am|An der|Im|In der|Auf dem|Zum|Zur|Unter den|Hinter dem|Alte[rnm]?)\s(?:[A-ZÄÖÜ][\wäöüß-]+\s){{0,2}}[A-ZÄÖÜ][\wäöüß-]+|[A-ZÄÖÜ][\wäöüß-]+\s(?:Straße|Strasse|Str\.|Weg|Allee|Platz|Ring|Gasse|Damm))\s\d{{1,4}}\s?[a-zA-Z]?\b"), 0),
    ("ADRESSE", re.compile(r"\b(?:D-)?\d{5}\s(?:[A-ZÄÖÜ][\wäöüß.-]+)(?:\s(?:[a-zA-ZÄÖÜäöü][\wäöüß.()-]+))?(?=[\s,]|$)"), 0),
    ("DATUM", re.compile(_DATUM), 0),
]

# Kennnummern dürfen nicht auf Wörter überlaufen, die nur noch Text sind
_KENN_STOP = re.compile(r"\s(?=[A-Za-zÄÖÜäöü]{3,})")


def find_patterns(text: str) -> list[Span]:
    spans: list[Span] = []
    for category, rx, group in _RULES:
        for m in rx.finditer(text):
            start, end = m.span(group)
            if category == "KENNUMMER":
                stop = _KENN_STOP.search(text, start, end)
                if stop:
                    end = stop.start()
                if not any(c.isdigit() for c in text[start:end]):
                    continue
            if category == "TELEFON" and not _plausible_phone(text[start:end]):
                continue
            if category == "ADRESSE" and text[start:end].split()[0][:1].isdigit():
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


_PRIORITY = {"GEBURTSDATUM": 0, "KENNUMMER": 1, "IBAN": 1, "EMAIL": 1, "URL": 2, "ADRESSE": 3, "TELEFON": 4, "DATUM": 5}


def _dedupe(spans: list[Span]) -> list[Span]:
    spans.sort(key=lambda s: (_PRIORITY.get(s.category, 9), -(s.end - s.start)))
    kept: list[Span] = []
    for s in spans:
        if any(s.start < k.end and k.start < s.end for k in kept):
            continue
        kept.append(s)
    return sorted(kept, key=lambda s: s.start)

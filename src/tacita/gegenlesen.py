"""Gegenlesen: ein Sprachmodell prüft zweifelhafte KI-Funde im Satzzusammenhang.

Nur Vermutungen der KI-Modelle werden geprüft, kurze Funde zu Personen, Einrichtungen und Orten. Was feste Regeln,
eigene Begriffe, das Profil oder die Liste seltener Erkrankungen schwärzen, fragt niemand. Sagt das Modell klar
»nein«, bleibt die Stelle sichtbar und wird als Rückfrage gesammelt. Jede andere Antwort lässt sie geschwärzt.

Eine Frage mit einem Satz Kontext kostet auch auf der CPU nur Sekunden, ganze Briefe dagegen Minuten."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Callable

from .detect import Finding
from .textnorm import fold

KATEGORIEN = {"PERSON", "ORGANISATION", "ORT"}
MODELL_QUELLEN = {"ki", "deid", "sprachmodell"}
# Kopien eines Funds innerhalb des Dokuments oder über das Lernen: fallen mit dem Fund
FOLGE_QUELLEN = {"dokument", "gelernt"}
MAX_WOERTER = 3

FRAGE = """Du prüfst Schwärzungen in einem deutschen medizinischen Dokument. Geschwärzt werden nur Angaben, die einen \
Menschen oder eine Einrichtung identifizieren: Namen von Personen, Kliniken, Praxen und Firmen, Orte und Adressen. \
Nicht geschwärzt werden medizinische Begriffe, Diagnosen, Fachgebiete, Berufs- und Funktionsbezeichnungen, \
Medikamente und allgemeine Wörter.

Ausschnitt: {context}

Ist »{term}« in diesem Ausschnitt ein Name oder eine identifizierende Angabe? Antworte nur mit ja oder nein."""


def candidates(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.source in MODELL_QUELLEN and f.category in KATEGORIEN
            and 0 < len(f.text.split()) <= MAX_WOERTER]


def question(term: str, context: str) -> str:
    return FRAGE.format(term=term, context=context)


def parse_answer(text: str) -> bool | None:
    """True: identifiziert (schwärzen), False: frei, None: unklar (schwärzen)."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip().lower()
    m = re.match(r"[\W_]*(\w+)", text)
    if not m:
        return None
    return {"ja": True, "yes": True, "nein": False, "no": False}.get(m.group(1))


def review(findings: dict[str, list[Finding]], context_for: Callable[[str, Finding], str],
           ask: Callable[[str], str], cache_dir: Path, check: Callable[[], None] = lambda: None,
           progress: Callable[[int, int, str], None] = lambda done, total, rel: None,
           ) -> tuple[dict[str, list[Finding]], dict[str, list[tuple[Finding, str]]]]:
    """Gibt die Funde ohne freigegebene Stellen zurück und je Dokument, was mit welchem Kontext frei wurde."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    memo: dict[str, bool | None] = {}
    out: dict[str, list[Finding]] = {}
    freed: dict[str, list[tuple[Finding, str]]] = {}
    todo = [rel for rel, fl in findings.items() if candidates(fl)]
    for rel, flist in findings.items():
        cands = candidates(flist)
        if not cands:
            out[rel] = flist
            continue
        free_keys: set[str] = set()
        for c in cands:
            key = fold(c.text, False)
            if key in free_keys:
                continue
            check()
            context = context_for(rel, c)
            h = hashlib.sha256(f"{c.text}\n{context}".encode()).hexdigest()[:32]
            if h not in memo:
                cached = cache_dir / f"{h}.txt"
                if cached.exists():
                    answer = cached.read_text(encoding="utf-8")
                else:
                    try:
                        answer = ask(question(c.text, context))
                    except Exception:  # Modell weg oder Zeitüberschreitung: geschwärzt lassen, nichts merken
                        memo[h] = None
                        continue
                    cached.write_text(answer, encoding="utf-8")
                memo[h] = parse_answer(answer)
            if memo[h] is False:
                free_keys.add(key)
                freed.setdefault(rel, []).append((c, context))
        out[rel] = [f for f in flist if not (f.source in MODELL_QUELLEN | FOLGE_QUELLEN
                                              and fold(f.text, False) in free_keys)]
        progress(todo.index(rel) + 1, len(todo), rel)
    return out, freed

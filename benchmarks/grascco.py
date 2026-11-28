"""Misst die Erkennung an MultiGraSCCo (synthetische Arztbriefe mit annotierten Personendaten, CC BY 4.0).

Quelle: Modersohn et al., MultiGraSCCo, https://zenodo.org/records/18847836

    python benchmarks/grascco.py <MultiGraSCCo_annotations.zip> --sprache German [--scan] [--ki] [--limit 20]

Jeder Brief wird als PDF (bzw. als Bild-Scan ohne Textebene) erzeugt, durch Tacita geschickt, und die
Textausgabe wird gegen die Annotationen geprüft. Ein Fund gilt als durchgerutscht, wenn eines seiner
Wörter noch in der Ausgabe steht.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import textwrap
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf

from tacita.config import init_workspace
from tacita.pipeline import run

MUSS = {"NAME_PATIENT", "NAME_DOCTOR", "NAME_RELATIVE", "NAME_EXT", "NAME_USERNAME", "LOCATION_STREET",
        "LOCATION_ZIP", "LOCATION_CITY", "LOCATION_HOSPITAL", "LOCATION_ORGANIZATION", "ID", "CONTACT_PHONE",
        "CONTACT_FAX", "CONTACT_EMAIL"}
# Gattungswörter in Kliniknamen, die stehen bleiben dürfen ("Klinikum [ORGANISATION_1]")
ERLAUBT = {"klinik", "klinikum", "krankenhaus", "hospital", "medical", "center", "centre", "university",
           "universität", "universitätsklinikum", "akademisches", "lehrkrankenhaus", "der", "die", "das", "of",
           "the", "and", "und", "st", "des", "dem", "im", "at", "in", "unit", "station", "abteilung", "department", "or", "oder", "für", "for",
           "praxis", "state", "zentrum", "general", "or"}


# Gattungswörter in Klinik- und Abteilungsnamen identifizieren niemanden
GATTUNG = re.compile(r"(?:krankenhaus|krankenhauses|klinik|kliniken|klinikum|zentrum|chirurgie|medizin|logie|"
                     r"einheit|station|ambulanz|abteilung|hospital|center|centre|unit|iatrie)$")


def tokens(text: str) -> list[str]:
    return [t.casefold() for t in re.findall(r"[\wäöüÄÖÜß]+", text) if len(t) >= 2]


def make_pdf(text: str, path: Path, scan: bool):
    text = text.replace("﻿", "").replace("\t", "    ")
    doc = pymupdf.open()
    lines = [part for line in text.splitlines() for part in (textwrap.wrap(line, 90) or [""])]
    for start in range(0, len(lines), 48):
        page = doc.new_page(width=595, height=842)
        for i, line in enumerate(lines[start:start + 48]):
            page.insert_text((40, 50 + i * 16), line, fontsize=10, fontname="helv")
    if scan:
        out = pymupdf.open()
        for page in doc:
            pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
            p = out.new_page(width=page.rect.width, height=page.rect.height)
            p.insert_image(p.rect, pixmap=pix)
        doc = out
    doc.save(path)


def is_birthdate(doc_text: str, e: dict) -> bool:
    if not re.search(r"\d[./]\d|\d{4}-\d|[A-Za-z]{3,}\.? \d", e["text"]):
        return False  # nur vollständige Daten, kein nacktes Jahr
    before = doc_text[max(0, e["start"] - 20):e["start"]].lower()
    return bool(re.search(r"(\*|geb\.?|geboren|born|birth|dob)(\s*am)?\s*:?\s*(on\s*)?$", before))


def leaked(entity: str, out_counts: Counter, allowed: Counter, out_digit_lines: list[str]) -> list[str]:
    """Ein Wort ist durchgerutscht, wenn es öfter in der Ausgabe steht, als es im Original außerhalb von
    Personendaten vorkommt ("Alzheimer" als Patientin vs. "Morbus Alzheimer"). Zahlen zählen als
    zusammenhängende Ziffernfolge, sonst wäre jede '15' ein Leck."""
    words = [t for t in tokens(entity) if t not in ERLAUBT and not t.isdigit() and not GATTUNG.search(t)]
    hits = [w for w in words if len(w) >= 3 and out_counts.get(w, 0) > allowed.get(w, 0)]
    digits = re.sub(r"\D", "", entity)
    if len(digits) >= 4 and any(digits in line for line in out_digit_lines):
        hits.append(digits)
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zip")
    ap.add_argument("--sprache", default="German")
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--ki", action="store_true")
    ap.add_argument("--modell", default="urchade/gliner_multi_pii-v1")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--details", action="store_true")
    ap.add_argument("--ordner", help="Arbeitsordner behalten statt temporär")
    a = ap.parse_args()

    data = json.loads(zipfile.ZipFile(a.zip).read(f"MultiGraSCCo/{a.sprache}_PHI.json"))
    if a.limit:
        data = data[:a.limit]
    tmp = Path(a.ordner) if a.ordner else Path(tempfile.mkdtemp(prefix="grascco-"))
    try:
        ws = init_workspace(tmp / "ws", windows=False)
        (ws / "einstellungen.yaml").write_text(
            f"optionen:\n  ki_erkennung: {str(a.ki).lower()}\n  ki_modell: {a.modell}\n  prozesse: 0\n",
            encoding="utf-8")
        for i, d in enumerate(data):
            make_pdf(d["text"], ws / "Eingang" / f"brief_{i:03d}.pdf", a.scan)
        t0 = time.time()
        run(ws)
        dauer = time.time() - t0

        found, total = Counter(), Counter()
        over_kept, over_total = 0, 0
        dirty_docs = set()
        leaks = defaultdict(list)
        for i, d in enumerate(data):
            out = (ws / "Ausgang" / f"brief_{i:03d}.txt").read_text(encoding="utf-8")
            out_counts = Counter(tokens(out))
            out_digit_lines = [re.sub(r"\D", "", ln) for ln in out.splitlines()]
            all_spans = [(e["start"], e["end"]) for e in d["entities"]]
            allowed = Counter(m.group().casefold() for m in re.finditer(r"[\wäöüÄÖÜß]+", d["text"])
                              if not any(s <= m.start() < e for s, e in all_spans))
            phi_spans = []
            for e in d["entities"]:
                typ = e["type"]
                if typ == "DATE":
                    if not is_birthdate(d["text"], e):
                        continue
                    typ = "DATE_BIRTH"
                elif typ not in MUSS:
                    continue
                phi_spans.append((e["start"], e["end"]))
                if not [t for t in tokens(e["text"]) if t not in ERLAUBT]:
                    continue
                total[typ] += 1
                if leaked(e["text"], out_counts, allowed, out_digit_lines):
                    leaks[typ].append(f"{e['text']!r} in brief_{i:03d}")
                    dirty_docs.add(i)
                else:
                    found[typ] += 1
            # Überschwärzung: normale Wörter des Originals, die in der Ausgabe fehlen
            src_tokens = Counter()
            for m in re.finditer(r"[\wäöüÄÖÜß]+", d["text"]):
                if len(m.group()) >= 3 and not any(s <= m.start() < e for s, e in phi_spans):
                    src_tokens[m.group().casefold()] += 1
            out_counter = Counter(tokens(out))
            for t, n in src_tokens.items():
                over_total += n
                over_kept += min(n, out_counter.get(t, 0))

        print(f"\n{a.sprache}, {'Scan' if a.scan else 'digital'}, KI {a.modell if a.ki else 'aus'}, "
              f"{len(data)} Briefe in {dauer:.0f} s")
        print(f"{'Kategorie':<24}{'erkannt':>10}{'gesamt':>8}{'Quote':>8}")
        for typ in sorted(total, key=lambda t: -total[t]):
            print(f"{typ:<24}{found[typ]:>10}{total[typ]:>8}{found[typ] / total[typ]:>8.1%}")
        all_f, all_t = sum(found.values()), sum(total.values())
        print(f"{'GESAMT':<24}{all_f:>10}{all_t:>8}{all_f / all_t:>8.1%}")
        print(f"Fehlerfreie Dokumente: {1 - len(dirty_docs) / len(data):.1%} ({len(data) - len(dirty_docs)} von {len(data)})")
        print(f"Normale Wörter erhalten: {over_kept / over_total:.1%} ({over_total - over_kept} von {over_total} fehlen)")
        if a.details:
            for typ, items in leaks.items():
                print(f"\n{typ}:")
                for it in items[:40]:
                    print("   ", it)
    finally:
        if not a.ordner:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()

"""Misst die Erkennung an annotierten Datensätzen.

    python benchmarks/messen.py grascco <MultiGraSCCo_annotations.zip> --sprache German [--scan] [--ki]
    python benchmarks/messen.py sparcling <dataset.jsonl> --split test [--limit 100] [--ki]

Datensätze (beide offen lizenziert, synthetisch):
- MultiGraSCCo, Modersohn et al., CC BY 4.0, https://zenodo.org/records/18847836 (an diesen 63 Briefen wurde getunt)
- SPARCLING-DE, Apache 2.0, https://huggingface.co/datasets/Matt00n/SPARCLING-DE (Train zum Verbessern, Test nur
  zum Messen)

Jeder Brief wird als PDF (oder Bild-Scan) erzeugt und durch Tacita geschickt. Ein Fund ist durchgerutscht, wenn eines
seiner Wörter öfter in der Ausgabe steht, als es im Original außerhalb von Personendaten vorkommt. Ein Dokument ist
fehlerfrei, wenn keine direkte Angabe (Name, Kennung, Kontakt, Straße, Geburtsdatum) durchrutscht.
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

DIREKT = {
    # GraSCCo
    "NAME_PATIENT", "NAME_DOCTOR", "NAME_RELATIVE", "NAME_EXT", "NAME_USERNAME", "LOCATION_STREET", "ID",
    "CONTACT_PHONE", "CONTACT_FAX", "CONTACT_EMAIL", "DATE_BIRTH",
    # SPARCLING
    "PATIENT_NAME", "RELATIVE_NAME", "STAFF_NAME", "OTHER_PERSON_NAME", "ADDRESS", "PHONE", "FAX", "EMAIL", "URL",
    "ID_INSURANCE", "ID_CASE", "ID_PATIENT", "ID_OTHER",
}
QUASI = {"LOCATION_ZIP", "LOCATION_CITY", "LOCATION_HOSPITAL", "LOCATION_ORGANIZATION", "ZIP", "CITY", "INSTITUTION"}
NAMEN = {"NAME_PATIENT", "NAME_DOCTOR", "NAME_RELATIVE", "NAME_EXT", "PATIENT_NAME", "RELATIVE_NAME", "STAFF_NAME",
         "OTHER_PERSON_NAME"}
ERLAUBT = {"klinik", "klinikum", "krankenhaus", "hospital", "medical", "center", "centre", "university",
           "universität", "universitätsklinikum", "akademisches", "lehrkrankenhaus", "der", "die", "das", "of",
           "the", "and", "und", "st", "des", "dem", "im", "at", "in", "unit", "station", "abteilung", "department",
           "or", "oder", "für", "for", "praxis", "state", "zentrum", "general", "dr", "med", "prof", "herr", "frau"}
GATTUNG = re.compile(r"(?:krankenhaus|krankenhauses|klinik|kliniken|klinikum|zentrum|chirurgie|medizin|logie|"
                     r"einheit|station|ambulanz|abteilung|hospital|center|centre|unit|iatrie|praxis|"
                     r"gemeinschaftspraxis|kliniken)$")


ORGS = {"INSTITUTION", "LOCATION_HOSPITAL", "LOCATION_ORGANIZATION"}


def common_de() -> frozenset[str]:
    from tacita.textnorm import common_words
    return common_words(False)


def tokens(text: str) -> list[str]:
    return [t.casefold() for t in re.findall(r"[\wäöüÄÖÜß]+", text) if len(t) >= 2]


def load_grascco(path: str, sprache: str) -> list[dict]:
    data = json.loads(zipfile.ZipFile(path).read(f"MultiGraSCCo/{sprache}_PHI.json"))
    docs = []
    for d in data:
        ents = []
        for e in d["entities"]:
            typ = e["type"]
            if typ == "DATE":
                before = d["text"][max(0, e["start"] - 20):e["start"]].lower()
                full = re.search(r"\d[./]\d|\d{4}-\d|[A-Za-z]{3,}\.? \d", e["text"])
                if not (full and re.search(r"(\*|geb\.?|geboren|born|birth|dob)(\s*am)?\s*:?\s*(on\s*)?$", before)):
                    continue
                typ = "DATE_BIRTH"
            ents.append({"start": e["start"], "end": e["end"], "text": e["text"], "type": typ})
        docs.append({"text": d["text"], "entities": ents, "negatives": []})
    return docs


def load_sparcling(path: str, split: str) -> list[dict]:
    docs = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if split != "alle" and r["metadata"]["splits"]["by_domain"] != split:
            continue
        t = r["text"]
        docs.append({
            "text": t,
            "entities": [{"start": s["start"], "end": s["end"], "text": t[s["start"]:s["end"]], "type": s["label"]}
                         for s in r["spans"]],
            "negatives": [{"text": t[n["start"]:n["end"]], "type": n["label"]} for n in r["negatives"]],
        })
    return docs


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


def leaked(e: dict, out_counts: Counter, allowed: Counter, out_digit_lines: list[str]) -> list[str]:
    """Wörter zählen einzeln, Zahlen als zusammenhängende Ziffernfolge (sonst wäre jede '15' ein Leck)."""
    min_len = 2 if e["type"] in NAMEN else 3
    words = [t for t in tokens(e["text"]) if t not in ERLAUBT and not t.isdigit() and not GATTUNG.search(t)]
    if e["type"] in ORGS:  # "Internistische", "operative": beschreibende Wörter in Kliniknamen identifizieren nicht
        words = [t for t in words if t not in common_de()]
    hits = [w for w in words if len(w) >= min_len and out_counts.get(w, 0) > allowed.get(w, 0)]
    digits = re.sub(r"\D", "", e["text"])
    if len(digits) >= 4 and any(digits in line for line in out_digit_lines):
        hits.append(digits)
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("datensatz", choices=["grascco", "sparcling"])
    ap.add_argument("pfad")
    ap.add_argument("--sprache", default="German")
    ap.add_argument("--split", default="train", help="SPARCLING: train, test oder alle")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--ki", action="store_true")
    ap.add_argument("--modell", default="urchade/gliner_multi_pii-v1")
    ap.add_argument("--sprachmodell", help="Stufe des eingebauten Sprachmodells, z. B. qwen3-4b")
    ap.add_argument("--details", action="store_true")
    ap.add_argument("--ordner", help="Arbeitsordner behalten statt temporär")
    ap.add_argument("--json", help="Ergebnis zusätzlich als JSON schreiben")
    a = ap.parse_args()

    data = load_grascco(a.pfad, a.sprache) if a.datensatz == "grascco" else load_sparcling(a.pfad, a.split)
    if a.limit:
        data = data[:a.limit]
    tmp = Path(a.ordner) if a.ordner else Path(tempfile.mkdtemp(prefix="messen-"))
    try:
        ws = init_workspace(tmp / "ws")
        (ws / "einstellungen.yaml").write_text(
            f"optionen:\n  ki_erkennung: {str(a.ki).lower()}\n  ki_modell: {a.modell}\n  prozesse: 0\n"
            + (f"  sprachmodell:\n    aktiv: true\n    quelle: tacita\n    stufe: {a.sprachmodell}\n"
               if a.sprachmodell else ""), encoding="utf-8")
        for i, d in enumerate(data):
            make_pdf(d["text"], ws / "Eingang" / f"brief_{i:03d}.pdf", a.scan)
        t0 = time.time()
        run(ws)
        dauer = time.time() - t0

        found, total = Counter(), Counter()
        dirty_direct, dirty_any = set(), set()
        over_kept = over_total = 0
        neg_kept = neg_total = 0
        leaks = defaultdict(list)
        for i, d in enumerate(data):
            out = (ws / "Ausgang" / f"brief_{i:03d}.txt").read_text(encoding="utf-8")
            out_counts = Counter(tokens(out))
            out_digit_lines = [re.sub(r"\D", "", ln) for ln in out.splitlines()]
            spans = [(e["start"], e["end"]) for e in d["entities"]]
            allowed = Counter(m.group().casefold() for m in re.finditer(r"[\wäöüÄÖÜß]+", d["text"])
                              if not any(s <= m.start() < e for s, e in spans))
            for e in d["entities"]:
                if e["type"] not in DIREKT | QUASI:
                    continue
                if not [t for t in tokens(e["text"]) if t not in ERLAUBT]:
                    continue
                total[e["type"]] += 1
                if leaked(e, out_counts, allowed, out_digit_lines):
                    leaks[e["type"]].append(f"{e['text']!r} in brief_{i:03d}")
                    dirty_any.add(i)
                    if e["type"] in DIREKT:
                        dirty_direct.add(i)
                else:
                    found[e["type"]] += 1
            src = Counter(m.group().casefold() for m in re.finditer(r"[\wäöüÄÖÜß]+", d["text"])
                          if len(m.group()) >= 3 and not any(s <= m.start() < e for s, e in spans))
            for t, n in src.items():
                over_total += n
                over_kept += min(n, out_counts.get(t, 0))
            for n in d["negatives"]:
                words = [t for t in tokens(n["text"]) if len(t) >= 3]
                if words:
                    neg_total += 1
                    neg_kept += all(out_counts.get(w, 0) > 0 for w in words)

        n = len(data)
        res = {
            "datensatz": a.datensatz, "split": a.split, "briefe": n, "sekunden": round(dauer),
            "recall": sum(found.values()) / max(1, sum(total.values())),
            "fehlerfrei_direkt": 1 - len(dirty_direct) / n, "fehlerfrei_alles": 1 - len(dirty_any) / n,
            "woerter_erhalten": over_kept / max(1, over_total),
            "fallen_erhalten": neg_kept / neg_total if neg_total else None,
            "je_typ": {t: [found[t], total[t]] for t in total},
        }
        print(f"\n{a.datensatz} {a.split if a.datensatz == 'sparcling' else a.sprache}, "
              f"{'Scan' if a.scan else 'digital'}, KI {a.modell if a.ki else 'aus'}, "
              f"Sprachmodell {a.sprachmodell or 'aus'}, {n} Briefe in {dauer:.0f} s")
        print(f"{'Kategorie':<24}{'erkannt':>10}{'gesamt':>8}{'Quote':>8}")
        for typ in sorted(total, key=lambda t: -total[t]):
            print(f"{typ:<24}{found[typ]:>10}{total[typ]:>8}{found[typ] / total[typ]:>8.1%}")
        print(f"{'GESAMT':<24}{sum(found.values()):>10}{sum(total.values()):>8}{res['recall']:>8.1%}")
        print(f"Fehlerfreie Dokumente (direkte Angaben): {res['fehlerfrei_direkt']:.1%}")
        print(f"Fehlerfreie Dokumente (alles inkl. Ort/Klinik): {res['fehlerfrei_alles']:.1%}")
        print(f"Normale Wörter erhalten: {res['woerter_erhalten']:.1%}")
        if res["fallen_erhalten"] is not None:
            print(f"Fallen (Eponyme, Ähnliches) korrekt stehen gelassen: {res['fallen_erhalten']:.1%}")
        if a.details:
            for typ, items in leaks.items():
                print(f"\n{typ}:")
                for it in items[:40]:
                    print("   ", it)
        if a.json:
            Path(a.json).write_text(json.dumps({**res, "leaks": leaks}, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    finally:
        if not a.ordner:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()

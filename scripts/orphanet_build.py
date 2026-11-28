"""Baut src/tarnkappe/data/seltene_erkrankungen.tsv aus Orphadata (CC BY 4.0, https://www.orphadata.com).

    python scripts/orphanet_build.py <ordner mit de_product1.xml, en_product1.xml, en_product9_prev.xml>

Spalten: orphacode, seltenheit (1 = <1/1 Mio. oder Einzelfälle, 2 = 1-9/1 Mio., 3 = 1-9/100.000), art (name|icd10), wert
"""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

KLASSEN = {"<1 / 1 000 000": 1, "1-9 / 1 000 000": 2, "1-9 / 100 000": 3, "1-5 / 10 000": 4, "6-9 / 10 000": 5,
           ">1 / 1000": 6}
REGIONEN = {"Worldwide", "Europe", "Germany", "Austria", "Switzerland"}
ZIEL = Path(__file__).resolve().parents[1] / "src" / "tarnkappe" / "data" / "seltene_erkrankungen.tsv"


def disorders(path: Path):
    for _, el in ET.iterparse(path, events=("end",)):
        if el.tag == "Disorder" and el.find("OrphaCode") is not None:
            yield el
            el.clear()


def prevalence(path: Path) -> dict[str, int]:
    rank: dict[str, int] = {}
    for d in disorders(path):
        code = d.findtext("OrphaCode")
        classes, cases = [], False
        for p in d.iter("Prevalence"):
            typ = p.findtext("PrevalenceType/Name") or ""
            region = p.findtext("PrevalenceGeographic/Name") or ""
            klasse = p.findtext("PrevalenceClass/Name") or ""
            if typ == "Cases/families":
                cases = True
            elif klasse in KLASSEN and region in REGIONEN:
                classes.append(KLASSEN[klasse])
        if classes:
            # die häufigste belastbare Angabe zählt, damit nichts fälschlich als "sehr selten" gilt
            rank[code] = max(classes)
        elif cases:
            rank[code] = 1
    return rank


def main(src: Path):
    rank = prevalence(src / "en_product9_prev.xml")
    names: dict[str, set[str]] = defaultdict(set)
    icd_exact: dict[str, set[str]] = defaultdict(set)
    icd_users: dict[str, set[str]] = defaultdict(set)
    for fname in ("de_product1.xml", "en_product1.xml"):
        for d in disorders(src / fname):
            code = d.findtext("OrphaCode")
            if code not in rank or rank[code] > 3:
                for ref in d.iter("ExternalReference"):
                    if ref.findtext("Source") == "ICD-10":
                        icd_users[ref.findtext("Reference")].add(code)
                continue
            names[code].add(d.findtext("Name").strip())
            for syn in d.iter("Synonym"):
                if syn.text:
                    names[code].add(syn.text.strip())
            for ref in d.iter("ExternalReference"):
                if ref.findtext("Source") != "ICD-10":
                    continue
                icd = ref.findtext("Reference")
                icd_users[icd].add(code)
                relation = ref.findtext("DisorderMappingRelation/Name") or ""
                if relation.startswith("E "):
                    icd_exact[code].add(icd)
    rows = []
    for code, ns in names.items():
        for n in sorted(ns):
            rows.append((code, rank[code], "name", n))
        for icd in sorted(icd_exact.get(code, ())):
            if icd_users[icd] == {code}:  # nur Codes, die eindeutig auf diese eine Erkrankung zeigen
                rows.append((code, rank[code], "icd10", icd))
    ZIEL.parent.mkdir(parents=True, exist_ok=True)
    with ZIEL.open("w", encoding="utf-8") as f:
        f.write("# Quelle: Orphanet/Orphadata (www.orphadata.com), Lizenz CC BY 4.0. Gefiltert auf Prävalenz "
                "<= 1-9/100.000 oder Einzelfälle.\n")
        for r in sorted(rows, key=lambda r: (int(r[0]), r[2], r[3])):
            f.write("\t".join(str(x) for x in r) + "\n")
    by_rank = defaultdict(int)
    for code in names:
        by_rank[rank[code]] += 1
    print(f"{len(names)} Erkrankungen ({dict(sorted(by_rank.items()))}), {len(rows)} Zeilen -> {ZIEL}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

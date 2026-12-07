"""Seltene Erkrankungen (Orphanet) als Identifikationsmerkmal.

Eine Diagnose, die nur eine Handvoll Menschen im Land haben, macht einen Brief auch ohne Namen zuordenbar.
Solche Erkrankungen werden durch einen festen Platzhalter je Erkrankung ersetzt ([SELTENE_ERKRANKUNG_1])."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from rapidfuzz.distance import Levenshtein

from .textnorm import allowed_edits, common_words, fold, subtokens

STUFEN = {"sehr_selten": 2, "selten": 3}
_ICD = re.compile(r"(?<![\w.])([A-Z]\d{2}(?:\.\d{1,2})?)[+*!†GVAZLRB]?(?![\w.]?\d)")
_MAX_TOKENS = 14
# Ein Orphanet-Name zählt nur, wenn er nach Krankheit klingt. Synonyme wie "Christian" oder "retroperitoneal"
# würden sonst Vornamen und Lagebezeichnungen schwärzen.
_KRANKHEITSENDUNG = re.compile(
    r"(?:itis|om|ome|oma|omas|omatose|omatosis|ose|osis|ie|ia|ämie|emia|pathie|pathy|plasie|plasia|trophie|trophy|"
    r"syndrom|syndrome|krankheit|erkrankung|disease|disorder|defizienz|deficiency|mangel|defekt|defect|ismus|ism|"
    r"iasis|urie|uria|ämie|ase)$", re.I)
_GENERISCH = frozenset({"morbus", "syndrom", "syndrome", "disease", "krankheit", "erkrankung", "typ", "type",
                        "of", "the", "and", "und", "mit", "with", "der", "des", "die"})


@dataclass(frozen=True)
class RareHit:
    start: int  # Token-Index
    end: int
    code: str
    text: str


class RareMatcher:
    def __init__(self, max_rank: int, exceptions: frozenset[str] = frozenset()):
        self.exceptions = exceptions
        self.exact: dict[str, str] = {}
        self.fuzzy: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
        self.abbrev: dict[str, str] = {}
        self.icd: dict[str, str] = {}
        common = common_words(True)
        rows = list(_rows())
        ranks = {code: rank for code, rank, _, _ in rows}
        # Deutsche Synonyme aus der Alpha-ID-SE (BfArM), verknüpft über die Orpha-Kennnummer: die Seltenheit
        # bestimmt weiterhin Orphanet, die Alpha-ID liefert zusätzliche Schreibweisen aus dem ICD-Verzeichnis.
        from .diagnoses import orpha_terms
        rows += [(code, ranks[code], "name", text) for code, text in orpha_terms() if code in ranks]
        for code, rank, kind, value in rows:
            if rank > max_rank:
                continue
            if kind == "icd10":
                self.icd[value] = code
                continue
            key = fold(value, False)
            if re.fullmatch(r"[A-Z0-9-]{4,8}", value):
                if len(value) < 5:
                    continue  # vierstellige Kürzel kollidieren mit Labortests (TPHA)
                self.abbrev[value] = code  # Kürzel wie MELAS nur exakt und in Großbuchstaben
                continue
            if len(key) < 6 or value.lower() in common or not _sounds_like_disease(value):
                continue
            for k in _variants(value):
                self.exact.setdefault(k, code)
            core = _core([fold(x, False) for x in subtokens(value)])
            if len(core) >= 8:
                for k in _variants(value):
                    self.fuzzy[k[:2]].append((k, len(core), code))

    def find(self, tokens: list[str]) -> list[RareHit]:
        subs = [(s, i) for i, tok in enumerate(tokens) for s in subtokens(tok)]
        folded = [fold(s, False) for s, _ in subs]
        hits: list[RareHit] = []
        taken: set[int] = set()
        for a in range(len(subs)):
            best = None
            joined = ""
            for b in range(a, min(len(subs), a + _MAX_TOKENS)):
                joined += folded[b]
                code = self.exact.get(joined)
                if code is None and folded[a] not in _GENERISCH and _fuzzy_edge_ok(subs[a][0]) and \
                        _fuzzy_edge_ok(subs[b][0]):
                    code = self._fuzzy(joined, _core(folded[a:b + 1]))
                if code is not None:
                    best = (b, code)  # längster Treffer gewinnt
            if best is None and subs[a][0] in self.abbrev:
                best = (a, self.abbrev[subs[a][0]])
            if best is None:
                m = _ICD.fullmatch(tokens[subs[a][1]].strip(",;:()")) if subs[a][0][:1].isupper() else None
                if m and m.group(1) in self.icd:
                    best = (a, self.icd[m.group(1)])
            if best:
                start, end = subs[a][1], subs[best[0]][1] + 1
                if not taken & set(range(start, end)):
                    taken |= set(range(start, end))
                    hits.append(RareHit(start, end, best[1], " ".join(tokens[start:end])))
        return hits


    def _fuzzy(self, joined: str, core: str) -> str | None:
        """Ganzer Name muss passen, die erlaubten Fehler bemessen sich aber nur am unterscheidenden Kern.
        Sonst wäre "Morbus Parkinson" ≈ "Morbus Partington" und "Schnitzler" ≈ "Schnitzler-Syndrom"."""
        if len(core) < 8 or core in self.exceptions:
            return None
        for k, core_len, c in self.fuzzy.get(joined[:2], ()):
            allowed = 1 if core_len < 12 else allowed_edits(core_len, False)
            if abs(len(k) - len(joined)) <= allowed and Levenshtein.distance(k, joined, score_cutoff=allowed) <= allowed:
                return c
        return None


def _sounds_like_disease(name: str) -> bool:
    return any(_KRANKHEITSENDUNG.search(w) for w in re.split(r"[\s,()/-]+", name) if len(w) >= 4)


def _fuzzy_edge_ok(sub: str) -> bool:
    """Unscharfe Treffer dürfen nicht an Füllwörtern oder Zahlen enden ("Rhabdomyosarkom vom")."""
    return len(sub) > 3 and not sub.isdigit() and sub.lower() not in common_words(True)


def _core(folded_parts: list[str]) -> str:
    return "".join(p for p in folded_parts if p not in _GENERISCH)


def _variants(name: str) -> set[str]:
    """'Gaucher-Krankheit' auch als 'Morbus Gaucher', englische 'X disease' ebenso."""
    out = {fold(name, False)}
    m = re.fullmatch(r"(.+?)[- ](?:Krankheit|Erkrankung|disease)", name, re.I)
    if m:
        out.add(fold("Morbus " + m.group(1), False))
    return out


def _rows():
    text = resources.files("tacita").joinpath("data/seltene_erkrankungen.tsv").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line and not line.startswith("#"):
            code, rank, kind, value = line.split("\t", 3)
            yield code, int(rank), kind, value


@lru_cache(maxsize=2)
def matcher(level: str) -> RareMatcher | None:
    if level not in STUFEN:
        return None
    from .config import builtin_exceptions
    from .tabellen import laden
    return laden(f"seltene-{level}",
                 lambda: RareMatcher(STUFEN[level], frozenset(fold(x, False) for x in builtin_exceptions())))

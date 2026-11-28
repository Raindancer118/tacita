"""Stabile Platzhalter über den ganzen Bestand: dieselbe Person heißt überall [PERSON_4].

Die Zuordnungsdatei ist der Schlüssel zur Re-Identifizierung und bleibt im internen Ordner."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from rapidfuzz import process
from rapidfuzz.distance import Levenshtein

from .textnorm import allowed_edits


class Registry:
    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.entities: dict[str, str] = data.get("entities", {})
        self.counters: dict[str, int] = data.get("counters", {})
        self._keys: dict[str, list[str]] = defaultdict(list)
        for ent in self.entities:
            cat, _, key = ent.partition(":")
            self._keys[cat].append(key)

    def label(self, category: str, entity: str, fixed: str = "") -> str:
        if fixed:
            return fixed
        if entity in self.entities:
            return self.entities[entity]
        # OCR-Varianten derselben Angabe ("Brückenstraße 12" / "Bruckenstraße 12") teilen sich den Platzhalter
        cat, _, key = entity.partition(":")
        if cat == category and key:
            numeric = sum(c.isdigit() for c in key) * 2 >= len(key)
            best = process.extractOne(key, self._keys[cat], scorer=Levenshtein.distance,
                                      score_cutoff=allowed_edits(len(key), numeric))
            if best is not None:
                self.entities[entity] = self.entities[f"{cat}:{best[0]}"]
                return self.entities[entity]
            self._keys[cat].append(key)
        n = self.counters.get(category, 0) + 1
        self.counters[category] = n
        self.entities[entity] = f"{category}_{n}"
        return self.entities[entity]

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"entities": self.entities, "counters": self.counters}, ensure_ascii=False,
                                  indent=1), encoding="utf-8")
        tmp.replace(self.path)

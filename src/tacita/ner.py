"""Lokale KI-Erkennung mit GLiNER. Läuft auf der CPU, das Modell wird einmalig vorab geladen."""
from __future__ import annotations

from .detect import Finding, entity_key, trim_entity, words_in_span
from .textnorm import is_exception, plain

LABELS = {
    "person": "PERSON",
    "organization": "ORGANISATION",
    "hospital or medical practice": "ORGANISATION",
    "street address": "ADRESSE",
    "city": "ORT",
    "phone number": "TELEFON",
    "email": "EMAIL",
    "date of birth": "GEBURTSDATUM",
    "health insurance number": "KENNUMMER",
    "iban": "IBAN",
}
CHUNK = 1000


class NerUnavailable(RuntimeError):
    pass


class NerModel:
    def __init__(self, model_name: str, device: str = "cpu"):
        try:
            import warnings
            warnings.filterwarnings("ignore")
            from transformers.utils import logging as hf_logging
            hf_logging.set_verbosity_error()
            from gliner import GLiNER
        except ImportError as e:
            raise NerUnavailable("KI-Erkennung ist nicht installiert (pip install 'tacita[ner]').") from e
        try:
            self.model = GLiNER.from_pretrained(model_name, local_files_only=True)
        except Exception as e:
            raise NerUnavailable(f"KI-Modell {model_name} ist nicht heruntergeladen. Einmalig mit Internet: "
                                 f"'tacita modell-laden'.") from e
        self.model_name = model_name
        self.device = device
        if device != "cpu":
            self.model.to(device)

    def entities(self, text: str, threshold: float) -> list[tuple[int, int, str, float]]:
        best: dict[tuple[int, int, str], float] = {}
        for start, chunk in _chunks(text):
            for e in self.model.predict_entities(chunk, list(LABELS), threshold=threshold, flat_ner=True):
                key = (start + e["start"], start + e["end"], LABELS[e["label"]])
                best[key] = max(best.get(key, 0.0), float(e["score"]))
        return [(s, e, c, p) for (s, e, c), p in sorted(best.items())]


OVERLAP = 200


def _chunks(text: str):
    """Zeilenweise Abschnitte bis CHUNK Zeichen, die je etwa OVERLAP Zeichen überlappen. Ohne Überlappung geht ein
    Name an der Abschnittsgrenze verloren (vgl. DeidSharp, arXiv 2611.12709: 2.000 Zeichen, 200 Überlappung)."""
    lines, pos = [], 0
    for line in text.split("\n"):
        lines.append((pos, line))
        pos += len(line) + 1
    i = 0
    while i < len(lines):
        j, size = i, 0
        while j < len(lines) and (j == i or size + len(lines[j][1]) + 1 <= CHUNK):
            size += len(lines[j][1]) + 1
            j += 1
        start = lines[i][0]
        yield start, text[start:lines[j - 1][0] + len(lines[j - 1][1])]
        if j >= len(lines):
            break
        k, back = j, 0  # die letzten Zeilen bis OVERLAP Zeichen wiederholen
        while k - 1 > i and back + len(lines[k - 1][1]) + 1 <= OVERLAP:
            k -= 1
            back += len(lines[k][1]) + 1
        i = k


def ner_findings(model: NerModel, page: int, stream: str, text: str, offsets, threshold: float,
                 exceptions: frozenset[str]) -> list[Finding]:
    out = []
    for s, e, cat, score in model.entities(text, threshold):
        raw = text[s:e]
        value = trim_entity(raw, cat)
        if len(plain(value)) < 2 or is_exception(value, exceptions):
            continue
        s += raw.index(value)
        e = s + len(value)
        idx = words_in_span(offsets, s, e)
        if idx:
            out.append(Finding(page, stream, idx, cat, entity_key(cat, value), "ki", round(score, 3), value))
    return out


def download(model_name: str):
    from .deid_model import STANDARD as DEID
    if model_name == DEID:  # Token-Klassifikator, kein GLiNER-Modell (hat keine gliner_config.json)
        from transformers import AutoModelForTokenClassification, AutoTokenizer
        AutoTokenizer.from_pretrained(model_name)
        AutoModelForTokenClassification.from_pretrained(model_name)
        return
    from gliner import GLiNER
    GLiNER.from_pretrained(model_name)

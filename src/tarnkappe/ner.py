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
    def __init__(self, model_name: str):
        try:
            import warnings
            warnings.filterwarnings("ignore")
            from transformers.utils import logging as hf_logging
            hf_logging.set_verbosity_error()
            from gliner import GLiNER
        except ImportError as e:
            raise NerUnavailable("KI-Erkennung ist nicht installiert (pip install 'tarnkappe[ner]').") from e
        try:
            self.model = GLiNER.from_pretrained(model_name, local_files_only=True)
        except Exception as e:
            raise NerUnavailable(f"KI-Modell {model_name} ist nicht heruntergeladen. Einmalig mit Internet: "
                                 f"'tarnkappe modell-laden'.") from e
        self.model_name = model_name

    def entities(self, text: str, threshold: float) -> list[tuple[int, int, str, float]]:
        out = []
        for start, chunk in _chunks(text):
            for e in self.model.predict_entities(chunk, list(LABELS), threshold=threshold, flat_ner=True):
                out.append((start + e["start"], start + e["end"], LABELS[e["label"]], float(e["score"])))
        return out


def _chunks(text: str):
    start, buf = 0, []
    pos = 0
    for line in text.split("\n"):
        if buf and sum(len(x) + 1 for x in buf) + len(line) > CHUNK:
            yield start, "\n".join(buf)
            start, buf = pos, []
        buf.append(line)
        pos += len(line) + 1
    if buf:
        yield start, "\n".join(buf)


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
    from gliner import GLiNER
    GLiNER.from_pretrained(model_name)

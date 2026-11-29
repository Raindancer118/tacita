"""Zweiter KI-Detektor: german-clinical-deid (Kunhardt, MIT), ein deutscher Token-Klassifikator für Klinikbriefe.

Trainiert nur auf synthetischen Briefen. Ensemble mit GLiNER, geschwärzt wird die Vereinigung beider Funde.
Wie in der Modellkarte empfohlen, zählt jedes Token, dessen Wahrscheinlichkeit für "Personenangabe" mindestens
die Schwelle (0,01) erreicht, nicht nur das wahrscheinlichste Label. Das halbiert dort die Lecks.
https://huggingface.co/LukasKunhardt/german-clinical-deid-base
"""
from __future__ import annotations

from .detect import Finding, entity_key, trim_entity, words_in_span
from .textnorm import is_exception, plain

STANDARD = "LukasKunhardt/german-clinical-deid-base"
LABELS = {
    "NAME_PATIENT": "PERSON", "NAME_DOCTOR": "PERSON", "NAME_RELATIVE": "PERSON", "NAME_EXT": "PERSON",
    "NAME_USERNAME": "PERSON", "LOCATION_STREET": "ADRESSE", "LOCATION_ZIP": "ADRESSE", "LOCATION_CITY": "ORT",
    "LOCATION_HOSPITAL": "ORGANISATION", "ID": "KENNUMMER", "CONTACT_PHONE": "TELEFON", "CONTACT_FAX": "TELEFON",
    "CONTACT_EMAIL": "EMAIL", "CONTACT_URL": "URL", "DATE": "DATUM",
}  # NAME_TITLE, AGE, PROFESSION identifizieren allein niemanden


class DeidUnavailable(RuntimeError):
    pass


class DeidModel:
    def __init__(self, name: str = STANDARD, threshold: float = 0.01, device: str = "cpu"):
        try:
            import warnings
            warnings.filterwarnings("ignore")
            import torch
            from transformers import AutoModelForTokenClassification, AutoTokenizer
            from transformers.utils import logging as hf_logging
            hf_logging.set_verbosity_error()
        except ImportError as e:
            raise DeidUnavailable("KI-Erkennung ist nicht installiert (pip install 'tacita[ner]').") from e
        try:
            self.tok = AutoTokenizer.from_pretrained(name, local_files_only=True)
            self.model = AutoModelForTokenClassification.from_pretrained(name, local_files_only=True).eval()
        except Exception as e:
            raise DeidUnavailable(f"KI-Modell {name} ist nicht heruntergeladen.") from e
        self.torch = torch
        self.device = device
        if device != "cpu":
            self.model.to(device)
        self.threshold = threshold
        self.id2label = self.model.config.id2label

    def entities(self, text: str) -> list[tuple[int, int, str, float]]:
        if not text.strip():
            return []
        enc = self.tok(text, return_offsets_mapping=True, truncation=True, max_length=512, stride=128,
                       return_overflowing_tokens=True, padding=True, return_tensors="pt")
        offsets = enc.pop("offset_mapping").tolist()
        enc.pop("overflow_to_sample_mapping", None)
        with self.torch.no_grad():
            enc = {k: v.to(self.device) for k, v in enc.items()}
            probs = self.torch.softmax(self.model(**enc).logits, dim=-1).cpu()
        # Fenster überlappen: pro Zeichenbereich die höchste Wahrscheinlichkeit behalten
        best: dict[tuple[int, int], tuple[float, str]] = {}
        for w, window in enumerate(offsets):
            for t, (s, e) in enumerate(window):
                if s == e:
                    continue
                p = probs[w, t]
                p_pii = float(1 - p[0])
                if p_pii < self.threshold:
                    continue
                label = self.id2label[int(p[1:].argmax()) + 1]
                if p_pii > best.get((s, e), (0.0, ""))[0]:
                    best[(s, e)] = (p_pii, label)
        spans: list[list] = []
        for (s, e), (p, label) in sorted(best.items()):
            if spans and spans[-1][2] == label and s - spans[-1][1] <= 1 and not text[spans[-1][1]:s].strip(" -"):
                spans[-1][1] = e
                spans[-1][3] = max(spans[-1][3], p)
            else:
                spans.append([s, e, label, p])
        # auf ganze Wörter erweitern: Teilwörter dürfen nicht halb stehen bleiben
        out = []
        for s, e, label, p in spans:
            while s > 0 and text[s - 1].isalnum():
                s -= 1
            while e < len(text) and text[e].isalnum():
                e += 1
            out.append((s, e, label, p))
        return out


def deid_findings(model: DeidModel, page: int, stream: str, text: str, offsets, exceptions,
                  keep_dates: bool = True) -> list[Finding]:
    out = []
    for s, e, label, score in model.entities(text):
        cat = LABELS.get(label)
        if cat is None or (cat == "DATUM" and keep_dates):
            continue
        raw = text[s:e]
        value = trim_entity(raw, cat)
        if len(plain(value)) < 2 or is_exception(value, exceptions):
            continue
        s += raw.index(value)
        idx = words_in_span(offsets, s, s + len(value))
        if idx:
            out.append(Finding(page, stream, idx, cat, entity_key(cat, value), "deid", round(score, 3), value))
    return out

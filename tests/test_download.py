"""modell-laden: jedes Modell mit dem Lader herunterladen, mit dem es später auch geladen wird."""
import sys
import types

import pytest

from tacita import ner
from tacita.deid_model import STANDARD as DEID
from tacita.hardware import KI_MODELLE, ZWEITMODELL


@pytest.fixture
def loaders(monkeypatch):
    calls = []

    def fake(kind):
        return type(kind, (), {"from_pretrained": staticmethod(lambda name, **kw: calls.append((kind, name)))})

    monkeypatch.setitem(sys.modules, "gliner", types.SimpleNamespace(GLiNER=fake("GLiNER")))
    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(
        AutoTokenizer=fake("AutoTokenizer"), AutoModelForTokenClassification=fake("AutoModelForTokenClassification")))
    return calls


def test_clinical_model_is_downloaded_with_transformers(loaders):
    # Auf frischen Rechnern scheiterte das mit „No config file found“, weil GLiNER keine Token-Klassifikatoren lädt
    assert ZWEITMODELL["id"] == DEID
    ner.download(DEID)
    assert loaders == [("AutoTokenizer", DEID), ("AutoModelForTokenClassification", DEID)]


@pytest.mark.parametrize("model", [m["id"] for m in KI_MODELLE])
def test_gliner_models_are_downloaded_with_gliner(loaders, model):
    ner.download(model)
    assert loaders == [("GLiNER", model)]

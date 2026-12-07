"""Experimentell: das Sprachmodell sieht die Seite und meldet, was keine Texterkennung findet (Handschrift,
Stempel, Fotos). Seine Kästen werden zu Schwärzungen, die man im Editor freigeben kann."""
import json

import pymupdf
import pytest

from conftest import ARZTBRIEF, make_digital
from tacita.pipeline import run


@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_a_box_on_the_image_lands_on_the_same_spot_of_the_page(rot):
    from tacita.seitenbild import in_seite, seite_als_bild
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    png, w, h, inv = seite_als_bild(page, rot)
    assert png.startswith(b"\x89PNG") and max(w, h) <= 1400
    assert pymupdf.Rect(in_seite([0, 0, 1000, 1000], w, h, inv)) == pymupdf.Rect(0, 0, 595, 842)
    if rot == 0:  # oberes linkes Viertel
        assert in_seite([0, 0, 500, 500], w, h, inv) == pytest.approx([0, 0, 297.5, 421], abs=1)


def test_the_model_sees_the_page_and_its_boxes_are_redacted_and_can_be_released(workspace, monkeypatch):
    from test_pipeline import _llm_on
    from tacita.bearbeiten import detail, save
    from tacita.config import load_settings, set_option
    set_option(workspace, "experimentell.aktiv", True)
    set_option(workspace, "experimentell.seitenbild", True)

    def answers(content, versuch):
        if isinstance(content, list):  # Seitenbild: Kasten über das obere Fünftel (Briefkopf)
            return json.dumps({"schwaerzen": [{"text": "Stempel Klinikum", "kategorie": "ORGANISATION",
                                               "box": [0, 0, 1000, 200]}]})
        return json.dumps({"schwaerzen": []})
    calls = _llm_on(workspace, monkeypatch, answers)
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    assert any(isinstance(m[0]["content"], list) for m in calls), "Seite als Bild geschickt"
    s = load_settings(workspace)
    boxes = detail(s, "brief.pdf")["pages"][0]["boxes"]
    bild = [b for b in boxes if b["key"].startswith("bild:")]
    assert len(bild) == 1 and bild[0]["rect"][1] < 0.01 and abs(bild[0]["rect"][3] - 0.2) < 0.02
    out = (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
    assert "Kardiologie" not in out
    save(s, "brief.pdf", {"frei": [bild[0]["key"]], "hinzu": []})
    run(workspace)
    assert next(b for b in detail(s, "brief.pdf")["pages"][0]["boxes"] if b["key"].startswith("bild:"))["frei"]
    assert "Kardiologie" in (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")

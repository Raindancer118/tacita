"""Manuell nachschwärzen und einzelne Schwärzungen freigeben, je Dokument gespeichert."""
from pathlib import Path

import pymupdf
import pytest

from conftest import ARZTBRIEF, make_digital, make_scan
from tacita.ocr import ocr_pixmap
from tacita.pipeline import run


def _ocr(pdf: Path) -> str:
    doc = pymupdf.open(pdf)
    return " ".join(w.text for w in ocr_pixmap(doc[0].get_pixmap(dpi=300), "deu", 300))


def test_detail_lists_findings_with_keys_and_page_images(workspace):
    from tacita.bearbeiten import detail
    from tacita.config import load_settings
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    d = detail(load_settings(workspace), "brief.pdf")
    assert d["event"] == "doc_detail" and d["doc"] == "brief.pdf"
    page = d["pages"][0]
    assert Path(page["image"]).exists()
    texts = {b["text"] for b in page["boxes"]}
    assert any("Behrendt" in t for t in texts)
    b = page["boxes"][0]
    assert {"key", "rect", "label", "frei"} <= set(b) and 0 <= b["rect"][0] < b["rect"][2] <= 1


@pytest.mark.parametrize("make", [make_digital, make_scan])
def test_release_and_manual_box_survive_the_check(workspace, make):
    """Freigegeben bleibt sichtbar (auch die Gegenprüfung schwärzt es nicht wieder), eigene Balken werden schwarz."""
    from tacita.bearbeiten import detail, save
    from tacita.config import load_settings
    make(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    s = load_settings(workspace)
    boxes = detail(s, "brief.pdf")["pages"][0]["boxes"]
    phone = next(b for b in boxes if "555" in b["text"])
    lab = next(b for b in boxes if "Behrendt" in b["text"])
    # eigener Balken über die ganze erste Zeile ("Klinikum Weserland · Kardiologie …")
    top = min(boxes, key=lambda b: b["rect"][1])["rect"]
    line = [0.02, round(top[1] - 0.004, 4), 0.98, round(top[3] + 0.004, 4)]
    save(s, "brief.pdf", {"frei": [phone["key"]], "hinzu": [{"page": 0, "rect": line}]})
    run(workspace)
    text = (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
    assert "555 12-34" in text, "freigegebene Telefonnummer steht im Text"
    seen = _ocr(workspace / "Ausgang" / "brief.pdf")
    assert "555" in seen, f"Gegenprüfung darf die Freigabe nicht rückgängig machen: {seen}"
    assert "Klinikum" not in seen, "eigener Balken über der ersten Zeile"
    again = {b["key"]: b for b in detail(s, "brief.pdf")["pages"][0]["boxes"]}
    assert again[phone["key"]]["frei"] is True and again[lab["key"]]["frei"] is False
    assert detail(s, "brief.pdf")["pages"][0]["manuell"] == [line]


def test_detail_before_first_run(workspace):
    from tacita.bearbeiten import detail
    from tacita.config import load_settings
    make_digital(workspace / "Eingang" / "neu.pdf", ARZTBRIEF)
    d = detail(load_settings(workspace), "neu.pdf")
    assert d["event"] == "error" and "schwärzen" in d["message"].lower()


def test_engine_commands(workspace):
    import io
    import json
    import time

    from tacita.engine import Engine
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    out = io.StringIO()
    e = Engine(workspace, out)
    e.handle({"cmd": "doc_detail", "doc": "brief.pdf"})
    for _ in range(100):
        if "doc_detail" in out.getvalue():
            break
        time.sleep(0.05)
    ev = json.loads(out.getvalue().splitlines()[-1])
    assert ev["event"] == "doc_detail" and ev["pages"][0]["boxes"]
    e.handle({"cmd": "set_manual", "doc": "brief.pdf", "frei": [ev["pages"][0]["boxes"][0]["key"]], "hinzu": []})
    assert json.loads(out.getvalue().splitlines()[-1])["event"] == "manual_saved"

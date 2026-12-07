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
    e.handle({"cmd": "set_manual", "doc": "brief.pdf", "frei": [], "hinzu": [], "geprueft": True, "apply": True})
    for _ in range(400):
        if "manual_applied" in out.getvalue():
            break
        time.sleep(0.05)
    events = [json.loads(line) for line in out.getvalue().splitlines()]
    applied = next(x for x in events if x["event"] == "manual_applied")
    assert applied["doc"] == "brief.pdf" and applied["out"] == "brief"
    assert not any(x["event"] == "phase" for x in events), "kein voller Lauf"
    e.handle({"cmd": "thumbs", "docs": ["brief.pdf"]})
    for _ in range(100):
        if '"thumbs"' in out.getvalue():
            break
        time.sleep(0.05)
    assert any(json.loads(x)["event"] == "thumbs" for x in out.getvalue().splitlines())


def test_detail_brings_words_for_highlighter_and_search(workspace):
    """Der Editor markiert und sucht Wörter selbst: Text und Lage jedes Wortes, relativ zur aufrechten Seite."""
    from tacita.bearbeiten import detail
    from tacita.config import load_settings
    make_scan(workspace / "Eingang" / "brief.pdf", ARZTBRIEF, rotate=90)
    run(workspace)
    page = detail(load_settings(workspace), "brief.pdf")["pages"][0]
    words = {w[0]: w[1:] for w in page["words"]}
    assert "Diagnosen:" in words
    x0, y0, x1, y1 = words["Diagnosen:"]
    assert 0 <= x0 < x1 <= 0.5 and 0 < y0 < y1 < 0.6, "aufrecht: Diagnosen steht links oben"
    assert all("unsicher" in b for b in page["boxes"])


def test_unredacted_page_images_do_not_outlive_the_next_run(workspace):
    """Die Seitenbilder des Editors zeigen das Original. Sie sind nur Anzeige und fallen beim nächsten Lauf weg."""
    from tacita.bearbeiten import detail
    from tacita.config import load_settings
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    image = Path(detail(load_settings(workspace), "brief.pdf")["pages"][0]["image"])
    assert image.exists()
    run(workspace)
    assert not image.exists()


def test_saving_the_editor_redraws_only_this_document_without_models(workspace, monkeypatch):
    """Speichern im Editor schreibt die Ausgabe sofort neu: bekannte Funde plus Entscheidungen, mit Gegenprüfung,
    aber ohne Lesen, KI oder Sprachmodell und ohne die anderen Dokumente anzufassen."""
    import tacita.pipeline as pipeline
    from tacita.bearbeiten import detail, save
    from tacita.config import load_settings
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    make_digital(workspace / "Eingang" / "anderer.pdf", ARZTBRIEF)
    run(workspace)
    other = workspace / "Ausgang" / "anderer.pdf"
    before = other.read_bytes()
    s = load_settings(workspace)
    boxes = detail(s, "brief.pdf")["pages"][0]["boxes"]
    phone = next(b for b in boxes if "555" in b["text"])
    top = min(boxes, key=lambda b: b["rect"][1])["rect"]
    line = [0.02, round(top[1] - 0.004, 4), 0.98, round(top[3] + 0.004, 4)]
    save(s, "brief.pdf", {"frei": [phone["key"]], "hinzu": [{"page": 0, "rect": line}]})

    def no_models(*_a, **_k):
        raise AssertionError("beim Speichern läuft kein Modell und kein voller Lauf")
    monkeypatch.setattr(pipeline, "_run", no_models)
    monkeypatch.setattr(pipeline, "_run_models", no_models)
    events = []
    res = pipeline.apply_manual(workspace, "brief.pdf", events.append)
    assert res is not None and res.status in ("OK", "PRÜFEN")
    text = (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
    assert "555 12-34" in text
    seen = _ocr(workspace / "Ausgang" / "brief.pdf")
    assert "555" in seen and "Klinikum" not in seen
    assert other.read_bytes() == before
    assert any(e["event"] == "doc_done" and e["doc"] == "brief.pdf" for e in events)
    # der nächste volle Lauf erkennt das Ergebnis als aktuell und schwärzt es nicht noch einmal
    monkeypatch.undo()
    assert run(workspace).rendered == 0


def test_saving_falls_back_to_a_full_run_when_the_document_changed(workspace):
    import tacita.pipeline as pipeline
    from tacita.bearbeiten import save
    from tacita.config import load_settings
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF + "\nNachtrag: Frau Ilse Behrendt.")
    save(load_settings(workspace), "brief.pdf", {"frei": [], "hinzu": []})
    assert pipeline.apply_manual(workspace, "brief.pdf", lambda _e: None) is None


def test_checked_by_hand_leaves_the_review_queue_but_a_leak_does_not(workspace, monkeypatch):
    """»Fertig, weiter« im Editor: Unsicherheit beim Lesen ist damit erledigt, Reste in der Ausgabe nicht."""
    import tacita.pipeline as pipeline
    from tacita.bearbeiten import load, save
    from tacita.config import load_settings
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    monkeypatch.setattr(pipeline, "risk_reasons", lambda _pages: ["Seite 1: viele unsichere Wörter (40%), evtl. Handschrift"])
    first = run(workspace).documents[0]
    assert first.status == "PRÜFEN"
    s = load_settings(workspace)
    save(s, "brief.pdf", {"frei": [], "hinzu": [], "geprueft": True})
    sha = pipeline.hashlib.sha256((s.eingang / "brief.pdf").read_bytes()).hexdigest()
    assert load(s, sha)["geprueft"] is True
    res = pipeline.apply_manual(workspace, "brief.pdf", lambda _e: None)
    assert res.status == "OK" and any("unsichere Wörter" in h for h in res.hints)
    report = (workspace / "bericht.csv").read_text(encoding="utf-8-sig")
    assert "PRÜFEN" not in report


def test_thumbnails_show_the_redacted_result_and_are_made_on_request(workspace):
    from tacita.config import load_settings
    from tacita.live import doc_thumbnails
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    make_digital(workspace / "Eingang" / "zwei.pdf", ARZTBRIEF)
    run(workspace)
    s = load_settings(workspace)
    ev = doc_thumbnails(s, ["brief.pdf", "fehlt.pdf"])
    assert ev["event"] == "thumbs"
    items = {i["doc"]: i for i in ev["items"]}
    assert Path(items["brief.pdf"]["image"]).exists() and items["brief.pdf"]["pages"] == 1
    assert items["fehlt.pdf"]["image"] == ""
    assert len(list((s.intern / "miniaturen").glob("*.png"))) == 1, "nur angefragte Dokumente"
    pix = pymupdf.Pixmap(items["brief.pdf"]["image"])
    assert pix.width <= 320


def test_saving_works_for_results_from_before_the_update(workspace):
    """status.json älterer Versionen kennt keinen Auftrag; Speichern darf deshalb nicht in einen vollen Lauf fallen."""
    import json

    import tacita.pipeline as pipeline
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    path = workspace / ".tacita" / "status.json"
    status = json.loads(path.read_text(encoding="utf-8"))
    for v in status.values():
        v.pop("auftrag")
    path.write_text(json.dumps(status), encoding="utf-8")
    assert pipeline.apply_manual(workspace, "brief.pdf", lambda _e: None) is not None


def test_a_run_waits_until_every_pending_editor_save_is_done(workspace, monkeypatch):
    """»Fertig, weiter« kann mehrere Speichervorgänge einreihen. Ein Lauf darf erst danach beginnen, sonst teilen
    sich beide status.json und die Begriffe im Hauptprozess."""
    import io
    import threading
    import time

    import tacita.pipeline as pipeline
    from tacita.engine import Engine
    started = threading.Event()
    monkeypatch.setattr(pipeline, "run", lambda *_a, **_k: started.set())
    e = Engine(workspace, io.StringIO())
    with e.apply_done:
        e.applying = 2
    threading.Thread(target=e.handle, args=({"cmd": "start"},), daemon=True).start()
    time.sleep(0.3)
    assert not started.is_set()
    with e.apply_done:
        e.applying = 0
        e.apply_done.notify_all()
    assert started.wait(5)


def test_a_save_that_needs_a_full_run_starts_it_right_away(workspace, monkeypatch):
    import io
    import threading
    import time

    import tacita.pipeline as pipeline
    from tacita.engine import Engine
    started = threading.Event()
    monkeypatch.setattr(pipeline, "run", lambda *_a, **_k: started.set())
    monkeypatch.setattr(pipeline, "apply_manual", lambda *_a, **_k: None)
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    e = Engine(workspace, io.StringIO())
    t0 = time.time()
    e.handle({"cmd": "set_manual", "doc": "brief.pdf", "frei": [], "hinzu": [], "apply": True})
    assert started.wait(5) and time.time() - t0 < 5

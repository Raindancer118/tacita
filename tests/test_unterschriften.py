"""Handschriftliche Unterschriften (und Stempel) im Grußblock werden geschwärzt, Zeichnungen im Text nicht."""
import math
from pathlib import Path

import pymupdf
import pytest

from conftest import _text_page
from tacita.pipeline import run

BRIEF = """\
Klinikum Weserland · Kardiologie · Brückenstraße 12 · 28195 Bremen

Arztbrief
Patient: Behrendt, Hans-Jürgen, geb. 14.06.1957

Diagnosen: Koronare Herzkrankheit, Diabetes mellitus Typ 2
Verlauf: Herr Behrendt wurde mit Brustschmerzen aufgenommen.
Labor: Hb 13,2 g/dl, LDL 145 mg/dl.

Mit freundlichen Grüßen



Dr. med. Brigitte Hoffmann, Oberärztin
"""
# Zeile 9 ist der Gruß (y = 60 + 9 * 16 = 204), der Name steht in Zeile 13 (y = 268)
SIGNATUR = pymupdf.Rect(60, 215, 230, 262)
ZEICHNUNG = pymupdf.Rect(380, 120, 540, 170)  # neben dem Befund, weit weg vom Gruß


def scribble(page: pymupdf.Page, r: pymupdf.Rect):
    """Kritzel wie eine Unterschrift: eine Schleifenlinie quer durch das Rechteck."""
    pts = []
    for i in range(240):
        t = i / 239
        x = r.x0 + t * r.width
        y = r.y0 + r.height * (0.5 + 0.42 * math.sin(t * 19) * math.cos(t * 5))
        pts.append(pymupdf.Point(x + 6 * math.sin(t * 40), y))
    page.draw_polyline(pts, color=(0.05, 0.05, 0.25), width=1.6)


def scan_with(path: Path, rects: list[pymupdf.Rect]) -> Path:
    src = pymupdf.open()
    page = _text_page(src, BRIEF)
    for r in rects:
        scribble(page, r)
    pix = page.get_pixmap(dpi=200)
    doc = pymupdf.open()
    out = doc.new_page(width=595, height=842)
    out.insert_image(out.rect, pixmap=pix)
    doc.save(path)
    return path


def dark_share(pdf: Path, r: pymupdf.Rect) -> float:
    page = pymupdf.open(pdf)[0]
    pix = page.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY, clip=r)
    px = pix.samples
    return sum(1 for v in px if v < 60) / len(px)


def test_marks_find_the_scribble_but_not_text_or_rules():
    from tacita.document import analyse  # noqa: F401  (Seiten wie im Lauf)
    from tacita.unterschriften import ink_marks

    src = pymupdf.open()
    page = _text_page(src, BRIEF)
    scribble(page, SIGNATUR)
    page.draw_line((50, 300), (545, 300), width=1.2)  # Trennlinie
    page.draw_rect(pymupdf.Rect(50, 320, 545, 420), width=0.8)  # Tabellenrahmen
    words = [w for w in _layer(page)]
    marks = [pymupdf.Rect(m) for m in ink_marks(page, words)]
    assert any(m.intersects(SIGNATUR) and abs(m & SIGNATUR) > 0.6 * abs(SIGNATUR) for m in marks), marks
    assert not any(m.y0 > 290 for m in marks), f"Linie oder Rahmen als Unterschrift: {marks}"
    assert not any(m.y1 < 200 for m in marks), f"Text als Unterschrift: {marks}"


def _layer(page):
    from tacita.document import _layer_words
    return _layer_words(page)


def test_signature_is_blacked_out_and_drawings_stay(workspace: Path):
    eingang = workspace / "Eingang"
    scan_with(eingang / "brief.pdf", [SIGNATUR, ZEICHNUNG])
    result = run(workspace)
    doc = result.documents[0]
    assert doc.status != "FEHLER", doc.reasons
    out = workspace / "Ausgang" / f"{doc.out_relpath}.pdf"
    assert dark_share(out, SIGNATUR) > 0.9, "Unterschrift muss ganz unter einem Balken liegen"
    assert dark_share(out, ZEICHNUNG) < 0.3, "Zeichnung im Befund bleibt sichtbar"


def test_signature_can_be_released_in_the_editor(workspace: Path):
    from tacita.bearbeiten import detail, save
    from tacita.config import load_settings

    scan_with(workspace / "Eingang" / "brief.pdf", [SIGNATUR])
    run(workspace)
    s = load_settings(workspace)
    pages = detail(s, "brief.pdf")["pages"]
    sig = [b for b in pages[0]["boxes"] if b["label"] == "[UNTERSCHRIFT]"]
    assert len(sig) == 1
    save(s, "brief.pdf", {"frei": [sig[0]["key"]], "hinzu": []})
    result = run(workspace)
    out = workspace / "Ausgang" / f"{result.documents[0].out_relpath}.pdf"
    assert dark_share(out, SIGNATUR) < 0.5, "freigegebene Unterschrift bleibt sichtbar"


@pytest.mark.parametrize("option", ["behalten"])
def test_signatures_can_be_switched_off(workspace: Path, option):
    from tacita.config import set_option

    set_option(workspace, "unterschriften", option)
    scan_with(workspace / "Eingang" / "brief.pdf", [SIGNATUR])
    result = run(workspace)
    out = workspace / "Ausgang" / f"{result.documents[0].out_relpath}.pdf"
    assert dark_share(out, SIGNATUR) < 0.5


def test_switching_signatures_off_redoes_finished_documents(workspace: Path):
    from tacita.config import set_option

    scan_with(workspace / "Eingang" / "brief.pdf", [SIGNATUR])
    run(workspace)
    set_option(workspace, "unterschriften", "behalten")
    result = run(workspace)
    out = workspace / "Ausgang" / f"{result.documents[0].out_relpath}.pdf"
    assert dark_share(out, SIGNATUR) < 0.5

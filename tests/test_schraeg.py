"""Schief eingelegte Scans und Handyfotos werden vor dem Lesen gerade gestellt. Vorher drehte Tacita eine um 8°
schiefe Seite fälschlich um 90°, Name und Geburtsdatum blieben sichtbar, und das Dokument galt als OK."""
import pytest

from conftest import ARZTBRIEF, make_scan
from tacita.pipeline import run


@pytest.mark.parametrize("angle", [8, -12, 98, 172])
def test_skewed_scans_are_read_and_redacted(workspace, angle):
    make_scan(workspace / "Eingang" / "brief.pdf", ARZTBRIEF, rotate=angle)
    doc = run(workspace).documents[0]
    text = (workspace / "Ausgang" / f"{doc.out_relpath}.txt").read_text(encoding="utf-8")
    assert "Diabetes" in text, text
    for leak in ("Behrendt", "Jürgen", "1957", "K482910375", "Weserland"):
        assert leak not in text, (leak, text)
    assert doc.status == "OK", doc.reasons


def test_skew_is_measured():
    import pymupdf

    from conftest import _scan_pixmap
    from tacita.ocr import skew

    for angle in (0, 3, -7, 12, 93, 183):
        pix = _scan_pixmap(ARZTBRIEF, angle)
        doc = pymupdf.open()
        page = doc.new_page(width=pix.width * 72 / 200, height=pix.height * 72 / 200)
        page.insert_image(page.rect, pixmap=pix)
        expected = ((angle + 45) % 90) - 45
        # prerotate dreht gegen den Uhrzeigersinn, skew liefert den Winkel, der die Seite wieder gerade stellt
        assert skew(page) == pytest.approx(-expected, abs=0.6), angle


def test_a_skewed_photo_with_a_large_qr_code_is_read(workspace):
    """Der QR-Code stellt den Großteil der Tinte, die Textzeilen dürfen darin nicht untergehen."""
    import io

    import numpy as np
    import pymupdf
    import zxingcpp
    from PIL import Image

    src = pymupdf.open()
    page = src.new_page(width=595, height=842)
    for i, line in enumerate(["Patient: Behrendt, Hans-Jürgen geb. 14.06.1957", "Fall-Nr. 2026-118842",
                              "Diagnose: Diabetes mellitus Typ 2"]):
        page.insert_text((90, 80 + 16 * i), line, fontsize=11)
    qr = Image.fromarray(np.array(zxingcpp.create_barcode("x" * 120, zxingcpp.BarcodeFormat.QRCode).to_image(scale=3)))
    buf = io.BytesIO()
    qr.save(buf, "PNG")
    page.insert_image(pymupdf.Rect(380, 200, 540, 360), stream=buf.getvalue())
    pix = page.get_pixmap(dpi=170, colorspace=pymupdf.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples).rotate(12, fillcolor=255)
    a = np.asarray(img, np.float32) * np.linspace(0.75, 1.0, img.width)[None, :]  # Schatten von links
    buf = io.BytesIO()
    Image.fromarray(a.astype(np.uint8)).save(buf, "JPEG", quality=60)
    out = pymupdf.open()
    out.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=buf.getvalue())
    out.save(workspace / "Eingang" / "foto.pdf")
    doc = run(workspace).documents[0]
    text = (workspace / "Ausgang" / f"{doc.out_relpath}.txt").read_text(encoding="utf-8")
    assert "Diabetes" in text, text
    for leak in ("Behrendt", "Jürgen", "1957", "118842"):
        assert leak not in text, (leak, text)

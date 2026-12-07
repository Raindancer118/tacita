"""QR- und Strichcodes tragen oft Patientendaten (Etiketten, Medikationsplan, Überweisungsträger) und werden ganz
geschwärzt, samt der lesbaren Nummer unter einem Strichcode."""
import io
from pathlib import Path

import numpy as np
import pymupdf
import zxingcpp
from PIL import Image

from conftest import _text_page
from tacita.pipeline import run

BRIEF = """\
Laborbefund

Material: Serum, Eingang 03.11.2026
Diagnose: Diabetes mellitus Typ 2
HbA1c 7,9 %, Glukose nüchtern 142 mg/dl.
"""
QR = pymupdf.Rect(400, 60, 520, 180)
STRICH = pymupdf.Rect(60, 260, 300, 310)
NUMMER = pymupdf.Rect(60, 312, 300, 330)  # lesbare Zeile unter dem Strichcode
PID = "PID0047112"


def _code_png(text: str, fmt) -> bytes:
    img = Image.fromarray(np.array(zxingcpp.create_barcode(text, fmt).to_image(scale=4)))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def scan_with_codes(path: Path) -> Path:
    src = pymupdf.open()
    page = _text_page(src, BRIEF)
    page.insert_image(QR, stream=_code_png("Behrendt, Hans-Jürgen *14.06.1957 KV A123456789", zxingcpp.BarcodeFormat.QRCode))
    page.insert_image(STRICH, stream=_code_png(PID, zxingcpp.BarcodeFormat.Code128), keep_proportion=False)
    page.insert_text((110, 326), PID, fontsize=11)
    pix = page.get_pixmap(dpi=200)
    doc = pymupdf.open()
    out = doc.new_page(width=595, height=842)
    out.insert_image(out.rect, pixmap=pix)
    doc.save(path)
    return path


def dark_share(pdf: Path, r: pymupdf.Rect) -> float:
    pix = pymupdf.open(pdf)[0].get_pixmap(dpi=72, colorspace=pymupdf.csGRAY, clip=r)
    return sum(1 for v in pix.samples if v < 60) / len(pix.samples)


def covered(src: Path, out: Path, r: pymupdf.Rect, dpi: int = 72) -> float:
    """Anteil der Tinte im Original, die im Ergebnis unter Schwarz liegt."""
    a, b = (pymupdf.open(f)[0].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, clip=r).samples for f in (src, out))
    ink = [i for i, v in enumerate(a) if v < 128]
    return sum(1 for i in ink if b[i] < 60) / len(ink)


def _out(workspace: Path, result) -> Path:
    return workspace / "Ausgang" / f"{result.documents[0].out_relpath}.pdf"


def test_codes_and_the_number_below_are_blacked_out(workspace: Path):
    src = scan_with_codes(workspace / "Eingang" / "befund.pdf")
    result = run(workspace)
    out = _out(workspace, result)
    assert covered(src, out, QR) > 0.99
    assert covered(src, out, STRICH) > 0.99
    assert covered(src, out, NUMMER) > 0.99, "die lesbare Patientennummer unter dem Strichcode bleibt stehen"
    text = out.with_suffix(".txt").read_text(encoding="utf-8")
    assert "0047112" not in text
    assert "Diabetes" in text
    assert result.documents[0].status != "FEHLER"


def test_a_code_can_be_released_in_the_editor(workspace: Path):
    from tacita.bearbeiten import detail, save
    from tacita.config import load_settings

    src = scan_with_codes(workspace / "Eingang" / "befund.pdf")
    run(workspace)
    s = load_settings(workspace)
    boxes = detail(s, "befund.pdf")["pages"][0]["boxes"]
    codes = [b for b in boxes if b["category"] == "CODE"]
    assert len(codes) == 2
    qr = next(b for b in codes if b["rect"][0] > 0.5)  # rechts oben
    save(s, "befund.pdf", {"frei": [qr["key"]], "hinzu": []})
    result = run(workspace)
    out = _out(workspace, result)
    assert dark_share(out, QR) < 0.7, "freigegebener Code bleibt sichtbar"
    assert covered(src, out, STRICH) > 0.99


def test_codes_can_be_kept(workspace: Path):
    from tacita.config import set_option

    set_option(workspace, "codes", "behalten")
    scan_with_codes(workspace / "Eingang" / "befund.pdf")
    out = _out(workspace, run(workspace))
    assert dark_share(out, QR) < 0.7


def test_switching_the_option_redoes_finished_documents(workspace: Path):
    from tacita.config import set_option

    scan_with_codes(workspace / "Eingang" / "befund.pdf")
    run(workspace)
    set_option(workspace, "codes", "behalten")
    out = _out(workspace, run(workspace))
    assert dark_share(out, QR) < 0.7


def test_long_guard_bars_of_retail_codes_are_covered(workspace: Path):
    """EAN- und UPC-Codes haben Randstriche, die unter die übrigen Striche ragen."""
    src = workspace / "Eingang" / "packung.pdf"
    doc = pymupdf.open()
    page = _text_page(doc, BRIEF)
    ean = pymupdf.Rect(60, 260, 260, 320)
    png = Image.fromarray(np.array(zxingcpp.create_barcode("4006381333931", zxingcpp.BarcodeFormat.EAN13)
                                   .to_image(scale=3)))
    buf = io.BytesIO()
    png.save(buf, format="PNG")
    page.insert_image(ean, stream=buf.getvalue(), keep_proportion=False)
    doc.save(src)
    out = _out(workspace, run(workspace))
    assert covered(src, out, ean + (-10, -10, 10, 10), dpi=200) == 1.0

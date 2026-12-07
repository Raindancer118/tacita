"""Keine Ausgabedatei trägt Metadaten: weder im PDF (Info, XMP, Anhänge, Kommentare, Lesezeichen, Formulare, EXIF
eingebetteter Fotos) noch im Dateisystem (Änderungs- und Erstellungszeit, auch der Ordner im Ausgang)."""
import io
import os
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from conftest import ARZTBRIEF, _text_page, make_digital
from tacita.output import FIXED_MTIME
from tacita.pipeline import run
from test_formate import make_docx

SPUREN = ["Spion", "Canon", "EOS", "Kapitel Behrendt", "Geheimnotiz", "befund-anhang", "app.alert", "Behrendt-XMP",
          "Formularwert", "Kamera-Kommentar", "Praxis-Scanner", "EmbeddedFile", "/Annots", "/Outlines", "/AcroForm",
          "/JavaScript", "/Names", "/PageLabels", "/Metadata", "/Info", "/ID", "ICCBased", "Producer", "Creator"]


def _photo_with_exif() -> bytes:
    img = Image.new("RGB", (400, 300), "white")
    exif = Image.Exif()
    exif[0x010F] = "Canon"  # Hersteller
    exif[0x0110] = "EOS Spion"  # Modell
    exif[0x9286] = "Kamera-Kommentar"
    exif[0x8825] = {1: "N", 2: (53.0, 4.0, 0.0), 3: "E", 4: (8.0, 48.0, 0.0)}  # GPS: Bremen
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif, comment=b"Kamera-Kommentar")
    return buf.getvalue()


def _loaded_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = _text_page(doc, ARZTBRIEF)
    page.insert_image(pymupdf.Rect(400, 500, 560, 620), stream=_photo_with_exif())
    annot = page.add_text_annot((500, 60), "Geheimnotiz")
    annot.set_info(title="Dr. Spion")
    annot.update()
    widget = pymupdf.Widget()
    widget.field_type, widget.field_name = pymupdf.PDF_WIDGET_TYPE_TEXT, "feld"
    widget.field_value, widget.rect = "Formularwert", pymupdf.Rect(60, 700, 300, 720)
    page.add_widget(widget)
    doc.embfile_add("befund-anhang.txt", b"Anhang mit Behrendt")
    doc.set_toc([[1, "Kapitel Behrendt", 1]])
    doc.set_metadata({"author": "Dr. Spion", "creator": "Praxis-Scanner", "title": "Behrendt", "keywords": "Spion"})
    doc.set_xml_metadata("<x:xmpmeta><dc:creator>Behrendt-XMP</dc:creator></x:xmpmeta>")
    cat = doc.pdf_catalog()
    js = doc.get_new_xref()
    doc.update_object(js, "<</S/JavaScript/JS(app.alert\\('Spion'\\))>>")
    doc.xref_set_key(cat, "OpenAction", f"{js} 0 R")
    doc.save(path)
    return path


def _everything_inside(pdf: Path) -> bytes:
    """Alle Objekte und Datenströme, entpackt: was ein Werkzeug aus der Datei herauslesen könnte."""
    doc = pymupdf.open(pdf)
    parts = [pdf.read_bytes(), doc.pdf_trailer().encode()]
    for xref in range(1, doc.xref_length()):
        parts.append(doc.xref_object(xref, compressed=False).encode())
        if doc.xref_is_stream(xref):
            parts.append(doc.xref_stream_raw(xref) or b"")
            if doc.xref_get_key(xref, "Subtype")[1] != "/Image":
                parts.append(doc.xref_stream(xref) or b"")
    return b"\n".join(parts)


def _jpeg_segments(data: bytes) -> list[int]:
    """Markierungen im Kopf eines JPEG bis zum Bildbeginn (SOS)."""
    marks, i = [], 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        m = data[i + 1]
        marks.append(m)
        if m == 0xDA:
            break
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return marks


def test_no_metadata_or_hidden_content_survives(workspace: Path):
    eingang = workspace / "Eingang"
    _loaded_pdf(eingang / "brief.pdf")
    (eingang / "foto.jpg").write_bytes(_photo_with_exif())
    make_docx(eingang / "Briefe" / "2026" / "word.docx", ["Patient: Behrendt, Hans-Jürgen", "Diagnose: Diabetes"])
    result = run(workspace)
    assert all(d.status != "FEHLER" for d in result.documents), [(d.relpath, d.reasons) for d in result.documents]
    for d in result.documents:
        pdf = workspace / "Ausgang" / f"{d.out_relpath}.pdf"
        inside = _everything_inside(pdf)
        for spur in SPUREN:
            assert spur.encode() not in inside, (d.relpath, spur)
        doc = pymupdf.open(pdf)
        assert not doc.embfile_count() and not doc.get_toc() and not any(v for k, v in doc.metadata.items() if k != "format")
        for page in doc:
            assert not list(page.annots()) and not list(page.widgets())
            for img in page.get_images():
                raw = doc.xref_stream_raw(img[0])
                # nur Bildkopf und Tabellen: kein EXIF/XMP (APP1), kein Farbprofil (APP2), kein Kommentar (COM)
                assert not {0xE1, 0xE2, 0xED, 0xFE} & set(_jpeg_segments(raw)), d.relpath


def test_output_files_and_folders_carry_a_fixed_time(workspace: Path):
    (workspace / "Eingang" / "Befunde" / "2025").mkdir(parents=True)
    make_digital(workspace / "Eingang" / "Befunde" / "2025" / "brief.pdf", ARZTBRIEF)
    result = run(workspace)
    base = workspace / "Ausgang" / result.documents[0].out_relpath
    paths = [Path(f"{base}.pdf"), Path(f"{base}.txt"), workspace / "Ausgang" / "Befunde",
             workspace / "Ausgang" / "Befunde" / "2025"]
    for p in paths:
        st = os.stat(p)
        assert st.st_mtime == FIXED_MTIME, p
        if sys.platform == "win32":  # Windows führt ein eigenes Erstellungsdatum
            assert st.st_birthtime == FIXED_MTIME, p


@pytest.mark.skipif(sys.platform != "win32", reason="Erstellungszeit setzen gibt es nur unter Windows")
def test_creation_time_is_fixed_on_windows(tmp_path: Path):
    from tacita.output import fix_times

    f = tmp_path / "x.txt"
    f.write_text("x")
    fix_times(f)
    fix_times(tmp_path)
    assert os.stat(f).st_birthtime == FIXED_MTIME
    assert os.stat(tmp_path).st_birthtime == FIXED_MTIME

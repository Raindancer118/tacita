"""Eine Seite gilt nur als leer, wenn wirklich nichts darauf steht. Eine einzige Zeile reicht für einen Namen."""
import pymupdf
import pytest

from conftest import make_scan
from tacita.document import _is_blank
from tacita.pipeline import run


def _page(path):
    return pymupdf.open(path)[0]


@pytest.mark.parametrize("text", ["Patient: Hans-Jürgen Behrendt, geb. 14.06.1957", "H. Behrendt", "Dr. Hoffmann"])
def test_one_short_line_on_a_clean_scan_is_not_blank(tmp_path, text):
    p = make_scan(tmp_path / "zeile.pdf", text)
    assert not _is_blank(_page(p))


def test_white_page_and_a_few_specks_are_blank(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    doc.save(tmp_path / "weiss.pdf")
    assert _is_blank(_page(tmp_path / "weiss.pdf"))
    doc = pymupdf.open()
    page = doc.new_page()
    for x, y in [(100, 100), (400, 600), (250, 300)]:  # Staub vom Scanner
        page.draw_circle((x, y), 0.6, color=(0, 0, 0), fill=(0, 0, 0))
    doc.save(tmp_path / "staub.pdf")
    assert _is_blank(_page(tmp_path / "staub.pdf"))


def test_a_one_line_scan_gets_read(workspace):
    """Die Gegenprüfung fängt nur bekannte Namen ab. Ein unbekannter Name auf einer »leeren« Seite käme durch."""
    import hashlib

    from tacita.config import load_settings
    from tacita.pipeline import load_pages
    path = make_scan(workspace / "Eingang" / "zeile.pdf", "H. Behrendt")
    run(workspace)
    pages = load_pages(load_settings(workspace), hashlib.sha256(path.read_bytes()).hexdigest())
    assert not pages[0].blank and "ocr" in pages[0].streams
    assert "Behrendt" in " ".join(w.text for w in pages[0].streams["ocr"])

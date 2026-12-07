"""Handyfotos (HEIC) und Word-Briefe (DOCX) werden gelesen und geschwärzt wie PDFs."""
import shutil
import zipfile
from pathlib import Path

from tacita.pipeline import run

FIXTURES = Path(__file__).parent / "fixtures"

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


def make_docx(path: Path, lines: list[str]) -> Path:
    body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-'
                   'package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                   'officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{_REL}">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{_REL}"/>')
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{_W}">'
                   f"<w:body>{body}</w:body></w:document>")
    return path


def _check(workspace: Path, name: str):
    result = run(workspace)
    doc = next(d for d in result.documents if d.relpath == name)
    assert doc.status != "FEHLER", doc.reasons
    txt = (workspace / "Ausgang" / f"{doc.out_relpath}.txt").read_text(encoding="utf-8")
    assert "Behrendt" not in txt and "Diabetes" in txt, txt
    assert (workspace / "Ausgang" / f"{doc.out_relpath}.pdf").exists()


def test_an_iphone_photo_is_read_and_redacted(workspace: Path):
    shutil.copy(FIXTURES / "brief.heic", workspace / "Eingang" / "IMG_0412.HEIC")
    _check(workspace, "IMG_0412.HEIC")


def test_a_word_letter_is_read_and_redacted(workspace: Path):
    make_docx(workspace / "Eingang" / "Brief.docx",
              ["Arztbrief", "Patient: Behrendt, Hans-Jürgen", "Diagnose: Diabetes mellitus Typ 2"])
    _check(workspace, "Brief.docx")


def test_word_pages_are_a4():
    import pymupdf

    from tacita.document import open_document
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        doc = open_document(make_docx(Path(d) / "a.docx", ["Hallo"]))
        assert doc.is_pdf and abs(doc[0].rect.width - 595) < 2 and abs(doc[0].rect.height - 842) < 2
        doc.close()
        assert isinstance(doc, pymupdf.Document)


def test_a_broken_word_file_fails_alone(workspace: Path):
    (workspace / "Eingang" / "kaputt.docx").write_text("kein Word")
    _brief = workspace / "Eingang" / "brief.docx"
    make_docx(_brief, ["Patient: Behrendt, Hans-Jürgen", "Diagnose: Diabetes mellitus Typ 2"])
    docs = {d.relpath: d.status for d in run(workspace).documents}
    assert docs["kaputt.docx"] == "FEHLER"
    assert docs["brief.docx"] != "FEHLER"

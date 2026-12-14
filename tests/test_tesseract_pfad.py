"""Tesseract unter Windows ist ein MinGW-Build: Pfade mit Umlauten (Benutzer „Jürgen“, Installation unter
C:\\Users\\Jürgen\\AppData\\…) wandelt libstdc++ als UTF-8 um und bricht mit „filesystem error: Cannot convert
character sequence: Illegal byte sequence“ ab (gemeldet am 14.12.2026). Tesseract bekommt den Sprachdaten-Ordner
deshalb relativ und rein ASCII, das Arbeitsverzeichnis ist der Programmordner."""
import os
import shutil
import sys
from pathlib import Path

import pymupdf
import pytest

from tacita import ocr


def _bundle(tmp_path: Path) -> Path:
    """Tesseract wie im Release: Programm und tessdata in einem Ordner mit Umlaut im Pfad."""
    real = shutil.which("tesseract")
    if not real:
        pytest.skip("Tesseract fehlt")
    home = tmp_path / "Jürgen Müller" / "Tacita" / "tesseract"
    (home / "tessdata").mkdir(parents=True)
    exe = home / ("tesseract.exe" if os.name == "nt" else "tesseract")
    exe.symlink_to(real)
    import subprocess
    listed = subprocess.run([real, "--list-langs"], capture_output=True, text=True).stdout
    src = Path(next(line.split('"')[1] for line in listed.splitlines() if line.startswith("List of")))
    for name in ("deu", "eng", "osd"):
        if (src / f"{name}.traineddata").exists():
            (home / "tessdata" / f"{name}.traineddata").symlink_to(src / f"{name}.traineddata")
    if (src / "configs").exists():
        (home / "tessdata" / "configs").symlink_to(src / "configs")
    return exe


def test_bundled_tessdata_is_passed_relative_and_ascii(tmp_path, monkeypatch):
    monkeypatch.setenv("TESSDATA_PREFIX", str(tmp_path / "Ärger"))
    exe = _bundle(tmp_path)
    cwd, env = ocr._tesseract_umgebung(str(exe))
    assert Path(cwd) == exe.parent
    assert env["TESSDATA_PREFIX"].isascii() and not os.path.isabs(env["TESSDATA_PREFIX"])
    assert (Path(cwd) / env["TESSDATA_PREFIX"]).is_dir()


def test_system_tesseract_keeps_its_own_lookup(tmp_path, monkeypatch):
    """Ohne tessdata neben dem Programm (Linux-Paket) bleibt alles, wie Tesseract es selbst sucht. Ein
    TESSDATA_PREFIX mit Umlaut würde aber auch dort scheitern und fällt weg."""
    monkeypatch.setenv("TESSDATA_PREFIX", "C:\\Users\\Jürgen\\tessdata")
    cwd, env = ocr._tesseract_umgebung(sys.executable)
    assert cwd is None
    assert "TESSDATA_PREFIX" not in env


def test_ocr_reads_with_bundled_layout(tmp_path, monkeypatch):
    exe = _bundle(tmp_path)
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=120)
    page.insert_text((20, 60), "Befund vom Montag", fontsize=24)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(300 / 72, 300 / 72), alpha=False)
    words = ocr.ocr_pixmap(pix, "deu", 300, str(exe))
    assert "Befund" in [w.text for w in words]

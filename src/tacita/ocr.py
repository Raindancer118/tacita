"""Texterkennung mit lokalem Tesseract. Wörter kommen mit Position und Sicherheit zurück."""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass

import pymupdf


@dataclass(frozen=True)
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float = 100.0
    line: str = ""

    @property
    def rect(self) -> pymupdf.Rect:
        return pymupdf.Rect(self.x0, self.y0, self.x1, self.y1)

    def to_list(self):
        return [self.text, round(self.x0, 2), round(self.y0, 2), round(self.x1, 2), round(self.y1, 2),
                round(self.conf, 1), self.line]

    @classmethod
    def from_list(cls, v):
        return cls(v[0], v[1], v[2], v[3], v[4], v[5], v[6])


class OcrMissing(RuntimeError):
    pass


_WINDOWS_DEFAULTS = [r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                     r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"]


def tesseract_binary(configured: str | None = None) -> str:
    for cand in [configured, os.environ.get("TACITA_TESSERACT"), shutil.which("tesseract"), *_WINDOWS_DEFAULTS]:
        if cand and (shutil.which(cand) or os.path.isfile(cand)):
            return cand
    raise OcrMissing("Tesseract wurde nicht gefunden. Windows: 'winget install UB-Mannheim.TesseractOCR', "
                     "Linux: Paket 'tesseract' mit deutscher Sprache (tesseract-data-deu) installieren.")


# Bilder ohne dpi-Angabe (Handyfotos) öffnet MuPDF mit 96 dpi als riesige Seite. Mit 300 dpi gerendert
# wären das bei 48 MP über 400 Mio. Pixel, MuPDF bricht dann mit "Overly large image" ab. Mehr als
# A3 bei 400 dpi bringt der OCR nichts.
MAX_PIXELS = 30_000_000


def render_dpi(rect: pymupdf.Rect, dpi: int) -> int:
    """Gewünschte dpi, aber höchstens so viel, dass die Seite in MAX_PIXELS passt."""
    area = abs(rect)
    if not area:
        return dpi
    cap = int((MAX_PIXELS / area) ** 0.5 * 72)
    return max(1, min(dpi, cap))


def _run_tesseract(png: bytes, lang: str, dpi: int, binary: str | None) -> str:
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        [tesseract_binary(binary), "stdin", "stdout", "-l", lang, "--psm", "3", "--dpi", str(dpi), "tsv"],
        input=png, capture_output=True, env=env, timeout=300, creationflags=flags,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Tesseract-Fehler: {proc.stderr.decode(errors='replace')[:300]}")
    return proc.stdout.decode("utf-8", errors="replace")


def ocr_pixmap(pix: pymupdf.Pixmap, lang: str, dpi: int, binary: str | None = None) -> list[Word]:
    """Wörter in Pixelkoordinaten / dpi * 72, also in Punkten relativ zur Pixmap."""
    tsv = _run_tesseract(pix.tobytes("png"), lang, dpi, binary)
    scale = 72 / dpi
    words = []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
            continue
        left, top, width, height = (int(c) for c in cols[6:10])
        words.append(Word(cols[11].strip(), left * scale, top * scale, (left + width) * scale,
                          (top + height) * scale, float(cols[10]), f"{cols[2]}.{cols[3]}.{cols[4]}"))
    return words


def quality(words: list[Word]) -> float:
    """Anzahl sicher erkannter Wörter, Maß zum Vergleich von Drehrichtungen."""
    return sum(1 for w in words if w.conf >= 60 and any(c.isalnum() for c in w.text))


def ocr_page(page: pymupdf.Page, lang: str, dpi: int = 300, binary: str | None = None,
             first_rotation: int = 0) -> tuple[list[Word], int]:
    """OCR einer Seite in Seitenkoordinaten. Quer oder kopfüber eingescannte Seiten werden gedreht erkannt."""
    best_words, best_rot, best_q = None, 0, -1
    dpi = render_dpi(page.rect, dpi)
    order = [first_rotation] + [r for r in (0, 90, 270, 180) if r != first_rotation]
    for n, rot in enumerate(order):
        mat = pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(rot)
        pix = page.get_pixmap(matrix=mat)
        raw = ocr_pixmap(pix, lang, dpi, binary)
        q = quality(raw)
        if q > best_q:
            best_words, best_rot, best_q = _to_page_coords(raw, page, mat, dpi), rot, q
        avg = sum(w.conf for w in raw) / len(raw) if raw else 0
        if n == 0 and q >= 15 and avg >= 70:
            break
    return best_words or [], best_rot


def _to_page_coords(words: list[Word], page: pymupdf.Page, mat: pymupdf.Matrix, dpi: int) -> list[Word]:
    if mat.b == 0 and mat.c == 0:
        return words
    origin = (page.rect * mat).irect.tl
    inv = ~mat
    out = []
    k = dpi / 72
    for w in words:
        px = pymupdf.Rect(w.x0 * k + origin.x, w.y0 * k + origin.y, w.x1 * k + origin.x, w.y1 * k + origin.y)
        r = (px * inv).normalize()
        out.append(Word(w.text, r.x0, r.y0, r.x1, r.y1, w.conf, w.line))
    return out

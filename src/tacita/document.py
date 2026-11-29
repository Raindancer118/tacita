"""Liest PDFs und Bilder seitenweise: vorhandene Textebene und eigene OCR als getrennte Wortströme."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .ocr import Word, ocr_page

SUPPORTED = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}
ANALYSE_VERSION = 5


@dataclass
class PageData:
    index: int
    width: float
    height: float
    image_coverage: float
    blank: bool
    ocr_rotation: int = 0
    streams: dict[str, list[Word]] = field(default_factory=dict)

    def to_json(self):
        return {"index": self.index, "width": self.width, "height": self.height,
                "image_coverage": self.image_coverage, "blank": self.blank, "ocr_rotation": self.ocr_rotation,
                "streams": {k: [w.to_list() for w in v] for k, v in self.streams.items()}}

    @classmethod
    def from_json(cls, d):
        return cls(d["index"], d["width"], d["height"], d["image_coverage"], d["blank"], d["ocr_rotation"],
                   {k: [Word.from_list(w) for w in v] for k, v in d["streams"].items()})

    @property
    def ocr_words(self) -> list[Word]:
        return self.streams.get("ocr", [])

    def text_stream(self) -> str:
        """Welcher Strom die Textausgabe liefert: Textebene, wenn sie die Seite abdeckt, sonst OCR."""
        layer = [w for w in self.streams.get("layer", []) if w.text.strip()]
        ocr = self.ocr_words
        if layer and len(layer) >= 0.8 * len(ocr):
            return "layer"
        return "ocr" if ocr else "layer"


def open_document(path: Path) -> pymupdf.Document:
    doc = pymupdf.open(path)
    if doc.needs_pass and not doc.authenticate(""):
        raise ValueError("Dokument ist passwortgeschützt")
    if not doc.is_pdf:
        doc = pymupdf.open("pdf", doc.convert_to_pdf())
    return doc


def _image_coverage(page: pymupdf.Page) -> float:
    area = abs(page.rect)
    if not area:
        return 0.0
    covered = 0.0
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"]) & page.rect
        covered += abs(r)
    return min(1.0, covered / area)


def _layer_words(page: pymupdf.Page) -> list[Word]:
    # Knappe Glyphenhöhen: Rahmen so hoch wie die Schrift statt wie die ganze Zeile. Sonst decken die Balken
    # den Zeilenabstand mit ab. Die Einstellung ist global, deshalb gleich wieder zurück.
    pymupdf.TOOLS.set_small_glyph_heights(True)
    try:
        raw = page.get_text("words")
    finally:
        pymupdf.TOOLS.set_small_glyph_heights(False)
    words = []
    for x0, y0, x1, y1, text, block, line, _ in raw:
        if text.strip():
            words.append(Word(text, x0, y0, x1, y1, 100.0, f"{block}.0.{line}"))
    return words


def _is_blank(page: pymupdf.Page) -> bool:
    pix = page.get_pixmap(dpi=40, colorspace=pymupdf.csGRAY)
    ratio, _ = pix.color_topusage()
    return ratio > 0.997


def analyse(path: Path, lang: str, ocr_mode: str, dpi: int, tesseract: str | None) -> list[PageData]:
    pages = []
    with open_document(path) as doc:
        for page in doc:
            layer = _layer_words(page)
            coverage = _image_coverage(page)
            blank = _is_blank(page)
            data = PageData(page.number, page.rect.width, page.rect.height, coverage, blank)
            data.streams["layer"] = layer
            # OCR immer, wenn Bildanteile da sind oder die Textebene dünn ist: so fallen unvollständige
            # oder fehlerhafte OCR-Ebenen von Scannern nicht ins Gewicht.
            needs_ocr = ocr_mode == "immer" or coverage > 0.05 or len(layer) < 20
            if needs_ocr and not blank:
                data.streams["ocr"], data.ocr_rotation = ocr_page(page, lang, dpi, tesseract)
            pages.append(data)
    return pages

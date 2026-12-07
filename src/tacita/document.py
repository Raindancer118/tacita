"""Liest PDFs und Bilder seitenweise: vorhandene Textebene und eigene OCR als getrennte Wortströme."""
from __future__ import annotations

import functools
import io
import os
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import taetigkeit
from .ocr import MAX_PIXELS, Word, ocr_page

SUPPORTED = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic", ".heif", ".docx"}
_HEIF = {".heic", ".heif"}  # kennt MuPDF nicht, liest Pillow mit pi-heif
A4 = (595.28, 841.89)
ANALYSE_VERSION = 10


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


class UnreadablePage(ValueError):
    """Eine Seite lässt sich nicht vollständig lesen. Der Text geht so, wie er ist, an den Nutzer."""


def fehlertext(e: BaseException) -> str:
    """Fehler für die App: bekannte als verständlicher Satz, unbekannte mit Typ für die Fehlersuche."""
    if isinstance(e, UnreadablePage):
        return str(e)
    if "Overly large image" in str(e):
        return "Ein Bild im Dokument ist zu groß zum Lesen"
    return f"{type(e).__name__}: {e}"


def check_mupdf(page_number: int) -> None:
    """MuPDF meldet zu große Bilder beim Zeichnen nur als Warnung und lässt sie weg. Die Seite wäre dann leer
    und der Lauf trotzdem OK, deshalb wird daraus ein Fehler."""
    if "Overly large image" in pymupdf.TOOLS.mupdf_warnings(reset=True):
        raise UnreadablePage(f"Seite {page_number + 1}: ein Bild darin ist zu groß zum Lesen")


def open_document(path: Path) -> pymupdf.Document:
    suffix = Path(path).suffix.lower()
    if suffix in _HEIF or suffix != ".pdf" and _image_pixels(path) > MAX_PIXELS:
        return pymupdf.open("pdf", _image_pdf(*_stamp(path)))
    doc = pymupdf.open(path)
    if suffix == ".docx":
        doc.layout(width=A4[0], height=A4[1])  # MuPDF setzt Word-Text sonst auf 400 × 600 pt
    if doc.needs_pass and not doc.authenticate(""):
        raise UnreadablePage("Dokument ist passwortgeschützt")
    if doc.is_pdf:
        _shrink_jpx(doc)
    if not doc.is_pdf:
        try:
            doc = pymupdf.open("pdf", doc.convert_to_pdf())
        except Exception:
            # MuPDF lehnt Bilder ab etwa 500 MP schon beim Dekodieren ab (z. B. A4 mit 2400 dpi)
            doc.close()
            doc = pymupdf.open("pdf", _image_pdf(*_stamp(path)))
    return doc


def _shrink_jpx(doc: pymupdf.Document) -> None:
    """JPEG-2000-Bilder über MAX_PIXELS im geöffneten Dokument verkleinert ersetzen. MuPDF dekodiert JPX immer in
    voller Größe (bei 1200-dpi-Farbscans mehrere GB) und lässt das Bild ab etwa 2 GB einfach weg. JPEG 2000
    speichert Auflösungsstufen, Pillow liest direkt eine kleinere (reduce), das kostet unter einer Sekunde."""
    done = set()
    for page in doc:
        for xref, _smask, w, h, _bpc, _cs, _alt, _name, filt, *_ in page.get_images(full=True):
            if xref in done or filt != "JPXDecode" or w * h <= MAX_PIXELS:
                continue
            done.add(xref)
            try:
                with taetigkeit.schritt(f"Verkleinert ein sehr großes Bild auf Seite {page.number + 1}"):
                    pix = _jpx_pixmap(doc.xref_stream_raw(xref), w, h)
            except Exception:
                continue  # dann versucht es MuPDF selbst, check_mupdf meldet ein Scheitern
            page.replace_image(xref, pixmap=pix)


def _jpx_pixmap(raw: bytes, w: int, h: int) -> pymupdf.Pixmap:
    Image, _ = _pillow()
    factor = 0
    while (w >> factor) * (h >> factor) > MAX_PIXELS:
        factor += 1
    while True:  # mehr Stufen, als die Datei hat, lehnt OpenJPEG ab: dann die größte vorhandene
        try:
            im = Image.open(io.BytesIO(raw))
            im.reduce = factor
            im.load()
            break
        except Exception:
            if factor == 0:
                raise
            factor -= 1
    im = _eight_bit(im, Image)
    if im.width * im.height > MAX_PIXELS:
        k = (im.width * im.height / MAX_PIXELS) ** 0.5
        im = im.resize((max(1, int(im.width / k)), max(1, int(im.height / k))), Image.Resampling.LANCZOS)
    if im.mode not in ("L", "RGB"):
        im = im.convert("L" if im.mode == "1" else "RGB")
    cs = pymupdf.csGRAY if im.mode == "L" else pymupdf.csRGB
    return pymupdf.Pixmap(cs, im.width, im.height, im.tobytes(), 0)


def _stamp(path: Path) -> tuple[str, int, int]:
    st = os.stat(path)
    return str(path), st.st_mtime_ns, st.st_size


def _pillow():
    from PIL import Image, ImageSequence

    Image.MAX_IMAGE_PIXELS = None  # eigene Scans: die Warnung vor Dekompressionsbomben wäre ein Fehlalarm
    try:
        import pi_heif
        pi_heif.register_heif_opener()  # dreht nach der Kamera-Lage, wie das Foto auf dem Handy aussieht
    except ImportError:
        pass
    return Image, ImageSequence


def _image_pixels(path: Path) -> int:
    """Größtes Bild der Datei laut Kopfdaten, ohne zu dekodieren. 0, wenn Pillow die Datei nicht kennt."""
    Image, ImageSequence = _pillow()
    try:
        with Image.open(path) as img:
            return max(f.width * f.height for f in ImageSequence.Iterator(img))
    except Exception:
        return 0


@functools.lru_cache(maxsize=2)
def _image_pdf(path: str, _mtime: int, _size: int) -> bytes:
    """Bild über Pillow lesen, je Bild auf MAX_PIXELS verkleinern, mit unveränderter Seitengröße als PDF.
    Mehr Pixel kann die OCR ohnehin nicht nutzen (render_dpi). Zwischengespeichert, weil Analyse,
    Live-Ansicht und Ausgabe dieselbe Datei nacheinander öffnen und das Dekodieren teuer ist."""
    with taetigkeit.schritt("Liest ein sehr großes Bild ein und verkleinert es"):
        return _image_pdf_bytes(path)


def _image_pdf_bytes(path: str) -> bytes:
    Image, ImageSequence = _pillow()
    out = pymupdf.open()
    with Image.open(path) as img:
        for frame in ImageSequence.Iterator(img):
            dpi_x, dpi_y = (float(d) or 96.0 for d in frame.info.get("dpi") or (96, 96))  # 96 wie MuPDF
            page = out.new_page(width=frame.width / dpi_x * 72, height=frame.height / dpi_y * 72)
            im = frame
            factor = (im.width * im.height / MAX_PIXELS) ** 0.5
            if factor > 1 and img.format == "JPEG":  # dekodiert gleich verkleinert (1/2 bis 1/8), spart Speicher
                im.draft(im.mode, (int(im.width / factor) + 1, int(im.height / factor) + 1))
                factor = (im.width * im.height / MAX_PIXELS) ** 0.5
            im = _eight_bit(im, Image)
            if factor > 1:
                im = im.resize((max(1, int(im.width / factor)), max(1, int(im.height / factor))),
                               Image.Resampling.LANCZOS, reducing_gap=3.0)
            if im.mode not in ("L", "RGB"):
                im = im.convert("L" if im.mode == "1" else "RGB")
            cs = pymupdf.csGRAY if im.mode == "L" else pymupdf.csRGB
            page.insert_image(page.rect, pixmap=pymupdf.Pixmap(cs, im.width, im.height, im.tobytes(), 0))
    data = out.tobytes(deflate=True)
    out.close()
    return data


def _eight_bit(im, Image):
    """1, L, RGB und CMYK bleiben, wie sie sind. 16-Bit-Scans werden auf ihren Wertebereich gestreckt (ein
    convert("L") schneidet bei 255 ab, das Papier und hellgrauer Text wären gleich weiß). Transparentes kommt
    auf weißes Papier statt auf Schwarz."""
    if im.mode in ("1", "L", "RGB", "CMYK"):
        return im
    if im.mode.startswith("I") or im.mode == "F":
        im = im.convert("I") if im.mode != "F" else im
        lo, hi = im.getextrema()
        span = (hi - lo) or 1
        return im.point(lambda v: (v - lo) * 255 / span).convert("L")
    im = im.convert("RGBA")
    paper = Image.new("RGB", im.size, (255, 255, 255))
    paper.paste(im, mask=im.getchannel("A"))
    return paper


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
    """Leer heißt: praktisch keine Tinte. Früher galt eine Seite schon bei 99,7 % gleicher Farbe als leer, eine
    einzelne Zeile wie »H. Behrendt« blieb so ungelesen und ungeschwärzt. Jetzt zählen dunkle Pixel, ein paar
    Staubkörner vom Scanner bleiben darunter."""
    pix = page.get_pixmap(dpi=50, colorspace=pymupdf.csGRAY)
    ratio, _ = pix.color_topusage()
    if ratio < 0.99:
        return False
    dark = sum(1 for b in pix.samples if b < 160)
    return dark < 8


def analyse(path: Path, lang: str, ocr_mode: str, dpi: int, tesseract: str | None) -> list[PageData]:
    pages = []
    with open_document(path) as doc:
        pymupdf.TOOLS.mupdf_warnings(reset=True)
        for page in doc:
            taetigkeit.melde(f"Liest Seite {page.number + 1} von {len(doc)}")
            layer = _layer_words(page)
            coverage = _image_coverage(page)
            blank = _is_blank(page)
            data = PageData(page.number, page.rect.width, page.rect.height, coverage, blank)
            data.streams["layer"] = layer
            # OCR immer, wenn Bildanteile da sind oder die Textebene dünn ist: so fallen unvollständige
            # oder fehlerhafte OCR-Ebenen von Scannern nicht ins Gewicht.
            needs_ocr = ocr_mode == "immer" or coverage > 0.05 or len(layer) < 20
            if needs_ocr and not blank:
                taetigkeit.melde(f"Texterkennung Seite {page.number + 1} von {len(doc)}")
                data.streams["ocr"], data.ocr_rotation = ocr_page(page, lang, dpi, tesseract)
            check_mupdf(page.number)
            pages.append(data)
    return pages

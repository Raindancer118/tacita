"""Texterkennung mit lokalem Tesseract. Wörter kommen mit Position und Sicherheit zurück."""
from __future__ import annotations

import os
import shutil
import subprocess
from contextlib import nullcontext
from dataclasses import dataclass

import pymupdf

from . import taetigkeit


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


def _tesseract_umgebung(exe: str) -> tuple[str | None, dict]:
    """Arbeitsverzeichnis und Umgebung für einen Tesseract-Aufruf. Der Windows-Build (MinGW) liest Pfade als UTF-8,
    ein Umlaut im Installationspfad (C:\\Users\\Jürgen\\…) oder in TESSDATA_PREFIX bricht jeden Lauf mit
    „Cannot convert character sequence“ ab. Liegt tessdata neben dem Programm, bekommt Tesseract den Ordner deshalb
    relativ zum Programmordner, den es nie selbst als Pfad sieht."""
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    if not env.get("TESSDATA_PREFIX", "").isascii():
        env.pop("TESSDATA_PREFIX")
    home = os.path.dirname(os.path.abspath(shutil.which(exe) or exe))
    if os.path.isdir(os.path.join(home, "tessdata")):
        env["TESSDATA_PREFIX"] = "tessdata"
        return home, env
    return None, env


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
    exe = tesseract_binary(binary)
    cwd, env = _tesseract_umgebung(exe)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        [exe, "stdin", "stdout", "-l", lang, "--psm", "3", "--dpi", str(dpi), "tsv"],
        input=png, capture_output=True, env=env, cwd=cwd, timeout=300, creationflags=flags,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Tesseract-Fehler: {proc.stderr.decode(errors='replace')[:300]}")
    return proc.stdout.decode("utf-8", errors="replace")


def ocr_pixmap(pix: pymupdf.Pixmap, lang: str, dpi: int, binary: str | None = None) -> list[Word]:
    """Wörter in Pixelkoordinaten / dpi * 72, also in Punkten relativ zur Pixmap."""
    # Grau statt Farbe: Tesseract rechnet ohnehin in Graustufen um, das PNG ist ein Drittel so groß und schneller
    # kodiert und gelesen. Die Wörter bleiben gleich (gemessen an MultiGraSCCo-Scans).
    if pix.colorspace is not None and pix.colorspace.n != 1:
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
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


def _good(words: list[Word]) -> bool:
    avg = sum(w.conf for w in words) / len(words) if words else 0
    return quality(words) >= 15 and avg >= 70


def enhance(pix: pymupdf.Pixmap, strong: bool) -> pymupdf.Pixmap:
    """Graustufen für die OCR bei Schatten, Rauschen oder wenig Kontrast. Der Hintergrund wird geschätzt (Schrift
    per Maximumfilter entfernt, weich gezeichnet) und herausgerechnet, das gleicht ungleichmäßige Ausleuchtung aus.
    strong zeichnet vorher weich und filtert kräftiger, das hilft bei Rauschen, kostet aber feine Schrift.
    Gleiche Größe wie pix, die Wortkoordinaten bleiben gültig."""
    import numpy as np
    from PIL import Image, ImageFilter

    gray = pix if pix.colorspace and pix.colorspace.n == 1 and not pix.alpha else pymupdf.Pixmap(pymupdf.csGRAY, pix)
    if gray.alpha:
        gray = pymupdf.Pixmap(gray, 0)
    g = Image.frombytes("L", (gray.width, gray.height), gray.samples)
    k = max(1, max(g.size) // 500)
    small = g.resize((max(1, g.width // k), max(1, g.height // k)), Image.Resampling.BOX)
    background = small.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(4)).resize(
        g.size, Image.Resampling.BILINEAR)
    if strong:
        g = g.filter(ImageFilter.GaussianBlur(1.5))
    a = np.asarray(g, np.float32) / np.maximum(np.asarray(background, np.float32), 1) * 255
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(5 if strong else 3))
    a = np.asarray(im, np.float32)
    lo, hi = np.percentile(a, (0.5, 99.5))
    out = np.clip((a - lo) / max(float(hi - lo), 1.0) * 255, 0, 255).astype(np.uint8)
    return pymupdf.Pixmap(pymupdf.csGRAY, g.width, g.height, out.tobytes(), 0)


def ocr_best(pix: pymupdf.Pixmap, lang: str, dpi: int, binary: str | None = None) -> list[Word]:
    """OCR, bei schwachem Ergebnis noch einmal auf aufbereitetem Bild (erst leicht, dann kräftig). Es gewinnt die
    beste Lesequalität. Saubere Seiten kostet das nichts."""
    best = ocr_pixmap(pix, lang, dpi, binary)
    for strong in (False, True):
        if _good(best):
            break
        with taetigkeit.schritt("Schwer lesbare Seite: bereitet das Bild " + ("kräftig " if strong else "")
                                + "auf und liest neu"):
            words = ocr_pixmap(enhance(pix, strong), lang, dpi, binary)
        if quality(words) > quality(best):
            best = words
    return best


def quality(words: list[Word]) -> float:
    """Anzahl sicher erkannter Wörter, Maß zum Vergleich von Drehrichtungen."""
    return sum(1 for w in words if w.conf >= 60 and any(c.isalnum() for c in w.text))


MAX_SKEW = 20.0  # Grad. Schiefer legt niemand ein Blatt auf, darüber sind es eher Zeichnungen oder Tabellen


def skew(page: pymupdf.Page) -> float:
    """Winkel in Grad, um den die Seite (per Matrix.prerotate) gedreht werden muss, damit die Zeilen waagerecht oder
    senkrecht liegen. Gesucht wird der Winkel, bei dem die Tinte die schärfsten Zeilen bildet (Projektionsprofil),
    Tesseract selbst gleicht nur wenige Grad aus. 0, wenn zu wenig Tinte da ist."""
    import numpy as np

    pix = enhance(page.get_pixmap(dpi=render_dpi(page.rect, 100), colorspace=pymupdf.csGRAY, alpha=False),
                  strong=False)
    ink = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width) < 128
    # Dichte Flächen (QR-Codes, Logos, Fotos) ausblenden: ihr Muster kann schräg schärfer wirken als die Zeilen
    c = 8
    h, w = ink.shape[0] // c, ink.shape[1] // c
    if h >= 3 and w >= 3:
        density = np.pad(ink[:h * c, :w * c].reshape(h, c, w, c).mean(axis=(1, 3)), 1)
        around = sum(density[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)) / 9
        ink = ink.copy()
        ink[:h * c, :w * c] &= ~np.kron(around > 0.3, np.ones((c, c), bool))
    ys, xs = np.nonzero(ink)
    if len(xs) < 300:
        return 0.0
    if len(xs) > 60000:
        pick = np.random.default_rng(0).choice(len(xs), 60000, replace=False)
        xs, ys = xs[pick], ys[pick]
    xs, ys = xs.astype(np.float64), ys.astype(np.float64)

    def sharpness(deg: float) -> float:
        a = np.radians(deg)
        best = 0.0
        for proj in (xs * np.sin(a) + ys * np.cos(a), xs * np.cos(a) - ys * np.sin(a)):  # Zeilen, Spalten
            # Sprünge zwischen benachbarten Bildzeilen (Postl): bleibt scharf, auch wenn ein QR-Code oder Logo
            # den Großteil der Tinte stellt und nur wenige Textzeilen da sind
            jumps = np.diff(np.bincount((proj - proj.min()).astype(np.int64)).astype(np.float64))
            best = max(best, float(np.dot(jumps, jumps)))
        return best

    coarse = max(np.arange(-MAX_SKEW, MAX_SKEW + 0.01, 0.5), key=sharpness)
    fine = max(np.arange(coarse - 0.5, coarse + 0.51, 0.1), key=sharpness)
    return round(float(fine), 1) if abs(fine) >= 1 else 0.0  # weniger gleicht Tesseract selbst aus


def orientation(page: pymupdf.Page, binary: str | None = None, tilt: float = 0.0) -> int | None:
    """Drehung, die die Seite aufrecht stellt, laut Tesseract-OSD. None, wenn OSD unsicher ist, zu wenig Text
    findet oder osd.traineddata fehlt. Die Lesequalität taugt dafür nicht: Tesseract liest auch um 90° gedrehte
    Zeilen fast fehlerfrei. tilt stellt eine schiefe Seite vorher gerade, schief rät OSD oft eine falsche Lage."""
    with taetigkeit.schritt(f"Erkennt die Lage von Seite {page.number + 1}"):
        dpi = render_dpi(page.rect, 150)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(tilt),
                              colorspace=pymupdf.csGRAY, alpha=False)
        # Erst roh, bei Schatten oder Rauschen findet OSD oft erst auf dem aufbereiteten Bild genug Text
        for image in (pix, enhance(pix, strong=False)):
            found = _osd(image, dpi, binary)
            if found is not None:
                return found
        return None


def _osd(pix: pymupdf.Pixmap, dpi: int, binary: str | None) -> int | None:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        exe = tesseract_binary(binary)
        cwd, env = _tesseract_umgebung(exe)
        proc = subprocess.run([exe, "stdin", "stdout", "--psm", "0", "--dpi", str(dpi)],
                              input=pix.tobytes("png"), capture_output=True, timeout=120, creationflags=flags,
                              env=env, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired):
        return None
    info = dict(line.split(":", 1) for line in proc.stdout.decode(errors="replace").splitlines() if ":" in line)
    try:
        rotate, confidence = int(info["Rotate"]), float(info["Orientation confidence"])
    except (KeyError, ValueError):
        return None
    return rotate % 360 if confidence >= 2 and rotate % 90 == 0 else None


def _horizontal(words: list[Word]) -> bool:
    """Liegen die Wörter waagerecht? Bei 90° gedrehten Seiten liest Tesseract zwar gut, die Rahmen sind aber hochkant."""
    ratios = sorted((w.x1 - w.x0) / max(w.y1 - w.y0, 1e-6) for w in words if len(w.text) >= 4)
    return bool(ratios) and ratios[len(ratios) // 2] > 1.5


def ocr_page(page: pymupdf.Page, lang: str, dpi: int = 300, binary: str | None = None) -> tuple[list[Word], int]:
    """OCR einer Seite in Seitenkoordinaten. Quer oder kopfüber eingescannte Seiten werden gedreht erkannt."""
    dpi = render_dpi(page.rect, dpi)

    def read(rot: float) -> tuple[list[Word], pymupdf.Matrix]:
        mat = pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(rot)
        # gleich grau rendern: spart das Umrechnen in ocr_pixmap
        return ocr_best(page.get_pixmap(matrix=mat, colorspace=pymupdf.csGRAY, alpha=False), lang, dpi, binary), mat

    # Schief eingelegt oder fotografiert: erst gerade stellen. Schief liest Tesseract ab etwa 5° Zeilen nur
    # bruchstückhaft, aber mit hoher Sicherheit, und auch die Lageerkennung rät dann falsch. Die Wörter werden zurück
    # in die schiefe Seite gerechnet, ihre Rahmen umschließen das schräge Wort ganz.
    tilt = skew(page)
    # Die meisten Seiten liegen richtig: (gerade gestellt) gut lesbar und waagerecht heißt aufrecht
    step = taetigkeit.schritt(f"Seite liegt {abs(tilt):.0f}° schief: stellt sie zum Lesen gerade") if tilt \
        else nullcontext()
    with step:
        upright, upright_mat = read(tilt)
    if _good(upright) and _horizontal(upright):
        return _to_page_coords(upright, page, upright_mat, dpi), 0
    first = orientation(page, binary, tilt) or 0
    # Ohne verlässliche OSD die übrigen Lagen durchprobieren, damit wenigstens der Text vollständig wird
    order = [first] + [r for r in (0, 90, 270, 180) if r != first]
    best_words, best_rot, best_q = None, 0, -1
    for n, rot in enumerate(order):
        if rot == 0:
            raw, mat = upright, upright_mat  # schon gelesen
        else:
            step = taetigkeit.schritt(f"Lage unklar: liest die Seite um {rot}° gedreht") if n else nullcontext()
            with step:
                raw, mat = read(rot + tilt)
        q = quality(raw)
        if q > best_q:
            best_words, best_rot, best_q = _to_page_coords(raw, page, mat, dpi), rot, q
        if n == 0 and _good(raw):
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

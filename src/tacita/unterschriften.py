"""Handschriftliche Unterschriften und Stempel finden und schwärzen.

Tinte, die zu keinem gelesenen Wort gehört, wird zu Flecken zusammengefasst (ink_marks). Als Unterschrift gilt ein
Fleck unter einer Grußformel, neben einem Namen oder bei »Unterschrift«/»gez.«. So bleiben Zeichnungen, Kurven und
Logos im Befund stehen. Der Balken deckt auch Wörter ab, die die Unterschrift kreuzt: dort liest die Texterkennung
den gedruckten Namen oft verstümmelt, und die Erkennung findet ihn nicht."""
from __future__ import annotations

import re
from collections import deque

import pymupdf

from .ocr import Word, enhance, render_dpi
from .textnorm import plain

LABEL = "[UNTERSCHRIFT]"
DPI = 100
CELL_MM = 2.0
MM = 72 / 25.4

_GRUSS = re.compile(r"gru(e|u)?(ss|s|b)|hochachtungsvoll|regards|sincerely|faithfully|^mfg$")
_HINWEIS = re.compile(r"^(unterschrift|gez|signature|signed|stempel)")


def _is_text(w: Word) -> bool:
    """Gelesener Text, auch unsicher gelesener (verrauschte Scans). Kritzel liest Tesseract als Zeichensalat
    mit kaum Buchstaben oder sehr geringer Sicherheit."""
    alnum = sum(c.isalnum() for c in w.text)
    wordlike = alnum >= 0.6 * len(w.text)
    return alnum >= 1 and (w.conf >= 60 or wordlike and (w.conf >= 25 or alnum >= 5))


def ink_marks(page: pymupdf.Page, words: list[Word]) -> list[list[float]]:
    """Flecken aus Tinte, die kein gelesenes Wort ist, in Seitenkoordinaten. Ein Raster aus 2-mm-Zellen ersetzt
    die Bildverarbeitungsbibliothek: belegte Zellen mit bis zu 4 mm Lücke gehören zum selben Fleck."""
    import numpy as np

    dpi = render_dpi(page.rect, DPI)
    k = dpi / 72
    pix = enhance(page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False), strong=False)
    ink = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width) < 110
    ink = ink.copy()
    ox, oy = page.rect.x0, page.rect.y0
    for w in words:
        if not _is_text(w):
            continue
        pad = 0.35 * (w.y1 - w.y0)  # Ober- und Unterlängen ragen bei knappen Glyphenrahmen heraus
        x0, x1 = int((w.x0 - ox - 1) * k), int((w.x1 - ox + 1) * k) + 1
        y0, y1 = int((w.y0 - oy - pad) * k), int((w.y1 - oy + pad) * k) + 1
        ink[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = False

    c = max(2, round(CELL_MM / 25.4 * dpi))
    h, w = ink.shape[0] // c, ink.shape[1] // c
    if not h or not w:
        return []
    counts = ink[:h * c, :w * c].reshape(h, c, w, c).sum(axis=(1, 3))
    busy = counts >= max(4, c * c // 12)
    seen = np.zeros_like(busy)
    marks = []
    reach = 2
    for y, x in zip(*np.nonzero(busy)):
        if seen[y, x]:
            continue
        seen[y, x] = True
        queue, cells = deque([(y, x)]), []
        while queue:
            cy, cx = queue.popleft()
            cells.append((cy, cx))
            for ny in range(max(0, cy - reach), min(h, cy + reach + 1)):
                for nx in range(max(0, cx - reach), min(w, cx + reach + 1)):
                    if busy[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        queue.append((ny, nx))
        ys, xs = [p[0] for p in cells], [p[1] for p in cells]
        r = pymupdf.Rect(min(xs) * c / k + ox, min(ys) * c / k + oy, (max(xs) + 1) * c / k + ox,
                         (max(ys) + 1) * c / k + oy)
        total = int(sum(counts[p] for p in cells))
        if (r.width >= 12 * MM and r.height >= 5 * MM and r.height <= 60 * MM
                and r.width <= 0.6 * page.rect.width and total >= 60):
            marks.append([round(v, 2) for v in r])
    return marks


def _lines(words: list[Word]) -> list[tuple[str, pymupdf.Rect]]:
    by_line: dict[str, list[Word]] = {}
    for w in words:
        by_line.setdefault(w.line, []).append(w)
    out = []
    for ws in by_line.values():
        r = pymupdf.Rect(ws[0].rect)
        for w in ws[1:]:
            r |= w.rect
        out.append((" ".join(w.text for w in ws), r))
    return out


def _zones(page, findings) -> list[pymupdf.Rect]:
    """Wo eine Unterschrift stehen darf: unter einer Grußformel, an einem Namen, bei »Unterschrift«/»gez.«."""
    zones = []
    words = page.streams.get(page.text_stream(), [])
    width = page.width
    for text, r in _lines(words):
        if len(text.split()) <= 6 and _GRUSS.search(plain(text)):
            zones.append(pymupdf.Rect(0, r.y0 - 4, width, r.y1 + 70 * MM))
    for w in words:
        if _HINWEIS.match(plain(w.text)):
            zones.append(pymupdf.Rect(w.x0 - 40 * MM, w.y0 - 30 * MM, w.x1 + 60 * MM, w.y1 + 30 * MM))
    for f in findings:
        if f.page != page.index or f.category != "PERSON":
            continue
        fw = page.streams.get(f.stream, [])
        for i in f.words:
            if i < len(fw):
                zones.append(fw[i].rect + (-10 * MM, -14 * MM, 10 * MM, 14 * MM))
    return zones


def signature_boxes(pages, findings, marks: dict[int, list[list[float]]]) -> list[tuple[str, object]]:
    """(Schlüssel, Box) je Unterschrift. Der Schlüssel bleibt gleich, solange die Seite gleich aussieht."""
    from .output import Box

    out = []
    for page in pages:
        zones = _zones(page, findings)
        if not zones:
            continue
        all_words = [w for ws in page.streams.values() for w in ws]
        for m in marks.get(page.index, []):
            r = pymupdf.Rect(m)
            centre = pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)
            if not any(z.contains(centre) or abs(z & r) > 0.3 * abs(r) for z in zones):
                continue
            box = r + (-3, -3, 3, 3)
            for w in all_words:  # gekreuzte Wörter mit abdecken, verstümmelte Namen eingeschlossen
                hit = abs(w.rect & box)
                if hit and hit >= 0.3 * abs(w.rect):
                    box |= w.rect
            out.append((f"sig:{page.index}:{round(m[0])}:{round(m[1])}", Box(page.index, box, LABEL)))
    return out

"""QR-, Data-Matrix- und Strichcodes finden. Sie tragen oft Patientendaten (Etiketten, Medikationsplan,
Überweisungsträger), die keine Texterkennung sieht. Geschwärzt wird jeder Code, den zxing-cpp liest, samt der
lesbaren Zeile daneben, die denselben Inhalt wiederholt."""
from __future__ import annotations

import re

import pymupdf

from .ocr import Word, render_dpi

LABEL = "[CODE]"
DPI = 300  # schmale Strichcodes auf Etiketten brauchen die volle Scanauflösung
PAD = 4  # pt, Ruhezone und Ränder unscharfer Scans


def _alnum(text: str) -> str:
    return re.sub(r"[\W_]", "", text).upper()


def find_codes(page: pymupdf.Page, words: list[Word]) -> list[list[float]]:
    """Rechtecke in Seitenkoordinaten: je Code dessen Fläche plus nahe Wörter, die im Code-Inhalt vorkommen.
    Der Inhalt selbst wird nicht gespeichert."""
    import numpy as np
    import zxingcpp

    dpi = render_dpi(page.rect, DPI)
    k = dpi / 72
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
    ox, oy = page.rect.x0, page.rect.y0
    out = []
    for code in zxingcpp.read_barcodes(img):
        pts = [code.position.top_left, code.position.top_right, code.position.bottom_right, code.position.bottom_left]
        r = pymupdf.Rect(min(p.x for p in pts) / k + ox, min(p.y for p in pts) / k + oy,
                         max(p.x for p in pts) / k + ox, max(p.y for p in pts) / k + oy) + (-PAD, -PAD, PAD, PAD)
        if code.format & zxingcpp.BarcodeFormat.AllLinear:
            # Randstriche von EAN und UPC ragen über die gemeldete Höhe hinaus
            r += (0, -0.15 * r.height, 0, 0.15 * r.height)
        content = _alnum(code.text)
        near = r + (-r.width / 2, -r.height, r.width / 2, r.height)
        for w in words:
            t = _alnum(w.text)
            if len(t) >= 3 and t in content and near.intersects(w.rect):
                r |= w.rect + (-1, -1, 1, 1)
        out.append([round(v, 2) for v in r])
    return out


def code_boxes(pages, codes: dict[int, list[list[float]]]) -> list[tuple[str, object]]:
    """(Schlüssel, Box) je Code. Der Schlüssel bleibt gleich, solange die Seite gleich aussieht."""
    from .output import Box

    return [(f"code:{p}:{round(r[0])}:{round(r[1])}", Box(p, pymupdf.Rect(r), LABEL))
            for p, rects in codes.items() for r in rects]

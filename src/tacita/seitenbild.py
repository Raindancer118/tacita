"""Experimentell: das Sprachmodell sieht die Seite als Bild und meldet Stellen, die keine Texterkennung findet
(Handschrift, Stempel, Fotos). Seine Kästen kommen in Tausendsteln des Bildes und werden hier zu Rechtecken auf der
PDF-Seite."""
from __future__ import annotations

import pymupdf

LABEL = "[BILD]"
LANGE_SEITE = 1344  # Pixel; Bild-Projektoren skalieren größere Bilder ohnehin herunter


def seite_als_bild(page: pymupdf.Page, rotation: int = 0) -> tuple[bytes, float, float, pymupdf.Matrix]:
    """PNG der aufrecht gedrehten Seite, Bildgröße und die Matrix zurück in Seitenkoordinaten."""
    z = LANGE_SEITE / max(page.rect.width, page.rect.height)
    mat = pymupdf.Matrix(z, z).prerotate(rotation)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    # Gedreht liegt das Bild im negativen Bereich, get_pixmap schiebt es zurück. Die Umkehrung muss das mitmachen.
    # Breite und Höhe ungerundet, damit Kästen bis zum Rand nicht um ein Pixel danebenliegen.
    r = page.rect.transform(mat)
    full = mat * pymupdf.Matrix(1, 0, 0, 1, -r.x0, -r.y0)
    return pix.tobytes("png"), r.width, r.height, ~full


def in_seite(box: list[int], w: float, h: float, inv: pymupdf.Matrix) -> list[float]:
    a = pymupdf.Point(box[0] * w / 1000, box[1] * h / 1000) * inv
    b = pymupdf.Point(box[2] * w / 1000, box[3] * h / 1000) * inv
    r = pymupdf.Rect(a, b).normalize()
    return [round(v, 2) for v in r]


def bild_boxes(bild: dict) -> list[tuple[str, object]]:
    """(Schlüssel, Box) je Kasten, Schlüssel wie bei Codes und Unterschriften für die Freigabe im Editor."""
    from .output import Box
    return [(f"bild:{p}:{round(r[0])}:{round(r[1])}", Box(int(p), pymupdf.Rect(r), LABEL))
            for p, rects in bild.items() for r in rects]

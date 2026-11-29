"""Bilder und Markierungen für die Live-Ansicht der App, schon während Lesen und KI-Erkennung.

Alles liegt im internen Ordner (.tacita/vorschau), nie im Ausgang."""
from __future__ import annotations

from pathlib import Path

import pymupdf

from .detect import Finding
from .document import PageData, open_document

DPI = 150


def _frame(width: float, height: float, rotation: int) -> tuple[pymupdf.Matrix, pymupdf.Rect]:
    mat = pymupdf.Matrix(1, 1).prerotate(rotation)
    return mat, pymupdf.Rect(0, 0, width, height) * mat


def page_images(src: Path, pages: list[PageData], folder: Path) -> list[dict]:
    """Jede Seite aufrecht gedreht als PNG, wie sie später geschwärzt herauskommt."""
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    with open_document(src) as doc:
        for p in pages:
            mat = pymupdf.Matrix(DPI / 72, DPI / 72).prerotate(p.ocr_rotation)
            path = folder / f"live_{p.index}.png"
            if not path.exists():
                doc[p.index].get_pixmap(matrix=mat, alpha=False).save(path)
            out.append({"page": p.index, "image": str(path.resolve()), "boxes": []})
    return out


def finding_boxes(pages: list[PageData], findings: list[Finding]) -> dict[int, list[list]]:
    """Funde als Rechtecke relativ zur (gedrehten) Seite, 0..1, je Zeile ein Rechteck."""
    out: dict[int, list[list]] = {}
    for f in findings:
        if f.page >= len(pages):
            continue
        p = pages[f.page]
        words = p.streams.get(f.stream, [])
        mat, bounds = _frame(p.width, p.height, p.ocr_rotation)
        by_line: dict[str, pymupdf.Rect] = {}
        for wi in f.words:
            if wi < len(words):
                w = words[wi]
                by_line[w.line] = by_line[w.line] | w.rect if w.line in by_line else w.rect
        for r in by_line.values():
            q = (r * mat).normalize()
            out.setdefault(f.page, []).append([
                round((q.x0 - bounds.x0) / bounds.width, 4), round((q.y0 - bounds.y0) / bounds.height, 4),
                round((q.x1 - bounds.x0) / bounds.width, 4), round((q.y1 - bounds.y0) / bounds.height, 4),
                f.category])
    return out


def focus_event(phase: str, rel: str, images: list[dict], boxes: dict[int, list[list]] | None = None) -> dict:
    return {"event": "focus", "phase": phase, "doc": rel,
            "pages": [{**img, "boxes": (boxes or {}).get(img["page"], [])} for img in images]}

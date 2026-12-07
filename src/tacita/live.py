"""Bilder und Markierungen für die Live-Ansicht der App, schon während Lesen und KI-Erkennung.

Alles liegt im internen Ordner (.tacita/vorschau), nie im Ausgang."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pymupdf

from .detect import Finding
from .document import PageData, open_document
from .ocr import render_dpi

DPI = 110  # die App zeigt die Seite höchstens ~980 px breit
THUMB_WIDTH = 280  # Pixel, für die Miniaturen auf der Startseite (2x für scharfe Bildschirme)
MIN_INTERVAL = 0.8  # Sekunden: öfter kann die App ohnehin kein neues Dokument zeigen
_last_render = 0.0


def due() -> bool:
    """Drosselt die Live-Bilder je Prozess. Bei Tausenden Dokumenten wäre jedes Bild sonst Rechenzeit, die
    niemand sieht."""
    global _last_render
    now = time.monotonic()
    if now - _last_render < MIN_INTERVAL:
        return False
    _last_render = now
    return True


def _frame(width: float, height: float, rotation: int) -> tuple[pymupdf.Matrix, pymupdf.Rect]:
    mat = pymupdf.Matrix(1, 1).prerotate(rotation)
    return mat, pymupdf.Rect(0, 0, width, height) * mat


def page_images(src: Path, pages: list[PageData], folder: Path) -> list[dict]:
    """Jede Seite aufrecht gedreht als PNG, wie sie später geschwärzt herauskommt. Leer, wenn gedrosselt."""
    if not due():
        return []
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    with open_document(src) as doc:
        for p in pages:
            z = render_dpi(doc[p.index].rect, DPI) / 72
            mat = pymupdf.Matrix(z, z).prerotate(p.ocr_rotation)
            path = folder / f"live_{p.index}.png"
            if not path.exists():
                doc[p.index].get_pixmap(matrix=mat, alpha=False).save(path)
            out.append({"page": p.index, "image": str(path.resolve()), "boxes": [], "rules": []})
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
    """images tragen schon die Regel-Funde (rules) aus dem Lesen, boxes sind die Funde der laufenden Phase."""
    return {"event": "focus", "phase": phase, "doc": rel,
            "pages": [{**img, "boxes": (boxes or {}).get(img["page"], [])} for img in images]}


def inbox_thumbnails(eingang: Path, folder: Path, suffixes: set[str], limit: int = 48) -> dict:
    """Erste Seite der neuesten Eingangsdokumente als kleine PNG, zwischengespeichert nach Pfad, Größe und
    Änderungszeit."""
    files = [p for p in eingang.rglob("*") if p.is_file() and p.suffix.lower() in suffixes
             and not any(part.startswith(".") for part in p.relative_to(eingang).parts)]
    files.sort(key=lambda p: (-p.stat().st_mtime, p.relative_to(eingang).as_posix()))
    folder.mkdir(parents=True, exist_ok=True)
    docs = []
    for path in files[:limit]:
        rel = path.relative_to(eingang).as_posix()
        st = path.stat()
        key = hashlib.sha256(f"{rel}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:24]
        img, meta = folder / f"{key}.png", folder / f"{key}.n"
        try:
            if not img.exists() or not meta.exists():
                with open_document(path) as doc:
                    page = doc[0]
                    zoom = THUMB_WIDTH / max(page.rect.width, 1)
                    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(img)
                    meta.write_text(str(len(doc)))
            docs.append({"doc": rel, "image": str(img.resolve()), "pages": int(meta.read_text() or 1)})
        except Exception:
            docs.append({"doc": rel, "image": "", "pages": 0})  # kaputt oder passwortgeschützt: Platzhalter
    return {"event": "inbox", "docs": docs, "total": len(files), "more": max(0, len(files) - limit)}


def doc_thumbnails(s, docs: list[str]) -> dict:
    """Erste Seite des geschwärzten Ergebnisses als Miniatur, nur für die angefragten Dokumente (die App fragt,
    was gerade sichtbar ist). Der Schlüssel ist der Fingerabdruck des Ergebnisses: neu geschwärzt, neues Bild.
    Ergebnisbilder sind geschwärzt und dürfen liegen bleiben, anders als die Editorbilder."""
    import json
    status_path = s.intern / "status.json"
    status = json.loads(status_path.read_text(encoding="utf-8")) if status_path.exists() else {}
    folder = s.intern / "miniaturen"
    folder.mkdir(parents=True, exist_ok=True)
    items = []
    for rel in docs:
        entry = status.get(rel) or {}
        out = (entry.get("result") or {}).get("out_relpath")
        pdf = s.ausgang / f"{out}.pdf" if out else None
        if not pdf or not pdf.exists():
            items.append({"doc": rel, "image": "", "pages": 0})
            continue
        key = hashlib.sha256(f"ergebnis|{rel}|{entry.get('fp', '')}".encode()).hexdigest()[:24]
        img, meta = folder / f"{key}.png", folder / f"{key}.n"
        try:
            if not img.exists() or not meta.exists():
                with open_document(pdf) as doc:
                    page = doc[0]
                    zoom = THUMB_WIDTH / max(page.rect.width, 1)
                    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(img)
                    meta.write_text(str(len(doc)))
            items.append({"doc": rel, "image": str(img.resolve()), "pages": int(meta.read_text() or 1)})
        except Exception:
            items.append({"doc": rel, "image": "", "pages": 0})
    return {"event": "thumbs", "items": items}

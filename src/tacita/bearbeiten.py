"""Manuell nachschwärzen und einzelne Schwärzungen freigeben.

Je Dokument liegt in .tacita/manuell/<sha>.json, was der Mensch entschieden hat: freigegebene Funde (über einen
stabilen Schlüssel), eigene Balken (Rechtecke relativ zur aufrecht gedrehten Seite, 0..1) und ob er das Dokument
angesehen hat (geprueft: Unsicherheit beim Lesen ist damit erledigt, Reste in der Ausgabe nicht). Jeder Lauf wendet
das an, die Gegenprüfung lässt freigegebene Stellen in Ruhe.

Die App zeigt dazu die Seite mit allen Funden des letzten Laufs (.tacita/funde/<sha>.json)."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf

from .config import Settings
from .dateien import read_json, write_json
from .detect import Finding
from .document import PageData, open_document
from .ocr import render_dpi

DPI = 150
LABEL = "[MANUELL]"


def key(f: Finding) -> str:
    """Stabil, solange die Seite gleich gelesen wird (ANALYSE_VERSION)."""
    span = f"{f.words[0]}-{f.words[-1]}" if f.words else f.text
    return f"{f.page}:{f.stream}:{span}"


def _manual_path(s: Settings, sha: str) -> Path:
    return s.intern / "manuell" / f"{sha}.json"


def _funde_path(s: Settings, sha: str) -> Path:
    return s.intern / "funde" / f"{sha}.json"


def _sha(s: Settings, rel: str) -> str:
    return hashlib.sha256((s.eingang / rel).read_bytes()).hexdigest()


def load(s: Settings, sha: str) -> dict:
    path = _manual_path(s, sha)
    data = read_json(path)
    if not isinstance(data, dict):
        data = {}
    return {"frei": list(data.get("frei", [])), "hinzu": list(data.get("hinzu", [])),
            "geprueft": bool(data.get("geprueft", False))}


def save(s: Settings, rel: str, data: dict) -> None:
    """Prüft die Eingabe der App, bevor sie gespeichert wird."""
    frei = sorted({str(k) for k in data.get("frei", [])})
    hinzu = []
    for b in data.get("hinzu", []):
        r = [min(1.0, max(0.0, float(v))) for v in b["rect"]]
        if r[2] - r[0] > 0.002 and r[3] - r[1] > 0.002:
            hinzu.append({"page": int(b["page"]), "rect": [round(v, 4) for v in r]})
    path = _manual_path(s, _sha(s, rel))
    write_json(path, {"frei": frei, "hinzu": hinzu, "geprueft": bool(data.get("geprueft", False))})


def apply(findings: list[Finding], manual: dict) -> list[Finding]:
    frei = set(manual.get("frei", []))
    return [f for f in findings if key(f) not in frei]


def _frame(p: PageData) -> tuple[pymupdf.Matrix, pymupdf.Rect]:
    mat = pymupdf.Matrix(1, 1).prerotate(p.ocr_rotation)
    return mat, pymupdf.Rect(0, 0, p.width, p.height) * mat


def to_page(p: PageData, rect: list[float]) -> pymupdf.Rect:
    """Rechteck relativ zur aufrechten Seite (0..1) in Punkte der Originalseite."""
    mat, b = _frame(p)
    a = pymupdf.Point(b.x0 + rect[0] * b.width, b.y0 + rect[1] * b.height) * ~mat
    c = pymupdf.Point(b.x0 + rect[2] * b.width, b.y0 + rect[3] * b.height) * ~mat
    return pymupdf.Rect(a, c).normalize()


def to_view(p: PageData, r: pymupdf.Rect) -> list[float]:
    mat, b = _frame(p)
    q = (r * mat).normalize()
    return [round((q.x0 - b.x0) / b.width, 4), round((q.y0 - b.y0) / b.height, 4),
            round((q.x1 - b.x0) / b.width, 4), round((q.y1 - b.y0) / b.height, 4)]


def manual_boxes(pages: list[PageData], hinzu: list[dict]):
    from .output import Box
    return [Box(b["page"], to_page(pages[b["page"]], b["rect"]), LABEL) for b in hinzu if b["page"] < len(pages)]


def freed_boxes(pages: list[PageData], findings: list[Finding], manual: dict):
    """Flächen freigegebener Funde, damit die Gegenprüfung sie nicht wieder schwärzt."""
    from .output import Box, boxes_for
    frei = set(manual.get("frei", []))
    chosen = [f for f in findings if key(f) in frei]
    return [Box(b.page, b.rect, b.label) for b in boxes_for(pages, chosen, {i: "" for i in range(len(chosen))})]


def save_funde(s: Settings, sha: str, findings: list[Finding], labels: dict[str, str]) -> None:
    write_json(_funde_path(s, sha), [[f.to_list(), labels.get(key(f), "")] for f in findings])


UNSICHER_QUELLEN = {"ki", "deid", "sprachmodell", "hinweiswort", "dokument"}  # dokument: nur zögerliche Modellnamen


def _unsicher(f: Finding) -> bool:
    """Funde, die der Editor zuerst zeigt: Modelle oder Hinweiswörter mit mäßiger Sicherheit."""
    return f.source in UNSICHER_QUELLEN and f.confidence < 0.75


def detail(s: Settings, rel: str) -> dict:
    """Für die App: Seiten als Bild, alle Funde des letzten Laufs mit Schlüssel und Freigabe, eigene Balken."""
    from .pipeline import load_pages
    sha = _sha(s, rel)
    stored = read_json(_funde_path(s, sha))
    if not isinstance(stored, list):
        return {"event": "error", "message": f"{rel}: zuerst schwärzen, dann bearbeiten"}
    pages = load_pages(s, sha)
    manual = load(s, sha)
    frei = set(manual["frei"])
    by_page: dict[int, list] = {}
    from .output import boxes_for
    for raw, label in stored:
        f = Finding.from_list(raw)
        for b in boxes_for(pages, [f], {0: label}):
            by_page.setdefault(f.page, []).append({"key": key(f), "rect": to_view(pages[f.page], b.rect),
                                                   "label": label, "category": f.category, "text": f.text,
                                                   "frei": key(f) in frei, "unsicher": _unsicher(f)})
    if s.opt("unterschriften") != "behalten":
        from .pipeline import marks_for
        from .unterschriften import LABEL as SIG, signature_boxes
        found = [Finding.from_list(raw) for raw, _label in stored]
        for k, b in signature_boxes(pages, found, marks_for(s, sha, s.eingang / rel, pages)):
            by_page.setdefault(b.page, []).append({"key": k, "rect": to_view(pages[b.page], b.rect), "label": SIG,
                                                   "category": "UNTERSCHRIFT", "text": "Unterschrift",
                                                   "frei": k in frei, "unsicher": False})
    if s.opt("codes") != "behalten":
        from .codes import LABEL as CODE, code_boxes
        from .pipeline import codes_for
        for k, b in code_boxes(pages, codes_for(s, sha, s.eingang / rel, pages)):
            by_page.setdefault(b.page, []).append({"key": k, "rect": to_view(pages[b.page], b.rect), "label": CODE,
                                                   "category": "CODE", "text": "QR- oder Strichcode",
                                                   "frei": k in frei, "unsicher": False})
    from .pipeline import seitenbild_for
    from .seitenbild import LABEL as BILD, bild_boxes
    for k, b in bild_boxes(seitenbild_for(s, sha)):
        by_page.setdefault(b.page, []).append({"key": k, "rect": to_view(pages[b.page], b.rect), "label": BILD,
                                               "category": "BILD", "text": "vom Sprachmodell auf dem Seitenbild",
                                               "frei": k in frei, "unsicher": False})
    folder = s.intern / "bearbeiten" / f"{sha[:16]}-{DPI}"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    with open_document(s.eingang / rel) as doc:
        for p in pages:
            img = folder / f"seite_{p.index}.png"
            if not img.exists():
                z = render_dpi(doc[p.index].rect, DPI) / 72
                mat = pymupdf.Matrix(z, z).prerotate(p.ocr_rotation)
                doc[p.index].get_pixmap(matrix=mat, alpha=False).save(img)
            words = [[w.text, *to_view(p, w.rect)] for w in p.streams.get(p.text_stream(), []) if w.text.strip()]
            out.append({"page": p.index, "image": str(img.resolve()), "boxes": by_page.get(p.index, []),
                        "words": words,
                        "manuell": [b["rect"] for b in manual["hinzu"] if b["page"] == p.index]})
    return {"event": "doc_detail", "doc": rel, "pages": out}

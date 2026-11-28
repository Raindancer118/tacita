"""Schwärzt Seiten als Bild, erzeugt Text mit Platzhaltern und prüft das Ergebnis per OCR gegen."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .detect import Finding, pattern_findings, stream_text
from .document import PageData, open_document
from .ocr import Word, ocr_image
from .terms import TermMatcher

PAD = 1.5
LEAK_CATEGORIES = {"IBAN", "EMAIL", "TELEFON", "KENNUMMER", "GEBURTSDATUM", "URL", "ADRESSE"}
_PLACEHOLDER = re.compile(r"\[[A-ZÄÖÜ_0-9]+\]")


@dataclass
class Box:
    page: int
    rect: pymupdf.Rect
    label: str


@dataclass
class RenderResult:
    healed: int = 0
    leaks_left: list[str] = field(default_factory=list)


def boxes_for(pages: list[PageData], findings: list[Finding], labels: dict[int, str]) -> list[Box]:
    boxes = []
    for i, f in enumerate(findings):
        words = pages[f.page].streams.get(f.stream, [])
        by_line: dict[str, pymupdf.Rect] = {}
        for wi in f.words:
            if wi >= len(words):
                continue
            w = words[wi]
            r = pymupdf.Rect(w.x0 - PAD, w.y0 - PAD, w.x1 + PAD, w.y1 + PAD)
            by_line[w.line] = by_line[w.line] | r if w.line in by_line else r
        boxes.extend(Box(f.page, r, labels[i]) for r in by_line.values())
    return boxes


def _overlap(word: Word, rect: pymupdf.Rect) -> float:
    wr = word.rect
    area = abs(wr)
    return abs(wr & rect) / area if area else 0.0


def leak_check(words: list[Word], matcher: TermMatcher, dates_redacted: bool) -> set[int]:
    """Indizes von Wörtern, die nach dem Schwärzen noch Geheimes zeigen."""
    hits: set[int] = set()
    if matcher:
        for m in matcher.find([w.text for w in words]):
            hits.update(range(m.start, m.end))
    cats = LEAK_CATEGORIES | ({"DATUM"} if dates_redacted else set())
    for f in pattern_findings(0, "pruefung", words):
        if f.category in cats:
            hits.update(f.words)
    return hits


def render_pdf(src: Path, dst: Path, boxes: list[Box], dpi: int, verify: bool, lang: str,
               matcher: TermMatcher, dates_redacted: bool, tesseract: str | None,
               rotations: dict[int, int] | None = None) -> tuple[RenderResult, list[Box]]:
    """Jede Seite wird zum Bild, Schwärzungen werden in die Pixel gebrannt. Keine Textebene, keine Metadaten,
    keine versteckten Inhalte bleiben übrig. Mit verify wird das Bild erneut gelesen und Reste nachgeschwärzt."""
    result = RenderResult()
    out = pymupdf.open()
    scale = dpi / 72
    extra: list[Box] = []
    with open_document(src) as doc:
        for page in doc:
            page_boxes = [b for b in boxes if b.page == page.number]
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            for _ in range(3):
                for b in page_boxes:
                    pix.set_rect((b.rect * scale).irect & pix.irect, (0, 0, 0))
                if not verify:
                    break
                words = ocr_image(pix, page.rect.width, page.rect.height, lang, 300, tesseract,
                                  (rotations or {}).get(page.number, 0))
                leaks = leak_check(words, matcher, dates_redacted)
                if not leaks:
                    break
                new = [Box(page.number, (words[i].rect + (-PAD, -PAD, PAD, PAD)), "GESCHWAERZT")
                       for i in sorted(leaks)]
                page_boxes += new
                extra += new
                result.healed += len(new)
            else:
                result.leaks_left.append(f"Seite {page.number + 1}: Reste nach Nachschwärzen")
            target = out.new_page(width=page.rect.width, height=page.rect.height)
            target.insert_image(target.rect, stream=pix.tobytes("jpg", jpg_quality=82))
    out.set_metadata({})
    out.del_xml_metadata()
    dst.parent.mkdir(parents=True, exist_ok=True)
    out.save(dst, garbage=4, deflate=True, no_new_id=True)
    out.close()
    return result, extra


def render_text(pages: list[PageData], findings: list[Finding], labels: dict[int, str], boxes: list[Box]) -> str:
    out_pages = []
    for page in pages:
        stream = page.text_stream()
        words = page.streams.get(stream, [])
        assigned: dict[int, int] = {}
        for i, f in enumerate(findings):
            if f.page == page.index and f.stream == stream:
                for wi in f.words:
                    assigned.setdefault(wi, i)
        page_boxes = [b for b in boxes if b.page == page.index]
        lines: list[list[str]] = []
        last_line, last_key = None, None
        for wi, w in enumerate(words):
            if w.line != last_line:
                lines.append([])
                last_line, last_key = w.line, None
            key, label = None, None
            if wi in assigned:
                key, label = ("f", assigned[wi]), labels[assigned[wi]]
            else:
                for bi, b in enumerate(page_boxes):
                    if _overlap(w, b.rect) >= 0.4:
                        key, label = ("b", bi), b.label
                        break
            if label is None:
                lines[-1].append(w.text)
            elif key == last_key and lines[-1]:
                lines[-1][-1] = _with_punct(lines[-1][-1], w.text, label, keep_lead=True)
            else:
                lines[-1].append(_with_punct(None, w.text, label))
            last_key = key
        body = "\n".join(" ".join(ln) for ln in lines)
        out_pages.append(f"--- Seite {page.index + 1} ---\n{body}" if len(pages) > 1 else body)
    return "\n\n".join(out_pages) + "\n"


def _with_punct(prev: str | None, word: str, label: str, keep_lead: bool = False) -> str:
    lead = re.match(r"^[(\"'„»]*", word).group(0)
    trail = re.search(r"[)\"'“«,.;:!?]*$", word).group(0)
    if prev is not None:
        prev_lead = re.match(r"^[(\"'„»]*", prev).group(0)
        return f"{prev_lead}[{label}]{trail}"
    return f"{lead}[{label}]{trail}"


def heal_text(text: str, matcher: TermMatcher, dates_redacted: bool) -> tuple[str, int]:
    """Letzte Sicherung für die Textausgabe: Restfunde werden ersetzt."""
    healed = 0
    out_lines = []
    for line in text.split("\n"):
        tokens = line.split(" ")
        words = [Word(t if not _PLACEHOLDER.fullmatch(t.strip("()\"'„“,.;:!?")) else "·", i, 0, i + 1, 1, 100, "0")
                 for i, t in enumerate(tokens)]
        leaks = leak_check(words, matcher, dates_redacted) if line.strip() else set()
        for i in leaks:
            tokens[i] = "[GESCHWAERZT]"
        healed += len(leaks)
        out_lines.append(" ".join(tokens))
    return "\n".join(out_lines), healed


__all__ = ["Box", "boxes_for", "render_pdf", "render_text", "heal_text", "leak_check", "stream_text"]

"""Schwärzt Seiten als Bild, erzeugt Text mit Platzhaltern und prüft das Ergebnis per OCR gegen."""
from __future__ import annotations

import os
import sys

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import taetigkeit
from .detect import Finding, pattern_findings, stream_text
from .document import PageData, check_mupdf, open_document
from .ocr import Word, ocr_best, render_dpi
from .terms import TermMatcher

PAD = 0.8  # Punkt: deckt Pixelkanten der Buchstaben ab, ohne in die Nachbarzeile zu ragen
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
    previews: list[dict] = field(default_factory=list)


def boxes_for(pages: list[PageData], findings: list[Finding], labels: dict[int, str],
              cuts: dict[int, dict] | None = None) -> list[Box]:
    """cuts: je Fund, welche Wörter (Position im Fund) ganz (None) oder teilweise ((a, b) Zeichen) schwarz werden.
    Fehlt ein Fund, wird er ganz geschwärzt, fehlt ein Wort in seinem Eintrag, bleibt es sichtbar."""
    from .teilweise import x_range
    boxes = []
    for i, f in enumerate(findings):
        words = pages[f.page].streams.get(f.stream, [])
        plan = (cuts or {}).get(i)
        by_line: dict[str, pymupdf.Rect] = {}
        for pos, wi in enumerate(f.words):
            if wi >= len(words) or (plan is not None and pos not in plan):
                continue
            w = words[wi]
            x0, x1 = w.x0 - PAD, w.x1 + PAD
            if plan is not None and plan[pos] is not None:
                # Schnitt im Wort: zur sichtbaren Seite kein Rand, dort deckt der mitgeschwärzte Trenner ab
                a, b = plan[pos]
                fa, fb = x_range(w.text, plan[pos])
                if a > 0:
                    x0 = w.x0 + (w.x1 - w.x0) * fa
                if b < len(w.text):
                    x1 = w.x0 + (w.x1 - w.x0) * fb
            r = pymupdf.Rect(x0, w.y0 - PAD, x1, w.y1 + PAD)
            by_line[w.line] = by_line[w.line] | r if w.line in by_line else r
        boxes.extend(Box(f.page, r, labels[i]) for r in by_line.values())
    return boxes


def _overlap(word: Word, rect: pymupdf.Rect) -> float:
    wr = word.rect
    area = abs(wr)
    return abs(wr & rect) / area if area else 0.0


def leak_check(words: list[Word], matcher: TermMatcher, categories: set[str]) -> set[int]:
    """Indizes von Wörtern, die nach dem Schwärzen noch Geheimes zeigen. categories: welche Arten von Mustern
    (Telefon, Kennnummer …) überhaupt geschwärzt werden sollen."""
    hits: set[int] = set()
    if matcher:
        for m in matcher.find([w.text for w in words]):
            hits.update(range(m.start, m.end))
    for f in pattern_findings(0, "pruefung", words):
        if f.category in categories:
            hits.update(f.words)
    return hits


def _allowed(rect: pymupdf.Rect, text: str, b: Box) -> bool:
    """Liegt ein Fund der Gegenprüfung auf einer freigegebenen oder bewusst sichtbaren Stelle?
    Freigegeben: überwiegend darin. Bewusst sichtbar (Monat und Jahr, Vorwahl): b.label trägt die daneben
    geschwärzten Ziffern. Berührt ein Wort den Bereich, ohne sie zu enthalten, ist es kein Rest, egal wie die
    Texterkennung es zuschneidet (»B06.1957«)."""
    inter = abs(rect & b.rect)
    secret = re.sub(r"\D", "", b.label)
    if secret:  # bewusst sichtbar: nur der Inhalt entscheidet, zeigt das Wort den Tag, ist es ein Rest
        return inter > 0 and secret not in re.sub(r"\D", "", text)
    area = abs(rect)
    return bool(area) and inter >= 0.4 * area


def render_pdf(src: Path, dst: Path, boxes: list[Box], dpi: int, verify: bool, lang: str,
               matcher: TermMatcher, categories: set[str], tesseract: str | None,
               rotations: dict[int, int] | None = None,
               preview_dir: Path | None = None, allowed: list[Box] | None = None) -> tuple[RenderResult, list[Box]]:
    """Jede Seite wird zum Bild, Schwärzungen werden in die Pixel gebrannt. Keine Textebene, keine Metadaten,
    keine versteckten Inhalte bleiben übrig. Mit verify wird das Bild erneut gelesen und Reste nachgeschwärzt."""
    result = RenderResult()
    out = pymupdf.open()
    extra: list[Box] = []
    with open_document(src) as doc:
        pymupdf.TOOLS.mupdf_warnings(reset=True)
        for page in doc:
            taetigkeit.melde(f"Schwärzt Seite {page.number + 1} von {len(doc)}")
            page_dpi = render_dpi(page.rect, dpi)
            scale = page_dpi / 72
            page_boxes = [b for b in boxes if b.page == page.number]
            # Quer eingescannte Seiten kommen aufrecht heraus, damit Bild-KIs sie direkt lesen können
            mat = pymupdf.Matrix(scale, scale).prerotate((rotations or {}).get(page.number, 0))
            shift = (page.rect * mat).irect.tl
            pix = page.get_pixmap(matrix=mat, alpha=False)
            leaks = set()
            for _ in range(3):
                for b in page_boxes:
                    # set_rect rechnet absolut, inklusive Ursprung der Pixmap (bei gedrehten Seiten negativ)
                    pix.set_rect((b.rect * mat).normalize().irect & pix.irect, (0, 0, 0))
                if not verify:
                    break
                taetigkeit.melde(f"Prüft die Ausgabe auf Reste, Seite {page.number + 1} von {len(doc)}")
                words = ocr_best(pix, lang, page_dpi, tesseract)
                leaks = leak_check(words, matcher, categories)
                # Vom Menschen freigegebene Stellen sind keine Reste
                free = [b for b in (allowed or []) if b.page == page.number]
                if free:
                    def page_rect(w):
                        px = pymupdf.Rect(w.x0 * scale + shift.x, w.y0 * scale + shift.y, w.x1 * scale + shift.x,
                                          w.y1 * scale + shift.y)
                        return (px * ~mat).normalize()
                    leaks = {i for i in leaks if not any(_allowed(page_rect(words[i]), words[i].text, b) for b in free)}
                if not leaks:
                    break
                new = []
                for i in sorted(leaks):
                    w = words[i]
                    px = pymupdf.Rect(w.x0 * scale + shift.x, w.y0 * scale + shift.y, w.x1 * scale + shift.x,
                                      w.y1 * scale + shift.y)
                    r = (px * ~mat).normalize()
                    new.append(Box(page.number, r + (-PAD, -PAD, PAD, PAD), "[GESCHWAERZT]"))
                page_boxes += new
                extra += new
                result.healed += len(new)
            if verify and leaks:
                result.leaks_left.append(f"Seite {page.number + 1}: Reste nach Nachschwärzen")
            if preview_dir is not None:
                result.previews.append(_preview(page, mat, shift, pix, page_boxes, preview_dir))
            check_mupdf(page.number)  # nie eine leer gerenderte Seite ausgeben
            w_pt, h_pt = pix.width / scale, pix.height / scale
            target = out.new_page(width=w_pt, height=h_pt)
            target.insert_image(target.rect, stream=pix.tobytes("jpg", jpg_quality=82))
    dst.parent.mkdir(parents=True, exist_ok=True)
    save_without_metadata(out, dst)
    out.close()
    return result, extra


# Dateizeit aller Ausgaben: 01.01.2000, damit sie nicht verrät, wann (und in welcher Reihenfolge) geschwärzt wurde
FIXED_MTIME = 946684800


def save_without_metadata(out: pymupdf.Document, dst: Path) -> None:
    """Keine Info- und XMP-Daten, keine Dokument-ID, kein Farbprofil, kein Hinweis auf MuPDF, feste Dateizeit."""
    out.set_metadata({})
    out.del_xml_metadata()
    cat = out.pdf_catalog()  # neu aufgebaut, nur das Nötige: MuPDF legt Info mit Producer dort ab
    out.update_object(cat, f"<</Type/Catalog/Pages {out.xref_get_key(cat, 'Pages')[1]}>>")
    for xref in range(1, out.xref_length()):  # ICC-Farbprofile durch den passenden Gerätefarbraum ersetzen
        if out.xref_get_key(xref, "Subtype")[1] != "/Image":
            continue
        kind, value = out.xref_get_key(xref, "ColorSpace")
        if kind == "xref":
            value = out.xref_object(int(value.split()[0]), compressed=True)
        icc = re.search(r"/ICCBased\s+(\d+)", value)
        space = icc and {"1": "/DeviceGray", "3": "/DeviceRGB", "4": "/DeviceCMYK"}.get(
            out.xref_get_key(int(icc.group(1)), "N")[1])
        if space:
            out.xref_set_key(xref, "ColorSpace", space)
    data = bytearray(out.tobytes(garbage=4, deflate=True, no_new_id=True))
    # Die Kommentarzeile im Kopf gleich lang mit Leerzeichen überschreiben, die Byte-Offsets bleiben gültig
    start = data.find(b"% Written by")
    if 0 <= start < 64:
        end = data.index(b"\n", start)
        data[start + 1:end] = b" " * (end - start - 1)
    dst.write_bytes(bytes(data))
    fix_times(dst)


def fix_times(path: Path) -> None:
    """Feste Zeit statt Bearbeitungszeitpunkt. Windows führt zusätzlich ein Erstellungsdatum, das os.utime nicht
    berührt."""
    os.utime(path, (FIXED_MTIME, FIXED_MTIME))
    if sys.platform == "win32":
        _windows_creation_time(path)


def _windows_creation_time(path: Path) -> None:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE]
    k32.SetFileTime.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 3
    # FILE_WRITE_ATTRIBUTES, alle Freigaben, OPEN_EXISTING; BACKUP_SEMANTICS öffnet auch Ordner
    handle = k32.CreateFileW(str(path), 0x100, 0x7, None, 3, 0x02000000, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return
    try:
        ticks = (FIXED_MTIME + 11644473600) * 10_000_000  # 100-ns-Schritte seit 1601
        ft = wintypes.FILETIME(ticks & 0xFFFFFFFF, ticks >> 32)
        k32.SetFileTime(handle, ctypes.byref(ft), ctypes.byref(ft), ctypes.byref(ft))
    finally:
        k32.CloseHandle(handle)


def fix_folder_times(root: Path) -> None:
    """Jede neue oder gelöschte Datei setzt die Zeit ihres Ordners auf jetzt. Nach dem Schreiben zurücksetzen,
    sonst verraten die Ordner im Ausgang, wann geschwärzt wurde."""
    if not root.is_dir():
        return
    for dirpath, _dirs, _files in os.walk(root, topdown=False):
        fix_times(Path(dirpath))


def _preview(page, mat, shift, pix, page_boxes: list[Box], preview_dir: Path) -> dict:
    """Unschwärzte Seite klein als PNG plus Balken relativ zur Seite (0..1): die App zeichnet sie live darüber.
    Liegt im internen Ordner, nie im Ausgang."""
    preview_dir.mkdir(parents=True, exist_ok=True)
    k = render_dpi(page.rect, 150) / 72 / mat.a if mat.a else 1  # Vorschau mit etwa 150 dpi, die App zeigt die Seite groß
    small = page.get_pixmap(matrix=mat * pymupdf.Matrix(k, k), alpha=False)
    path = preview_dir / f"{page.number}.png"
    small.save(path)
    boxes = []
    for b in page_boxes:
        px = (b.rect * mat).normalize()
        r = pymupdf.Rect(px.x0 - shift.x, px.y0 - shift.y, px.x1 - shift.x, px.y1 - shift.y) & (0, 0, pix.width,
                                                                                                pix.height)
        if not r.is_empty:
            boxes.append([round(r.x0 / pix.width, 4), round(r.y0 / pix.height, 4), round(r.x1 / pix.width, 4),
                          round(r.y1 / pix.height, 4), b.label])
    return {"page": page.number, "image": str(path.resolve()), "boxes": boxes}


def render_text(pages: list[PageData], findings: list[Finding], labels: dict[int, str], boxes: list[Box],
                cuts: dict[int, dict] | None = None, partial_labels: dict[int, str] | None = None) -> str:
    from .teilweise import text_after
    out_pages = []
    for page in pages:
        stream = page.text_stream()
        words = page.streams.get(stream, [])
        assigned: dict[int, int] = {}
        kept: set[int] = set()  # Wörter eines teilweise geschwärzten Fundes, die sichtbar bleiben
        partial: dict[int, tuple[int, tuple[int, int]]] = {}
        for i, f in enumerate(findings):
            if f.page == page.index and f.stream == stream:
                plan = (cuts or {}).get(i)
                for pos, wi in enumerate(f.words):
                    if plan is not None and pos not in plan:
                        kept.add(wi)
                    elif plan is not None and plan[pos] is not None:
                        partial.setdefault(wi, (i, plan[pos]))
                    else:
                        assigned.setdefault(wi, i)
        page_boxes = [b for b in boxes if b.page == page.index]
        lines: list[list[str]] = []
        last_line, last_key = None, None
        for wi, w in enumerate(words):
            if w.line != last_line:
                lines.append([])
                last_line, last_key = w.line, None
            key, label = None, None
            if wi in partial and wi not in assigned:
                i, cut = partial[wi]
                lines[-1].append(text_after(w.text, cut, (partial_labels or {}).get(i, labels[i])))
                last_key = None
                continue
            if wi in kept and wi not in assigned:
                lines[-1].append(w.text)
                last_key = None
                continue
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
        return f"{prev_lead}{label}{trail}"
    return f"{lead}{label}{trail}"


def heal_text(text: str, matcher: TermMatcher, categories: set[str],
              allowed_words: set[str] | None = None) -> tuple[str, int]:
    """Letzte Sicherung für die Textausgabe: Restfunde werden ersetzt."""
    healed = 0
    out_lines = []
    for line in text.split("\n"):
        tokens = line.split(" ")
        words = [Word(t if not _PLACEHOLDER.fullmatch(t.strip("()\"'„“,.;:!?")) else "·", i, 0, i + 1, 1, 100, "0")
                 for i, t in enumerate(tokens)]
        leaks = leak_check(words, matcher, categories) if line.strip() else set()
        leaks = {i for i in leaks if tokens[i].strip("()\"'„“,.;:!?") not in (allowed_words or set())}
        for i in leaks:
            tokens[i] = "[GESCHWAERZT]"
        healed += len(leaks)
        out_lines.append(" ".join(tokens))
    return "\n".join(out_lines), healed


__all__ = ["Box", "boxes_for", "render_pdf", "render_text", "heal_text", "leak_check", "stream_text"]

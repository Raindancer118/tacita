"""Ablauf für einen ganzen Bestand.

1. Lesen + OCR (parallel, zwischengespeichert)  2. KI und Sprachmodell (zwischengespeichert)
3. Lernen: sicher erkannte Namen werden im ganzen Bestand gesucht  4. Funde je Dokument (parallel)
5. Platzhalter vergeben  6. Schwärzen, Gegenprüfen, Text schreiben (parallel, nur bei Änderungen)  7. Bericht
"""
from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import shutil
import threading
import multiprocessing
import os
import pickle
import queue
import re
from collections import Counter, defaultdict
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Callable

from . import netguard, taetigkeit
from .config import AUSGANG, Settings, experiment, llm_wahl, load_settings, profile_terms
from .detect import (SOURCE_PRIORITY, Finding, cue_findings, entity_key, harmless_model_text, pattern_findings,
                     stream_text, plausible_model_finding, term_findings, trim_entity)
from .dateien import read_json, write_json
from .document import ANALYSE_VERSION, SUPPORTED, PageData, UnreadablePage, analyse, fehlertext
from .fehlerbericht import bericht
from .output import boxes_for, fix_folder_times, fix_times, heal_text, render_pdf, render_text
from .placeholders import Registry
from .rare import matcher as rare_matcher
from .surrogate import Surrogates
from .terms import Term, TermMatcher
from .textnorm import common_words, fold, is_exception, is_numeric, plain

AUTO_SOURCES = {"hinweiswort", "sprachmodell", "ki", "deid"}


@dataclass
class DocResult:
    relpath: str
    out_relpath: str = ""
    status: str = "OK"
    reasons: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    pages: int = 0
    ocr_pages: int = 0
    findings: int = 0
    healed: int = 0
    bericht: dict | None = None  # bereinigt für den Fehlerdienst, siehe fehlerbericht.py


@dataclass
class Suggestion:
    nr: int
    status: str  # automatisch | vorschlag
    category: str
    text: str
    docs: int
    sources: str
    confidence: float
    doc: str = ""
    context: str = ""


@dataclass
class RunResult:
    documents: list[DocResult]
    suggestions: list[Suggestion]
    ocr_cache_hits: int = 0
    rendered: int = 0


# ---------------------------------------------------------------- Worker-Zustand

_W: dict = {}


def _init_worker(settings: Settings, terms: list[Term], meldungen=None):
    netguard.install()
    if meldungen is not None:  # Worker-Prozess: Tätigkeit über die Queue an den Hauptprozess
        taetigkeit.verbinde(meldungen.put)
    _W["settings"] = settings
    _W["matcher"] = TermMatcher(terms)
    _W["terms"] = terms


def _cache_path(settings: Settings, kind: str, key: str) -> Path:
    return settings.intern / kind / f"{key}.json"


def _ocr_key(settings: Settings) -> str:
    o = settings.options
    return f"v{ANALYSE_VERSION}-{o['ocr']}-{o['ocr_sprache']}-{o['ocr_dpi']}"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_pages(settings: Settings, sha: str) -> list[PageData]:
    data = json.loads(_cache_path(settings, "analyse", sha).read_text(encoding="utf-8"))
    return [PageData.from_json(p) for p in data["pages"]]


MARKEN_VERSION = 1  # erhöhen, wenn sich ink_marks ändert
CODES_VERSION = 2  # erhöhen, wenn sich find_codes ändert
RENDER_VERSION = 2  # erhöhen, wenn sich das Schwärzen ändert: alle Ergebnisse werden dann neu erzeugt


def _per_page(s: Settings, kind: str, version: int, sha: str, path: Path, pages: list[PageData],
              find) -> dict[int, list[list[float]]]:
    """Rechtecke je Seite aus find(page, words), in eigenem Cache, damit dafür nicht neu gelesen wird."""
    cache = _cache_path(s, kind, f"{sha}-{version}-{ANALYSE_VERSION}")
    cached = read_json(cache)
    if isinstance(cached, dict):
        return {int(k): v for k, v in cached.items()}
    from .document import open_document
    out = {}
    with open_document(path) as doc:
        for p in pages:
            if not p.blank:
                found = find(doc[p.index], [w for ws in p.streams.values() for w in ws])
                if found:
                    out[p.index] = found
    write_json(cache, out)
    return out


def marks_for(s: Settings, sha: str, path: Path, pages: list[PageData]) -> dict[int, list[list[float]]]:
    """Tinte, die kein Wort ist (unterschriften.py)."""
    from .unterschriften import ink_marks
    return _per_page(s, "marken", MARKEN_VERSION, sha, path, pages, ink_marks)


def codes_for(s: Settings, sha: str, path: Path, pages: list[PageData]) -> dict[int, list[list[float]]]:
    """QR- und Strichcodes (codes.py)."""
    from .codes import find_codes
    return _per_page(s, "codes", CODES_VERSION, sha, path, pages, find_codes)


def _analyse_job(path: Path) -> dict:
    s: Settings = _W["settings"]
    rel = path.relative_to(s.eingang).as_posix()
    with _an(rel):
        return _analyse_doc(s, path, rel)


def _analyse_doc(s: Settings, path: Path, rel: str) -> dict:
    try:
        sha = _sha256(path)
        cache = _cache_path(s, "analyse", sha)
        hit = False
        cached = read_json(cache)
        if isinstance(cached, dict) and cached.get("key") == _ocr_key(s) and "pages" in cached:
            pages = load_pages(s, sha)
            hit = True
        else:
            pages = analyse(path, s.opt("ocr_sprache"), s.opt("ocr"), int(s.opt("ocr_dpi")),
                            s.opt("tesseract_pfad"))
            write_json(cache, {"key": _ocr_key(s), "pages": [p.to_json() for p in pages]})
        keep_orgs = s.opt("organisationen") == "behalten"
        cues = [f.to_list() for p in pages for st, words in p.streams.items()
                for f in cue_findings(p.index, st, words, s.exceptions, keep_orgs)]
        doctors, patients = set(), set()
        if s.opt("aerzte") == "behalten":
            from .aerzte import names
            doctors, patients = names(pages)
        try:
            from .live import page_images
            live = page_images(path, pages, s.intern / "vorschau" / sha[:16])
            if live:
                from .live import finding_boxes
                keep = doctors - patients - _profile_tokens(_W["terms"])
                rules = [f for f in _rule_findings(s, pages, _W["matcher"]) if _keep(s, f) and not _doctor(f, keep)]
                boxes = finding_boxes(pages, rules)
                live = [{**img, "rules": boxes.get(img["page"], [])} for img in live]
        except Exception:
            live = []  # die Live-Ansicht ist nur Anzeige und darf den Lauf nie stören
        return {"rel": rel, "sha": sha, "hit": hit, "cues": cues, "pages": len(pages), "live": live,
                "aerzte": sorted(doctors), "patienten": sorted(patients)}
    except Exception as e:  # ein kaputtes Dokument darf den Lauf nicht stoppen
        return {"rel": rel, "error": fehlertext(e), "bericht": bericht(e, "lesen")}


def _rule_findings(s: Settings, pages: list[PageData], matcher: TermMatcher) -> list[Finding]:
    """Alles, was ohne KI erkannt wird: Begriffe, Muster (Telefon, Nummern, Daten), Hinweiswörter, seltene
    Erkrankungen. Dieselbe Funktion speist Schwärzung und Live-Ansicht."""
    keep_orgs = s.opt("organisationen") == "behalten"
    rare = rare_matcher(str(s.opt("seltene_erkrankungen")))
    found: list[Finding] = []
    for p in pages:
        for st, words in p.streams.items():
            to = stream_text(words)
            found += term_findings(p.index, st, words, matcher)
            found += pattern_findings(p.index, st, words, to)
            found += cue_findings(p.index, st, words, s.exceptions, keep_orgs, to)
            if rare:
                found += [Finding(p.index, st, tuple(range(h.start, h.end)), "SELTENE_ERKRANKUNG",
                                  f"selten:{h.code}", "selten", 1.0, h.text)
                          for h in rare.find([w.text for w in words])]
    return found


def _fachwort(f: Finding) -> bool:
    from .diagnoses import common_diagnosis
    return harmless_model_text(f.text) or common_diagnosis(f.text, f.category)


# Welche Art von Angaben zu welchem Schalter unter »Was geschwärzt wird« gehört
GRUPPE = {"PERSON": "personen", "ADRESSE": "adressen", "ORT": "adressen", "TELEFON": "kontakt", "EMAIL": "kontakt",
          "URL": "kontakt", "KENNUMMER": "nummern", "NUMMER": "nummern", "IBAN": "nummern"}


def enabled(s: Settings, category: str) -> bool:
    """Soll diese Art von Angaben überhaupt geschwärzt werden?"""
    if category == "GEBURTSDATUM":
        return s.opt("geburtsdatum") != "aus"
    if category == "DATUM":
        return s.opt("datumsangaben") == "schwaerzen"
    if category == "ORGANISATION":
        return s.opt("organisationen") != "behalten"
    group = GRUPPE.get(category)
    return group is None or (s.opt("schwaerzen") or {}).get(group, True) is not False


def leak_categories(s: Settings) -> set[str]:
    """Was die Gegenprüfung im fertigen Dokument nachschwärzt: nur, was auch geschwärzt werden soll."""
    from .output import LEAK_CATEGORIES
    return {c for c in LEAK_CATEGORIES | {"DATUM"} if enabled(s, c)}


def _keep(s: Settings, f: Finding) -> bool:
    """Gilt der Fund nach den Einstellungen? Eigene Begriffe gelten immer, alles andere nur, wenn seine Art
    eingeschaltet ist."""
    if f.source != "begriff" and not enabled(s, f.category):
        return False
    if f.category == "DATUM" and s.opt("datumsangaben") != "schwaerzen":
        return False
    if f.source in ("profil", "begriff", "selten"):
        return True
    if s.opt("organisationen") == "behalten" and f.category == "ORGANISATION":
        return False
    if f.source == "ki" and f.confidence < float(s.opt("ki_vorschlag_schwelle")):
        return False
    if f.source == "deid" and f.confidence < float(s.opt("deid_schwelle")):
        return False
    if f.source in ("ki", "deid", "sprachmodell") and not plausible_model_finding(f.text, f.category, f.source):
        return False
    if f.source == "hinweiswort" and _fachwort(f):
        return False  # "Oberarzt Nephrologie": das Wort nach der Rolle ist eine Fachrichtung, kein Name
    return not is_exception(f.text, s.exceptions)


def _profile_tokens(terms: list[Term]) -> set[str]:
    from .aerzte import tokens
    return {t for term in terms if term.source == "profil" and term.category == "PERSON" for t in tokens(term.text)}


def _doctor(f: Finding, doctors: set[str]) -> bool:
    """Ein Arztname, der nach den Einstellungen stehen bleibt. Profil und eigene Begriffe gelten immer."""
    if not doctors or f.category != "PERSON" or f.source in ("profil", "begriff"):
        return False
    from .aerzte import is_doctor
    return is_doctor(f.text, doctors)


def _kept_doctors(s: Settings, analysed: list[dict], terms: list[Term]) -> set[str]:
    """Namensteile von Ärzten im ganzen Bestand, ohne alles, was irgendwo als Patient oder im Profil vorkommt."""
    if s.opt("aerzte") != "behalten":
        return set()
    doctors = {t for a in analysed for t in a.get("aerzte", [])}
    patients = {t for a in analysed for t in a.get("patienten", [])}
    return doctors - patients - _profile_tokens(terms)


KONSENS_UNSICHER = 0.6


def _konsens(s: Settings, sha: str, found: list[Finding], key: str) -> list[Finding]:
    """Funde des zweiten Modells dazu. Was nur eines der beiden Modelle nennt, wird trotzdem geschwärzt, gilt aber
    als unsicher und steht im Editor gelb oben."""
    cache = read_json(_cache_path(s, "sprachmodell2", f"{sha}-{key}"))
    if not isinstance(cache, list):
        return found
    zweite = [Finding.from_list(v) for v in cache]
    words = lambda fl: {(f.page, f.stream, w) for f in fl for w in f.words}  # noqa: E731
    eins, zwei = words(f for f in found if f.source == "sprachmodell"), words(zweite)

    def abgleich(f: Finding, andere: set) -> Finding:
        if all((f.page, f.stream, w) in andere for w in f.words):
            return f
        return replace(f, confidence=min(f.confidence, KONSENS_UNSICHER))
    return ([abgleich(f, zwei) if f.source == "sprachmodell" else f for f in found]
            + [abgleich(f, eins) for f in zweite])


def _zweites(s: Settings) -> str | None:
    """Konsens (experimentell): das zweite Sprachmodell, wenn eingeschaltet und heruntergeladen."""
    cfg = s.opt("sprachmodell") or {}
    if not (experiment(s, "konsens") and cfg.get("aktiv") and cfg.get("quelle", "tacita") == "tacita"):
        return None
    from . import llm_runtime
    erstes = llm_runtime.aufgeloest(cfg.get("stufe"), **llm_wahl(s))
    zweites = llm_runtime.zweites_modell(llm_runtime._hardware(), erstes, **llm_wahl(s))
    return zweites if zweites and llm_runtime.nutzbar(zweites) else None


def _zweites_fehlt(s: Settings) -> str | None:
    cfg = s.opt("sprachmodell") or {}
    if not (experiment(s, "konsens") and cfg.get("aktiv")) or _zweites(s):
        return None
    if cfg.get("quelle", "tacita") != "tacita":
        return "Konsens geht nur mit Tacitas eigenen Sprachmodellen"
    return "Konsens übersprungen: das zweite Sprachmodell ist nicht heruntergeladen (Einstellungen, Experimentell)"


def _doc_findings(sha: str, doctors: set[str] = frozenset(), konsens: str | None = None) -> list[Finding]:
    """konsens: Cache-Schlüssel des zweiten Sprachmodells, im Hauptprozess bestimmt (dort ist die Hardware bekannt)."""
    s: Settings = _W["settings"]
    matcher: TermMatcher = _W["matcher"]
    pages = load_pages(s, sha)
    found = _rule_findings(s, pages, matcher)
    for kind in ("ki", "sprachmodell"):
        cache = _cache_path(s, kind, f"{sha}-{_model_key(s, kind)}")
        found += [Finding.from_list(v) for v in read_json(cache) or []]
    if konsens:
        found = _konsens(s, sha, found, konsens)
    # Unsichere KI-Funde (zwischen Vorschlags- und Auto-Schwelle) werden vorsorglich geschwärzt und als Frage
    # gestellt. Wer "nicht schwärzen" antwortet, landet in ausnahmen.txt.
    kept = [f for f in found if _keep(s, f) and not _doctor(f, doctors)]
    kept += _propagate_in_document(pages, kept, s.exceptions)
    kept.sort(key=lambda f: (SOURCE_PRIORITY.get(f.source, 9), -len(f.words), f.page, f.stream, f.words))
    covered: set[tuple[int, str, int]] = set()
    result = []
    for f in kept:
        keys = {(f.page, f.stream, w) for w in f.words}
        if keys <= covered:
            continue
        covered |= keys
        result.append(f)
    result.sort(key=lambda f: (f.page, f.stream, f.words))
    return result


_PROPAGATE = {"PERSON", "ORGANISATION", "ORT"}
_KURZWOERTER = frozenset("""er es du wir ihr sie ob so da do im am um zu an in ab je ja no to be he we me us or if it is
at on by of as up go ok mo di mi fr sa dr pd oa ca vs""".split())


def _propagate_in_document(pages: list[PageData], found: list[Finding], exceptions) -> list[Finding]:
    """Was irgendwo im Dokument als Name erkannt wurde, wird im ganzen Dokument gesucht: der Patient aus der
    Kopfzeile auch als "Frau X" im Text, als Nachname allein, mit Tippfehlern und in der anderen Textebene."""
    terms: list[Term] = []
    seen: set[str] = set()

    def add(text: str, f: Finding, part: bool = False):
        text = text.strip(" ,.;:")
        key = fold(text, False)
        # Zweibuchstabige Namensteile (Qi, Ho, Lu) nur, wenn sie kein normales Wort sind ("Er", "Do")
        too_short = len(key) < 2 or (len(key) == 2 and (not part or not text[:1].isupper()
                                                         or text.lower() in common_words(False)
                                                         or text.lower() in _KURZWOERTER))
        if too_short or key in seen or is_numeric(text):
            return
        eponym = is_exception(text, exceptions)
        if eponym and not part:
            return
        seen.add(key)
        # Namensteile, die auch Wörter oder Krankheitsnamen sind (Leber, Alzheimer), nur im Namenskontext
        guard = len(text.split()) == 1 and (_is_word(text) or eponym or len(key) == 2)
        terms.append(Term(text, f.category, "dokument", f.entity, f.label, capital_only=guard, word_guard=guard))

    for f in found:
        if f.category not in _PROPAGATE or f.source == "dokument":
            continue
        add(f.text, f)
        parts = [w for w in re.split(r"[\s,]+", f.text) if w and not w.endswith(".")]
        if f.category == "PERSON" and len(parts) > 1:
            for part in parts:
                if len(fold(part, False)) >= 2:
                    add(part, f, part=True)
    if not terms:
        return []
    # Hat das Sprachmodell beim Namen gezögert (experimentell), bleibt auch jede weitere Fundstelle unsicher
    unsure: dict[str, float] = {}
    for f in found:
        if f.source == "sprachmodell" and f.confidence < 0.75:
            unsure[f.entity] = min(unsure.get(f.entity, 1.0), f.confidence)
    matcher = TermMatcher(terms)
    out = []
    for p in pages:
        for st, words in p.streams.items():
            for m in term_findings(p.index, st, words, matcher):
                out.append(replace(m, confidence=unsure[m.entity]) if m.entity in unsure else m)
    return out


def _findings_job(item: tuple[str, str, list[str], str | None]) -> tuple[str, list[list]]:
    rel, sha, doctors, konsens = item
    try:
        with _an(rel):
            taetigkeit.melde("Sucht Namen, Adressen und Nummern")
            return rel, [f.to_list() for f in _doc_findings(sha, set(doctors), konsens)]
    except Exception as e:
        return rel, [["ERROR", fehlertext(e), bericht(e, "funde")]]


def _render_job(job: dict) -> dict:
    with _an(job["rel"]):
        return _render_doc(job)


def _same_file(s: Settings, job: dict) -> None:
    """Die Balken stammen aus der Analyse dieser Fassung. Eine inzwischen überschriebene Datei bekäme falsche."""
    if hashlib.sha256((s.eingang / job["rel"]).read_bytes()).hexdigest() != job["sha"]:
        raise UnreadablePage("Die Datei wurde während des Laufs geändert. Bitte noch einmal starten.")


def _render_doc(job: dict) -> dict:
    s: Settings = _W["settings"]
    res = DocResult(job["rel"], job["out_rel"])
    try:
        _same_file(s, job)
        pages = load_pages(s, job["sha"])
        findings = [Finding.from_list(v) for v in job["findings"]]
        labels = dict(enumerate(job["labels"]))
        res.pages = len(pages)
        res.ocr_pages = sum(1 for p in pages if "ocr" in p.streams)
        res.findings = len(findings)
        cats = leak_categories(s)
        # Prüf-Matcher: bekannte Begriffe der eingeschalteten Arten plus alles, was in diesem Dokument ganz
        # geschwärzt wurde. Ein teilweise geschwärztes Geburtsdatum darf nicht als Rest gelten.
        partial = {c for c, on in (("GEBURTSDATUM", s.opt("geburtsdatum") in ("tag", "tag_monat")),
                                    ("TELEFON", s.opt("telefon") == "vorwahl")) if on}
        doc_terms = [Term(f.text, f.category, "nachpruefung") for f in findings
                     if f.category != "DATUM" and f.category not in partial
                     and len(fold(f.text, False)) >= 3]
        known = [t for t in _W["terms"] if t.source == "begriff" or enabled(s, t.category)
                 and t.category not in partial]
        verify_matcher = TermMatcher(known + doc_terms)
        cuts, partial_labels = _partial_cuts(s, pages, findings, labels)
        boxes = boxes_for(pages, findings, labels, cuts)
        from .bearbeiten import manual_boxes
        boxes += manual_boxes(pages, job.get("manuell") or [])
        if s.opt("unterschriften") != "behalten":
            from .unterschriften import signature_boxes
            frei_marks = set(job.get("frei_marks") or [])
            marks = marks_for(s, job["sha"], s.eingang / job["rel"], pages)
            boxes += [b for k, b in signature_boxes(pages, findings, marks) if k not in frei_marks]
        if s.opt("codes") != "behalten":
            from .codes import code_boxes
            frei_marks = set(job.get("frei_marks") or [])
            codes = codes_for(s, job["sha"], s.eingang / job["rel"], pages)
            boxes += [b for k, b in code_boxes(pages, codes) if k not in frei_marks]
        if job.get("bild"):
            from .seitenbild import bild_boxes
            frei_marks = set(job.get("frei_marks") or [])
            boxes += [b for k, b in bild_boxes(job["bild"]) if k not in frei_marks]
        released = [Finding.from_list(v) for v in job.get("frei_funde") or []]
        allowed = boxes_for(pages, released, {i: "" for i in range(len(released))}) + kept_areas(pages, findings, cuts)
        allowed_words = {t for f in released for t in f.text.split()}
        out_pdf = s.ausgang / f"{job['out_rel']}.pdf"
        rendered, extra = render_pdf(
            s.eingang / job["rel"], out_pdf, boxes, int(s.opt("ausgabe_dpi")), s.opt("pruefung") != "aus",
            s.opt("ocr_sprache"), verify_matcher, cats, s.opt("tesseract_pfad"),
            {p.index: p.ocr_rotation for p in pages}, s.intern / "vorschau" / job["sha"][:16], allowed)
        text = render_text(pages, findings, labels, boxes + extra, cuts, partial_labels)
        text, healed_text = heal_text(text, verify_matcher, cats, allowed_words)
        txt = s.ausgang / f"{job['out_rel']}.txt"
        txt.write_text(text, encoding="utf-8")
        fix_times(txt)
        try:
            _same_file(s, job)
        except UnreadablePage:
            out_pdf.unlink(missing_ok=True)
            txt.unlink(missing_ok=True)
            raise
        res.healed = rendered.healed + healed_text
        res.reasons += rendered.leaks_left
        res.reasons += job.get("modell_fehler", [])
        if healed_text:
            res.reasons.append(f"Textausgabe: {healed_text} Reste nachträglich ersetzt")
        if job.get("geprueft"):
            # Von Hand angesehen: unsicheres Lesen ist erledigt, bleibt aber als Hinweis sichtbar
            res.hints += [f"Von Hand geprüft: {r}" for r in risk_reasons(pages)]
        else:
            res.reasons += risk_reasons(pages)
        if s.persons and not any(f.source == "profil" and f.category == "PERSON" for f in findings):
            res.hints.append("Kein Name aus dem Profil gefunden")
        if job.get("freed"):
            res.hints.append("Vom Sprachmodell freigegeben: " + ", ".join(job["freed"]))
        if rendered.healed:
            res.hints.append(f"{rendered.healed} Stellen bei der Gegenprüfung nachgeschwärzt")
        res.status = "PRÜFEN" if res.reasons else "OK"
        previews = rendered.previews
    except Exception as e:
        res.status = "FEHLER"
        res.reasons.append(fehlertext(e))
        res.bericht = bericht(e, "schwaerzen")
        previews = []
    return {**asdict(res), "previews": previews}


def _partial_cuts(s: Settings, pages: list[PageData], findings: list[Finding], labels: dict[int, str]):
    """Geburtsdatum nur zum Teil, Telefon ohne Vorwahl (teilweise.py). Gilt nicht für eigene Begriffe."""
    from .teilweise import cuts_for
    opts = {"geburtsdatum": s.opt("geburtsdatum"), "telefon": s.opt("telefon")}
    marker = {"tag": "TT", "tag_monat": "TT.MM"}.get(opts["geburtsdatum"], "")
    cuts, partial_labels = {}, {}
    for i, f in enumerate(findings):
        if f.category not in ("GEBURTSDATUM", "TELEFON") or f.source == "begriff":
            continue
        words = pages[f.page].streams.get(f.stream, [])
        plan = cuts_for(f.category, [words[w].text if w < len(words) else "" for w in f.words], opts)
        if len(plan) < len(f.words) or any(v is not None for v in plan.values()):
            cuts[i] = plan
            if f.category == "GEBURTSDATUM":
                partial_labels[i] = marker
    return cuts, partial_labels


def kept_areas(pages, findings: list[Finding], cuts: dict[int, dict]) -> list:
    """Bewusst sichtbare Teile teilweise geschwärzter Funde (Monat und Jahr, Vorwahl). Die Gegenprüfung lässt sie
    in Ruhe, egal wie die Texterkennung sie liest."""
    import pymupdf

    from .output import Box
    from .teilweise import x_range
    out = []
    for i, plan in cuts.items():
        f = findings[i]
        words = pages[f.page].streams.get(f.stream, [])
        # Die geschwärzten Ziffern dieses Fundes: nur wer sie zeigt, ist ein echter Rest
        hidden = [words[wi].text if plan.get(pos) is None else words[wi].text[plan[pos][0]:plan[pos][1]]
                  for pos, wi in enumerate(f.words) if pos in plan and wi < len(words)]
        secret = "".join(c for c in "".join(hidden) if c.isdigit())
        for pos, wi in enumerate(f.words):
            if wi >= len(words):
                continue
            w = words[wi]
            if pos not in plan:
                out.append(Box(f.page, pymupdf.Rect(w.x0, w.y0, w.x1, w.y1), secret))
            elif plan[pos] is not None:
                a, b = plan[pos]
                fa, fb = x_range(w.text, (a, b))
                width = w.x1 - w.x0
                if b < len(w.text):
                    out.append(Box(f.page, pymupdf.Rect(w.x0 + width * fb, w.y0, w.x1, w.y1), secret))
                if a > 0:
                    out.append(Box(f.page, pymupdf.Rect(w.x0, w.y0, w.x0 + width * fa, w.y1), secret))
    return out


def risk_reasons(pages: list[PageData]) -> list[str]:
    reasons = []
    for p in pages:
        if p.blank or "ocr" not in p.streams:
            continue
        n = p.index + 1
        real = [w for w in p.ocr_words if any(c.isalnum() for c in w.text)]
        layer = [w for w in p.streams.get("layer", []) if w.text.strip()]
        if len(real) < 15 and len(layer) < 15:
            reasons.append(f"Seite {n}: kaum lesbarer Text (Foto, Handschrift oder schlechter Scan)")
            continue
        if not real or p.text_stream() == "layer":
            continue
        avg = sum(w.conf for w in real) / len(real)
        unsure = sum(1 for w in real if w.conf < 50) / len(real)
        if avg < 65:
            reasons.append(f"Seite {n}: schlecht lesbar (OCR-Sicherheit {avg:.0f} %)")
        elif unsure > 0.3:
            reasons.append(f"Seite {n}: viele unsichere Wörter ({unsure:.0%}), evtl. Handschrift")
    return reasons


# ---------------------------------------------------------------- Hauptablauf

# Die Modelle liefern immer alles ab der niedrigsten Schwelle (aggressiv), gefiltert wird in _keep. So muss beim
# Wechsel des Modus nichts neu gerechnet werden.
KI_MIN, DEID_MIN = 0.15, 0.003


def _model_key(s: Settings, kind: str) -> str:
    if kind == "ki":
        from .ner import CHUNK, OVERLAP
        name = f"{s.opt('ki_modell')}-{CHUNK}-{OVERLAP}-{KI_MIN}"
    elif kind == "deid":
        name = f"{s.opt('ki_zweitmodell')}-{s.opt('datumsangaben')}-{DEID_MIN}"
    elif kind == "sprachmodell2":
        name = f"tacita-{_zweites(s)}-konsens" + "-unsicherheit" * experiment(s, "unsicherheit")
    else:
        llm = s.opt("sprachmodell") or {}
        from .llm_runtime import aufgeloest, nutzbar
        stufe = nutzbar(aufgeloest(llm.get("stufe"), **llm_wahl(s))) or llm.get("stufe")
        name = (f"tacita-{stufe}" if llm.get("quelle", "tacita") == "tacita"
                else f"{llm.get('modell')}-{llm.get('adresse')}")
        name += "-unsicherheit" * experiment(s, "unsicherheit") + "-seitenbild" * sieht(s)
    return hashlib.sha256(f"{name}-{ANALYSE_VERSION}".encode()).hexdigest()[:12]


_SAMMLER: taetigkeit.Sammler | None = None
_VORAB: dict[str, tuple[str, Future]] = {}  # Art → (Schlüssel, Laden) der vorab geladenen Modelle
_VORAB_LOCK = threading.Lock()
_LADER: queue.Queue | None = None
_POOL: "_Pool | None" = None


def _vorab_schluessel(s: Settings, kind: str) -> str:
    return f"{_model_key(s, kind)}-{s.opt('ki_gpu')}-{(s.opt('sprachmodell') or {}).get('aktiv')}"


def vorladen(s: Settings) -> None:
    """Lädt KI- und Klinik-Modell im Hintergrund, damit ein Lauf nicht auf sie wartet. Schon geladene oder ladende
    Modelle mit gleichem Schlüssel bleiben, abgeschaltete werden vergessen (Speicher). Ein Lauf verbraucht sie:
    danach liegen sie nicht mehr im Speicher, der Aufrufer lädt bei Bedarf neu."""
    global _LADER
    kinds = [k for k, on in (("ki", bool(s.opt("ki_erkennung"))),
                             ("deid", bool(s.opt("ki_erkennung")) and bool(s.opt("ki_zweitmodell")))) if on]
    with _VORAB_LOCK:
        for kind in set(_VORAB) - set(kinds):
            _VORAB.pop(kind)[1].cancel()  # noch in der Schlange: lädt dann gar nicht erst
        for kind in kinds:
            key = _vorab_schluessel(s, kind)
            held = _VORAB.get(kind)
            if held and held[0] == key and not (held[1].done() and held[1].exception() is not None):
                continue
            if held:
                held[1].cancel()
            if _LADER is None:
                # ein Faden, nacheinander: zwei Fäden, die gleichzeitig transformers importieren, sehen halbfertige
                # Module. Daemon, damit ein Laden beim Beenden der App nicht wartet.
                _LADER = queue.Queue()
                threading.Thread(target=_lade_schleife, args=(_LADER,), daemon=True, name="vorladen").start()
            fut: Future = Future()
            _VORAB[kind] = (key, fut)
            _LADER.put((fut, s, kind))


def _lade_schleife(q: queue.Queue) -> None:
    while True:
        fut, s, kind = q.get()
        if not fut.set_running_or_notify_cancel():
            continue
        try:
            fut.set_result(_load_model(s, kind))
        except BaseException as e:  # noqa: BLE001 - der Lauf, der das Modell braucht, bekommt den Fehler
            fut.set_exception(e)


def _vorab_nehmen(s: Settings, kind: str) -> Future | None:
    """Das vorab geladene Modell, wenn es zu den Einstellungen dieses Laufs passt. Es gehört danach dem Lauf."""
    with _VORAB_LOCK:
        held = _VORAB.pop(kind, None)
    if held and held[0] == _vorab_schluessel(s, kind):
        return held[1]
    if held:
        held[1].cancel()
    return None


def vergessen() -> None:
    """Alle vorab geladenen Modelle freigeben."""
    with _VORAB_LOCK:
        for _key, fut in _VORAB.values():
            fut.cancel()
        _VORAB.clear()


class _Pool:
    """Ein Prozess-Pool für den ganzen Lauf, in der App auch über Läufe hinweg (WARM_HALTEN). Jeder neue Worker
    startet Python und baut Orphanet und Diagnosen auf, etwa 3 s Rechenzeit je Prozess. Einstellungen und Begriffe
    wechseln zwischen Läufen und Phasen (Gelerntes kommt dazu): sie liegen als Datei im internen Ordner, jeder
    Auftrag nennt sie, ein Worker lädt sie nur bei einem Wechsel neu."""

    def __init__(self, settings: Settings, workers: int):
        self.settings, self.workers, self.ex, self.files = settings, workers, None, {}

    def fuer(self, settings: Settings) -> None:
        if settings is not self.settings:
            self.aufraeumen()
            self.settings = settings

    @property
    def kaputt(self) -> bool:
        # _broken setzt Python erst, wenn sein Verwaltungsfaden den toten Prozess bemerkt hat: zu spät für einen
        # Lauf, der gleich danach startet. Deshalb auch selbst nachsehen, ob alle Worker noch leben.
        if self.ex is None:
            return False
        procs = list((getattr(self.ex, "_processes", None) or {}).values())
        return bool(getattr(self.ex, "_broken", False)) or any(not p.is_alive() for p in procs)

    def _executor(self) -> ProcessPoolExecutor:
        if self.ex is None:
            # spawn wie unter Windows: kein fork eines Prozesses, der schon KI-Threads hat
            self.ex = ProcessPoolExecutor(max_workers=self.workers, mp_context=multiprocessing.get_context("spawn"),
                                          initializer=_init_worker, initargs=(self.settings, [], _meldungen()))
        return self.ex

    def map(self, fn, items, terms):
        items = list(items)
        if self.workers <= 1 or len(items) <= 1:
            _init_worker(self.settings, terms)
            yield from map(fn, items)
            return
        ex = self._executor()
        ctx = self._file("einstellungen", self.settings), self._file("begriffe", terms)
        futures = [ex.submit(_task, fn, ctx, item) for item in items]
        try:
            for f in futures:
                yield f.result()
        finally:  # bei Abbruch laufen nur noch die schon gestarteten Dokumente zu Ende
            for f in futures:
                f.cancel()
            if _SAMMLER is not None:
                _SAMMLER.vergiss_worker()

    def aufwaermen(self) -> None:
        """Alle Worker starten und ihre Tabellen bauen lassen, ohne darauf zu warten. Jeder Auftrag dauert Sekunden,
        so nimmt jeder Worker genau einen."""
        if self.workers <= 1:
            threading.Thread(target=_aufwaermen, args=(self.settings,), daemon=True).start()
            return
        ctx = self._file("einstellungen", self.settings), self._file("begriffe", [])
        for _ in range(self.workers):
            self._executor().submit(_task, _aufwaermen, ctx, None)

    def _file(self, kind: str, obj) -> str:
        key = kind, id(obj), len(obj) if isinstance(obj, list) else 0
        if key not in self.files:
            # nie derselbe Name zweimal: ein Worker lädt nur bei neuem Pfad neu
            path = self.settings.intern / f"{kind}-{os.getpid()}-{next(_DATEI_NR)}.pickle"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pickle.dumps(obj))
            self.files[key] = str(path)
        return self.files[key]

    def aufraeumen(self) -> None:
        for path in self.files.values():
            Path(path).unlink(missing_ok=True)
        self.files = {}

    def close(self):
        if self.ex is not None:
            self.ex.shutdown(wait=True, cancel_futures=True)
        self.aufraeumen()


WARM_HALTEN = False  # die App setzt es: Worker überleben den Lauf, der nächste startet ohne Wartezeit
_DATEI_NR = itertools.count()
_POOL_LOCK = threading.Lock()
_MELDUNGEN = None


def _meldungen():
    """Eine Queue für die Tätigkeitsmeldungen aller Worker, solange der Prozess lebt: Worker überleben Läufe."""
    global _MELDUNGEN
    if _MELDUNGEN is None:
        _MELDUNGEN = multiprocessing.get_context("spawn").Queue()
    return _MELDUNGEN


def _workers(s: Settings) -> int:
    return int(s.opt("prozesse")) or max(1, (os.cpu_count() or 2) - 1)


def _pool(s: Settings, workers: int) -> _Pool:
    global _POOL
    with _POOL_LOCK:
        if _POOL is not None and (_POOL.workers != workers or _POOL.kaputt):
            _POOL.close()
            _POOL = None
        if _POOL is None:
            _POOL = _Pool(s, workers)
        _POOL.fuer(s)
        return _POOL


def pool_vorwaermen(s: Settings) -> None:
    """Worker-Prozesse schon vor dem ersten Lauf starten (App-Start). Laufen sie schon, bleibt alles, wie es ist."""
    with _POOL_LOCK:
        if _POOL is not None and _POOL.ex is not None and _POOL.workers == _workers(s) and not _POOL.kaputt:
            return
    _pool(s, _workers(s)).aufwaermen()


def pool_schliessen() -> None:
    global _POOL
    with _POOL_LOCK:
        if _POOL is not None:
            _POOL.close()
        _POOL = None


def _lauf_ende(ok: bool) -> None:
    """Nach einem Lauf: Pool behalten (App) oder schließen. Nach einem Fehler immer neu, er könnte am Pool liegen."""
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            return
        if WARM_HALTEN and ok and not _POOL.kaputt:
            _POOL.aufraeumen()
        else:
            _POOL.close()
            _POOL = None


def _aufwaermen(settings: Settings | None = None) -> None:
    """Was jeder Worker beim ersten Dokument sonst selbst aufbaut."""
    s = settings or _W["settings"]
    from .diagnoses import _common, vocabulary
    from .detect import _fach
    from .textnorm import common_words
    rare_matcher(str(s.opt("seltene_erkrankungen")))
    _common()
    vocabulary()
    _fach()
    common_words(True)
    common_words(False)


def _task(fn, ctx: tuple[str, str], item):
    """Auftrag im Worker: erst Einstellungen und Begriffe dieses Laufs sicherstellen, dann die eigentliche Arbeit."""
    settings_path, terms_path = ctx
    if _W.get("settings_path") != settings_path:
        _W.update(settings=pickle.loads(Path(settings_path).read_bytes()), settings_path=settings_path)
    if _W.get("terms_path") != terms_path:
        terms = pickle.loads(Path(terms_path).read_bytes())
        _W.update(terms=terms, matcher=TermMatcher(terms), terms_path=terms_path)
    return fn(item)


@contextlib.contextmanager
def _an(rel: str):
    """Für die Statuszeile: dieser Prozess arbeitet jetzt an rel."""
    taetigkeit.dokument(rel)
    try:
        yield
    finally:
        taetigkeit.fertig()


class Cancelled(BaseException):
    """BaseException, damit kein »except Exception« (Fehler je Dokument, Gegenlesen) ein Anhalten verschluckt."""


def _interruptible(fn, check, poll: float = 0.2):
    """Führt fn in einem Hilfsthread aus und fragt währenddessen check() ab. Bei Anhalten kehrt der Lauf
    sofort zurück; der Hilfsthread läuft ins Leere (der Sprachmodell-Server wird ohnehin beendet)."""
    box: dict = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001 - wird im aufrufenden Thread erneut geworfen
            box["error"] = e
    t = threading.Thread(target=target, daemon=True)
    t.start()
    while t.is_alive():
        check()
        t.join(poll)
    if "error" in box:
        raise box["error"]
    return box.get("value")


def run(ws: Path, progress: Callable[[str], None] | None = None,
        on_event: Callable[[dict], None] | None = None, cancel=None) -> RunResult:
    """progress bekommt Textzeilen (Kommandozeile), on_event strukturierte Ereignisse (App), cancel ist ein
    threading.Event: gesetzt, endet der Lauf nach den gerade laufenden Dokumenten."""
    global _SAMMLER
    send = on_event or (lambda _e: None)
    done: list[dict] = []

    def emit(e: dict):  # »done« erst nach dem Aufräumen: danach muss sofort ein neuer Lauf starten können
        done.append(e) if e.get("event") == "done" else send(e)
    sammler = taetigkeit.Sammler(send)
    sammler.lies(_meldungen())
    taetigkeit.verbinde(sammler.put)
    _SAMMLER = sammler
    ok = False
    try:
        result = _run(ws, progress, emit, cancel)
        ok = True
    except Cancelled:
        ok = True  # Anhalten: die Worker rechnen ihr Dokument zu Ende und bleiben für den nächsten Lauf
        raise
    finally:
        fix_folder_times(Path(ws) / AUSGANG)
        _lauf_ende(ok)
        _SAMMLER = None
        taetigkeit.verbinde(None)
        sammler.schluss()
    for e in done:
        send(e)
    return result


def _run(ws: Path, progress, emit, cancel) -> RunResult:
    say = progress or (lambda _m: None)

    def check():
        if cancel is not None and cancel.is_set():
            raise Cancelled()
    netguard.install()
    s = load_settings(ws)
    for d in (s.eingang, s.ausgang, s.intern):
        d.mkdir(parents=True, exist_ok=True)
    workers = _workers(s)
    files = sorted((p for p in s.eingang.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED),
                   key=lambda p: p.relative_to(s.eingang).as_posix())
    skipped = sorted(p.relative_to(s.eingang).as_posix() for p in s.eingang.rglob("*")
                     if p.is_file() and p.suffix.lower() not in SUPPORTED and not p.name.startswith("."))
    base_terms = profile_terms(s) + s.user_terms

    # KI- und Klinik-Modell laden, während die Dokumente gelesen werden, falls die App sie nicht schon geladen hat
    vorladen(s)

    # 1. Lesen + OCR (alte Live- und Editorbilder vorher weg: nur Anzeige, aber ungeschwärzte Originale)
    shutil.rmtree(s.intern / "vorschau", ignore_errors=True)
    shutil.rmtree(s.intern / "bearbeiten", ignore_errors=True)
    analysed, errors, hits = [], {}, 0
    berichte: dict[str, dict | None] = {}
    emit({"event": "phase", "name": "lesen", "total": len(files)})
    streams = _start_streams(s, len(files), say, emit, check) if workers > 1 and len(files) > 1 else None
    try:
        reading = enumerate(_pool(s, workers).map(_analyse_job, files, base_terms), 1)
        for i, r in reading:
            if "error" in r:
                errors[r["rel"]] = r["error"]
                berichte[r["rel"]] = r.get("bericht")
            else:
                analysed.append(r)
                hits += r["hit"]
            if streams:
                streams[0].put(r if "error" not in r else {"rel": r["rel"], "skip": True})
            say(f"[{i}/{len(files)}] gelesen: {r['rel']}")
            emit({"event": "progress", "phase": "lesen", "done": i, "total": len(files), "doc": r["rel"],
                  "seiten": r.get("pages", 0)})
            if r.get("live"):
                emit({"event": "focus", "phase": "lesen", "doc": r["rel"], "pages": r["live"]})
            check()
    finally:
        if streams:
            streams[0].close()

    # 2. KI und Sprachmodell (KI und Klinik-Sprachmodell liefen beim Lesen schon mit, wenn es mehrere Prozesse gibt)
    extra = defaultdict(list)
    if streams:
        extra = _finish_streams(streams, check)
    done_kinds = tuple(lane["kind"] for lane in streams[1]) if streams else ()
    notes: list[str] = []
    for rel, found in _run_models(s, analysed, base_terms, say, emit, check, skip=done_kinds, notes=notes).items():
        extra[rel] += found
    konsens = _model_key(s, "sprachmodell2") if _zweites(s) else None
    if konsens:  # schon fürs Lernen: was nur ein Modell nennt, wird nicht ungefragt im ganzen Bestand gesucht
        eins_key = _model_key(s, "sprachmodell")
        for a in analysed:
            eins = [Finding.from_list(v) for v in read_json(_cache_path(s, "sprachmodell", f"{a['sha']}-{eins_key}"))
                    or []]
            rest = [f for f in extra.get(a["rel"], []) if f.source != "sprachmodell"]
            extra[a["rel"]] = _konsens(s, a["sha"], rest + eins, konsens)

    # 3. Lernen
    check()
    emit({"event": "phase", "name": "lernen", "total": len(analysed)})
    taetigkeit.melde("Lernt Namen über alle Dokumente hinweg")
    doctors = _kept_doctors(s, analysed, base_terms)
    suggestions, learned = _learn(s, analysed, extra, base_terms, doctors)
    _add_context(s, suggestions, analysed)
    all_terms = base_terms + learned

    # 4. Funde je Dokument
    by_rel = {a["rel"]: a for a in analysed}
    findings: dict[str, list[list]] = {}
    emit({"event": "phase", "name": "funde", "total": len(analysed)})
    auftraege = [(a["rel"], a["sha"], sorted(doctors), konsens) for a in analysed]
    for rel, flist in _pool(s, workers).map(_findings_job, auftraege, all_terms):
        if flist and flist[0][0] == "ERROR":
            errors[rel] = flist[0][1]
            berichte[rel] = flist[0][2] if len(flist[0]) > 2 else None
        else:
            findings[rel] = flist
        check()

    # 4b. Gegenlesen: das Sprachmodell prüft zweifelhafte KI-Funde im Satzzusammenhang
    findings, freed = _review(s, by_rel, findings, suggestions, emit, check)

    # 5. Platzhalter und sichere Ausgabenamen
    registry = Registry(s.intern / "zuordnung.json")
    surrogates = Surrogates(s.intern / "ersatz.key") if s.opt("ersetzen") == "ersatznamen" else None
    name_matcher = TermMatcher(all_terms)
    status_path = s.intern / "status.json"
    status = read_json(status_path) or {}
    used_names: set[str] = set()
    jobs, results = [], {}
    for rel in sorted(findings):
        flist = [Finding.from_list(v) for v in findings[rel]]
        labels = [registry.label(f.category, f.entity, f.label) for f in flist]
        # Was im Text steht: Platzhalter oder, auf Wunsch, ein Ersatzwert ("hiding in plain sight")
        if surrogates is not None:
            labels = [surrogates.value(f.category, f.entity, f.text) for f in flist]
        else:
            labels = [f"[{x}]" for x in labels]
        out_rel = _unique(safe_relpath(rel, name_matcher), used_names)
        # Manuelle Entscheidungen (bearbeiten.py): freigegebene Funde fallen weg, eigene Balken kommen dazu
        from .bearbeiten import key as fkey
        from .bearbeiten import save_funde
        sha = by_rel[rel]["sha"]
        save_funde(s, sha, flist, {fkey(f): lab for f, lab in zip(flist, labels)})
        job = _doc_job(s, rel, sha, out_rel, findings[rel], labels, sorted({f.text for f, _ in freed.get(rel, [])}))
        if by_rel[rel].get("modell_fehler"):
            job["modell_fehler"] = by_rel[rel]["modell_fehler"]
        fp = _fingerprint(s, job)
        prev = status.get(rel)
        outputs_exist = all((s.ausgang / f"{out_rel}{ext}").exists() for ext in (".pdf", ".txt"))
        if prev and prev.get("fp") == fp and outputs_exist and prev["result"]["status"] != "FEHLER":
            results[rel] = DocResult(**prev["result"])
            prev["auftrag"] = _auftrag(job)
        else:
            job["fp"] = fp
            jobs.append(job)
    registry.save()

    # 6. Schwärzen + Gegenprüfung
    current_outputs = {r.out_relpath for r in results.values()} | {j["out_rel"] for j in jobs}
    for prev_rel, prev in status.items():
        old = prev.get("result", {}).get("out_relpath")
        # Nur umbenannte Ergebnisse ersetzen. Ist das Original weg, bleibt das Ergebnis: Es ist oft das Einzige, was übrig ist.
        if old and old not in current_outputs and prev_rel in by_rel:
            for ext in (".pdf", ".txt"):
                (s.ausgang / f"{old}{ext}").unlink(missing_ok=True)
    fps = {j["rel"]: j["fp"] for j in jobs}
    jobs_by_rel = {j["rel"]: j for j in jobs}
    emit({"event": "phase", "name": "schwaerzen", "total": len(jobs)})
    try:
        for i, r in enumerate(_pool(s, workers).map(_render_job, jobs, all_terms), 1):
            previews = r.pop("previews", [])
            res = DocResult(**r)
            results[res.relpath] = res
            if res.status != "FEHLER":
                status[res.relpath] = {"fp": fps[res.relpath], "result": r, "auftrag": _auftrag(jobs_by_rel[res.relpath])}
            if i % 25 == 0:  # Abbruch (Rechner aus) kostet höchstens 25 Dokumente
                _save_json(status_path, status)
            say(f"[{i}/{len(jobs)}] {res.status}: {res.relpath}" +
                (f" ({'; '.join(res.reasons)})" if res.reasons else ""))
            for pv in previews:
                emit({"event": "preview", "doc": res.relpath, "pages": res.pages, **pv})
            emit({"event": "doc_done", "doc": res.relpath, "status": res.status, "reasons": res.reasons,
                  "hints": res.hints, "out": res.out_relpath, "bericht": res.bericht})
            emit({"event": "progress", "phase": "schwaerzen", "done": i, "total": len(jobs), "doc": res.relpath,
                  "seiten": res.pages})
            check()
    finally:
        _save_json(status_path, status)
    for rel, err in errors.items():
        results[rel] = DocResult(rel, status="FEHLER", reasons=[err], bericht=berichte.get(rel))
        emit({"event": "doc_done", "doc": rel, "status": "FEHLER", "reasons": [err], "hints": [], "out": "",
              "bericht": berichte.get(rel)})
    _angriff(s, results, status, by_rel, emit, check, say)
    status = {k: v for k, v in status.items() if k in results}
    _save_json(status_path, status)

    docs = [results[k] for k in sorted(results)]
    from .report import write_report, write_suggestions
    taetigkeit.melde("Schreibt den Bericht")
    write_report(s, docs, skipped)
    write_suggestions(s, suggestions)
    if skipped:
        notes.append(_skipped_note(skipped))
    summary = {"ok": sum(d.status == "OK" for d in docs), "pruefen": sum(d.status == "PRÜFEN" for d in docs),
               "fehler": sum(d.status == "FEHLER" for d in docs), "neu": len(jobs),
               "fragen": sum(1 for g in suggestions if g.status == "vorschlag"), "hinweise": notes}
    say(f"Fertig: {summary['ok']} OK, {summary['pruefen']} prüfen, {summary['fehler']} Fehler. "
        f"Bericht: {ws / 'bericht.html'}")
    emit({"event": "done", "summary": summary})
    return RunResult(docs, suggestions, hits, len(jobs))


ANGRIFF = "Angriff: "


def _angriff(s: Settings, results: dict[str, DocResult], status: dict, by_rel: dict, emit, check, say):
    """Experimentell: das Sprachmodell greift jede fertige Textausgabe an und sucht, was die Person noch verrät.
    Treffer machen das Dokument zu PRÜFEN (von Hand geprüft: Hinweis). Antworten liegen je Ausgabetext im Cache."""
    on = experiment(s, "angriff") and (s.opt("sprachmodell") or {}).get("aktiv") and llm_available(s)
    ziele = [r for r in results.values() if r.status != "FEHLER" and r.relpath in by_rel]
    if on:
        emit({"event": "phase", "name": "angriff", "total": len(ziele)})
    key = _model_key(s, "sprachmodell")
    with contextlib.ExitStack() as stack:
        leser = None
        for i, res in enumerate(ziele, 1):
            check()
            alt = (len(res.reasons), len(res.hints))
            res.reasons = [r for r in res.reasons if not r.startswith(ANGRIFF)]
            res.hints = [h for h in res.hints if ANGRIFF not in h]
            hits = []
            if on:
                txt = s.ausgang / f"{res.out_relpath}.txt"
                text = txt.read_text(encoding="utf-8") if txt.exists() else ""
                cache = _cache_path(s, "angriff", hashlib.sha256(f"{text}-{key}".encode()).hexdigest()[:24])
                hits = read_json(cache)
                if not isinstance(hits, list):
                    if leser is None:
                        from .llm import Leser
                        url = _interruptible(lambda: _load_model(s, "sprachmodell", stack), check)
                        leser = stack.enter_context(Leser(url, (s.opt("sprachmodell") or {}).get("modell") or "lokal"))
                    from .llm import chunks
                    from .llm_runtime import MAX_ZEICHEN
                    taetigkeit.melde(f"Sprachmodell greift die Schwärzung an · {res.relpath}")
                    try:
                        futures = [leser.angreifen(part) for part in chunks(text, MAX_ZEICHEN)]
                        hits = [list(h) for fut in futures for h in _interruptible(fut.result, check)]
                    except Exception as e:  # noqa: BLE001 - ein Angriff ist eine Zugabe, kein Grund zum Abbruch
                        say(f"Angriff fehlgeschlagen: {res.relpath}: {fehlertext(e)}")
                        hits = None
                    if hits is not None:
                        write_json(cache, hits)
                hits = hits or []
            neu = [f"{ANGRIFF}»{t}« verrät womöglich die Person" + (f" ({g})" if g else "") for t, g in hits]
            from .bearbeiten import load as load_manual
            if neu and load_manual(s, by_rel[res.relpath]["sha"])["geprueft"]:
                res.hints += [f"Von Hand geprüft: {x}" for x in neu]
            else:
                res.reasons += neu
            if res.status != "FEHLER":
                res.status = "PRÜFEN" if res.reasons else "OK"
            if res.relpath in status:
                status[res.relpath]["result"] = asdict(res)
            if neu or alt != (len(res.reasons), len(res.hints)):
                emit({"event": "doc_done", "doc": res.relpath, "status": res.status, "reasons": res.reasons,
                      "hints": res.hints, "out": res.out_relpath, "bericht": res.bericht})
            if on:
                emit({"event": "progress", "phase": "angriff", "done": i, "total": len(ziele), "doc": res.relpath,
                      "seiten": res.pages})


def _doc_job(s: Settings, rel: str, sha: str, out_rel: str, raw: list[list], labels: list[str], freed: list[str]) -> dict:
    """Auftrag fürs Schwärzen eines Dokuments: Funde ohne die freigegebenen, eigene Balken, Haken »geprüft«."""
    from .bearbeiten import key as fkey
    from .bearbeiten import load as load_manual
    flist = [Finding.from_list(v) for v in raw]
    manual = load_manual(s, sha)
    frei = set(manual["frei"])
    keep = [i for i, f in enumerate(flist) if fkey(f) not in frei]
    job = {"rel": rel, "sha": sha, "out_rel": out_rel, "findings": [raw[i] for i in keep],
           "labels": [labels[i] for i in keep], "freed": freed, "manuell": manual["hinzu"],
           "frei_marks": sorted(k for k in frei if k.startswith(("sig:", "code:", "bild:"))),
           "frei_funde": [raw[i] for i, f in enumerate(flist) if fkey(f) in frei]}
    if manual["geprueft"]:  # nur wenn gesetzt, sonst ändert sich der Fingerabdruck alter Ergebnisse
        job["geprueft"] = True
    if bild := seitenbild_for(s, sha):
        job["bild"] = bild
    return job


def _fingerprint(s: Settings, job: dict) -> str:
    return hashlib.sha256(json.dumps([job, _render_options(s), ANALYSE_VERSION, RENDER_VERSION], ensure_ascii=False,
                                     sort_keys=True).encode()).hexdigest()


def _auftrag(job: dict) -> dict:
    """Was apply_manual vom letzten Lauf braucht, um ein Dokument ohne neuen Lauf neu zu schwärzen."""
    return {"sha": job["sha"], "out_rel": job["out_rel"], "freed": job["freed"]}


def apply_manual(ws: Path, rel: str, emit: Callable[[dict], None]) -> DocResult | None:
    """»Speichern« im Editor: schwärzt nur dieses Dokument neu, mit den Funden des letzten Laufs und den
    Entscheidungen aus dem Editor, samt Gegenprüfung. Kein Lesen, keine KI, kein Sprachmodell.
    None heißt: geht so nicht (Original geändert, noch nie geschwärzt), ein voller Lauf ist nötig."""
    from .bearbeiten import _funde_path
    netguard.install()
    s = load_settings(ws)
    status_path = s.intern / "status.json"
    status = read_json(status_path) or {}
    prev = status.get(rel) or {}
    src = s.eingang / rel
    out_rel = (prev.get("result") or {}).get("out_relpath")
    if not out_rel or not src.exists():
        return None
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    # Ergebnisse von vor 0.10 haben keinen Auftrag: Ausgabename steht im Ergebnis, Funde liegen je Prüfsumme
    auftrag = prev.get("auftrag") or {"sha": sha, "out_rel": out_rel, "freed": []}
    funde = _funde_path(s, sha)
    stored = read_json(funde)
    if sha != auftrag["sha"] or not isinstance(stored, list):
        return None
    job = _doc_job(s, rel, sha, auftrag["out_rel"], [raw for raw, _ in stored], [lab for _, lab in stored],
                   auftrag["freed"])
    try:
        load_pages(s, sha)
    except Exception:
        return None  # Analyse fehlt (aufgeräumt oder alte Version): voller Lauf
    _init_worker(s, profile_terms(s) + s.user_terms)
    r = _render_doc(job)
    r.pop("previews", None)
    res = DocResult(**r)
    if res.status != "FEHLER":
        status[rel] = {"fp": _fingerprint(s, job), "result": r, "auftrag": _auftrag(job)}
        _save_json(status_path, status)
    from .report import write_report
    docs = [DocResult(**v["result"]) for _k, v in sorted(status.items())]
    skipped = sorted(p.relative_to(s.eingang).as_posix() for p in s.eingang.rglob("*")
                     if p.is_file() and p.suffix.lower() not in SUPPORTED and not p.name.startswith("."))
    write_report(s, docs, skipped)
    fix_folder_times(s.ausgang)
    emit({"event": "doc_done", "doc": rel, "status": res.status, "reasons": res.reasons, "hints": res.hints,
          "out": res.out_relpath, "bericht": res.bericht})
    return res


_save_json = write_json


def _skipped_note(skipped: list[str]) -> str:
    kinds = ", ".join(sorted({Path(r).suffix.lower() or Path(r).name for r in skipped}))
    n = len(skipped)
    return f"{n} {'Datei' if n == 1 else 'Dateien'} übersprungen, Tacita kann sie nicht lesen ({kinds})"


def _render_options(s: Settings) -> list:
    return [s.opt(k) for k in ("ausgabe_dpi", "pruefung", "ocr_sprache", "datumsangaben", "schwaerzen",
                               "geburtsdatum", "telefon", "organisationen", "unterschriften", "codes")]


def _unique(rel: str, used: set[str]) -> str:
    cand, n = rel, 2
    while cand.lower() in used:
        cand = f"{rel}_{n}"
        n += 1
    used.add(cand.lower())
    return cand


_NAME_SPLIT = re.compile(r"([_\-\s.,()]+)")


def safe_relpath(rel: str, matcher: TermMatcher) -> str:
    """Datei- und Ordnernamen ohne personenbezogene Daten; Endung wird entfernt."""
    parts = rel.split("/")
    parts[-1] = parts[-1].rsplit(".", 1)[0]
    out = []
    for part in parts:
        pieces = _NAME_SPLIT.split(part)
        tokens = [(i, p) for i, p in enumerate(pieces) if p and not _NAME_SPLIT.fullmatch(p)]
        for m in matcher.find([p for _, p in tokens]):
            label = m.term.label or m.term.category
            for k in range(m.start, m.end):
                pieces[tokens[k][0]] = label if k == m.start else ""
        # Nummern, die wie IDs aussehen, ebenfalls entfernen
        cleaned = "".join(pieces)
        cleaned = re.sub(r"\b[A-Z]?\d{8,}\b", "NUMMER", cleaned)
        out.append(re.sub(r"[_\-\s]{2,}", "_", cleaned).strip("_- ") or "Dokument")
    return "/".join(out)


class _Strom:
    """Gelesene Dokumente für KI und Klinik-Sprachmodell, die schon während des Lesens rechnen. Jeder Leser bekommt
    alle Einträge in Reihenfolge; ein Eintrag mit »skip« steht für ein Dokument, das nicht gelesen werden konnte."""

    def __init__(self):
        self.items: list[dict] = []
        self.closed = False
        self.cond = threading.Condition()

    def put(self, item: dict):
        with self.cond:
            self.items.append(item)
            self.cond.notify_all()

    def close(self):
        with self.cond:
            self.closed = True
            self.cond.notify_all()

    def read(self, check):
        i = 0
        while True:
            with self.cond:
                while i >= len(self.items) and not self.closed:
                    self.cond.wait(0.2)
                    check()
                if i >= len(self.items):
                    return
                item = self.items[i]
            i += 1
            yield item


def _start_streams(s: Settings, total: int, say, emit, check) -> tuple[_Strom, list] | None:
    """KI und Klinik-Sprachmodell als eigene Fäden, die am Strom mitlesen. Beim Lesen sind die Worker ausgelastet,
    der Hauptprozess aber fast frei. Jeder Faden sammelt eigene Funde, gemischt wird in fester Reihenfolge."""
    if not s.opt("ki_erkennung"):
        return None
    strom, lanes = _Strom(), []
    for kind in ("ki", "deid") if s.opt("ki_zweitmodell") else ("ki",):
        lane = {"kind": kind, "extra": defaultdict(list), "error": None}

        def work(lane=lane):
            try:
                _run_kind(s, lane["kind"], strom.read(check), lane["extra"], {}, say, emit, check, None, total=total)
            except BaseException as e:  # noqa: BLE001 - wird im Hauptfaden erneut geworfen
                lane["error"] = e
        lane["thread"] = threading.Thread(target=work, daemon=True, name=f"strom-{kind}")
        lane["thread"].start()
        lanes.append(lane)
    return strom, lanes


def _finish_streams(streams, check) -> dict[str, list[Finding]]:
    strom, lanes = streams
    strom.close()
    for lane in lanes:
        while lane["thread"].is_alive():  # warten, aber Anhalten weiter beachten
            lane["thread"].join(0.2)
            check()
    extra: dict[str, list[Finding]] = defaultdict(list)
    for lane in lanes:  # erst KI, dann Klinik-Sprachmodell: dieselbe Reihenfolge wie nacheinander
        if lane["error"] is not None:
            raise lane["error"]
        for rel, found in lane["extra"].items():
            extra[rel] += found
    return extra


def _run_models(s: Settings, analysed: list[dict], base_terms: list[Term], say, emit=lambda _e: None,
                check=lambda: None, skip: tuple[str, ...] = (),
                notes: list[str] | None = None) -> dict[str, list[Finding]]:
    """KI und Sprachmodell laufen im Hauptprozess (ein Modell im Speicher), Ergebnisse werden zwischengespeichert.
    Ist das Sprachmodell nicht nutzbar, läuft der Rest ohne es, der Grund landet in notes."""
    extra: dict[str, list[Finding]] = defaultdict(list)
    llm_cfg = s.opt("sprachmodell") or {}
    kinds = [k for k, on in (("ki", bool(s.opt("ki_erkennung"))),
                             ("deid", bool(s.opt("ki_erkennung")) and bool(s.opt("ki_zweitmodell"))),
                             ("sprachmodell", bool(llm_cfg.get("aktiv")))) if on and k not in skip]
    if "sprachmodell" in kinds and analysed and (problem := llm_problem(s)):
        kinds.remove("sprachmodell")
        say(problem)
        if notes is not None:
            notes.append(problem)
    if "sprachmodell" in kinds and analysed:
        if _zweites(s):
            kinds.append("sprachmodell2")
        elif (hinweis := _zweites_fehlt(s)) and notes is not None:
            notes.append(hinweis)
    # Das Sprachmodell rechnet auf der GPU, KI- und Klinik-Modell auf der CPU: beide gleichzeitig, dann zählt die
    # langsamere Seite statt der Summe. Jeder Faden schreibt in eigene Ergebnisse, gemischt wird am Ende.
    side = None
    sprach = [k for k in kinds if k.startswith("sprachmodell")]
    if sprach and len(kinds) > len(sprach):
        kinds = [k for k in kinds if k not in sprach]
        side = {"extra": defaultdict(list), "error": None}
        stop = threading.Event()

        def side_check():
            if stop.is_set():
                raise Cancelled()
            check()

        def lane():
            try:
                for kind in sprach:  # nacheinander: jedes Modell gibt den Grafikspeicher frei, bevor das nächste lädt
                    with contextlib.ExitStack() as own:
                        _run_kind(s, kind, analysed, side["extra"], llm_cfg, say, emit, side_check, own)
            except BaseException as e:  # noqa: BLE001 - wird im Hauptfaden erneut geworfen
                side["error"] = e
        worker = threading.Thread(target=lane, daemon=True)
        worker.start()
    try:
        with contextlib.ExitStack() as stack:  # beendet einen gestarteten Sprachmodell-Server sicher
            for kind in kinds:
                if kind.startswith("sprachmodell"):
                    with contextlib.ExitStack() as own:
                        _run_kind(s, kind, analysed, extra, llm_cfg, say, emit, check, own)
                else:
                    _run_kind(s, kind, analysed, extra, llm_cfg, say, emit, check, stack)
        if side is not None:
            while worker.is_alive():  # warten, aber Anhalten weiter beachten
                worker.join(0.2)
                check()
    finally:
        if side is not None:
            stop.set()
            worker.join()
    if side is not None:
        if side["error"] is not None:
            raise side["error"]
        for rel, found in side["extra"].items():
            extra[rel] += found
    return extra


LLM_VORAUS = 3  # so viele Dokumente liegen beim Sprachmodell schon in der Warteschlange


def _run_kind(s, kind, analysed, extra, llm_cfg, say, emit, check, stack, total: int | None = None):
    model = None
    leser = None
    anfragen: dict[int, object] = {}  # Dokument-Nr -> beim Sprachmodell eingereihte Seiten (oder deren Fehler)
    total = len(analysed) if total is None else total
    emit({"event": "phase", "name": kind, "total": total})

    def cache_of(b):
        return _cache_path(s, kind, f"{b['sha']}-{_model_key(s, kind)}")

    def vorlegen(j):
        b = analysed[j]
        if j in anfragen or b.get("skip") or cache_of(b).exists():
            return
        try:
            anfragen[j] = _llm_anfragen(s, leser, b, sehen=kind == "sprachmodell" and sieht(s))
        except Exception as e:  # noqa: BLE001 - zählt erst, wenn das Dokument dran ist
            anfragen[j] = e

    for i, a in enumerate(analysed, 1):
        check()
        if a.get("skip"):  # nicht lesbar, zählt aber für den Fortschritt
            emit({"event": "progress", "phase": kind, "done": i, "total": total, "doc": a["rel"],
                  "seiten": a.get("pages", 0)})
            continue
        cache = cache_of(a)
        cached = read_json(cache)
        if isinstance(cached, list):
            cached = [Finding.from_list(v) for v in cached]
            extra[a["rel"]] += cached
            _emit_focus(s, emit, kind, a, cached)
            emit({"event": "progress", "phase": kind, "done": i, "total": total, "doc": a["rel"],
                  "seiten": a.get("pages", 0)})
            continue
        if model is None:
            emit({"event": "detail", "text": {"ki": "KI-Modell wird geladen", "deid": "Klinik-Sprachmodell wird geladen",
                                              "sprachmodell": "Sprachmodell wird geladen",
                                              "sprachmodell2": "Zweites Sprachmodell wird geladen"}.get(kind, "")})
            vorab = _vorab_nehmen(s, kind)
            model = _interruptible(lambda: vorab.result() if vorab else _load_model(s, kind, stack), check)
            emit({"event": "detail", "text": ""})
        try:
            if kind.startswith("sprachmodell"):
                if leser is None:
                    from .llm import Leser
                    leser = stack.enter_context(Leser(model, llm_cfg.get("modell") or "lokal",
                                                      sicherheit=experiment(s, "unsicherheit")))
                for j in range(i - 1, min(len(analysed), i - 1 + LLM_VORAUS)):
                    vorlegen(j)
                found = _llm_funde(s, a, anfragen.pop(i - 1, None), emit, check)
            else:
                found = _read_with_model(s, kind, model, a, llm_cfg, emit, check)
        except Exception as e:  # noqa: BLE001 - ein Dokument darf den Lauf nicht beenden
            # Ohne Cache: beim nächsten Lauf wird es noch einmal versucht. Bis dahin muss ein Mensch drüberschauen.
            reader = {"ki": "KI", "deid": "Klinik-Sprachmodell", "sprachmodell2": "Zweites Sprachmodell"}.get(
                kind, "Sprachmodell")
            a.setdefault("modell_fehler", []).append(f"{reader} konnte das Dokument nicht lesen ({fehlertext(e)})")
            say(f"[{i}/{total}] {reader} fehlgeschlagen: {a['rel']}: {fehlertext(e)}")
            emit({"event": "progress", "phase": kind, "done": i, "total": total, "doc": a["rel"],
                  "seiten": a.get("pages", 0)})
            continue
        write_json(cache, [f.to_list() for f in found])
        extra[a["rel"]] += found
        _emit_focus(s, emit, kind, a, found)
        say(f"[{i}/{total}] {'KI' if kind == 'ki' else 'Sprachmodell'}: {a['rel']}")
        emit({"event": "progress", "phase": kind, "done": i, "total": total, "doc": a["rel"],
                  "seiten": a.get("pages", 0)})
    if getattr(model, "device", "cpu") != "cpu":
        del model  # Grafikspeicher für das nächste Modell und das Gegenlesen freigeben
        import torch
        torch.cuda.empty_cache()


def _read_with_model(s: Settings, kind: str, model, a: dict, llm_cfg: dict, emit, check) -> list[Finding]:
    found = []
    pages = load_pages(s, a["sha"])
    reader = {"ki": "KI", "deid": "Klinik-Sprachmodell"}.get(kind, "Sprachmodell")
    for p in pages:
        check()
        taetigkeit.melde(f"{reader} liest Seite {p.index + 1} von {len(pages)} · {a['rel']}")
        st = p.text_stream()
        words = p.streams.get(st, [])
        if not words:
            continue
        text, offsets = stream_text(words)
        if kind == "deid":
            from .deid_model import deid_findings
            found += deid_findings(model, p.index, st, text, offsets, s.exceptions,
                                   keep_dates=s.opt("datumsangaben") != "schwaerzen")
        elif kind == "ki":
            from .ner import ner_findings
            found += ner_findings(model, p.index, st, text, offsets, KI_MIN,
                                  s.exceptions)
    return found


def _llm_anfragen(s: Settings, leser, a: dict, sehen: bool = False) -> list:
    """Alle Seiten eines Dokuments beim Sprachmodell einreihen. Es liest jede Seite ganz, lange Seiten in Stücken."""
    from .document import open_document
    from .llm import chunks
    from .llm_runtime import MAX_ZEICHEN
    out = []
    with (open_document(s.eingang / a["rel"]) if sehen else contextlib.nullcontext()) as doc:
        for p in load_pages(s, a["sha"]):
            words = p.streams.get(p.text_stream(), [])
            text = stream_text(words)[0] if words else ""
            bild = None
            if sehen:  # auch Seiten ohne Text: ein Foto oder ein handschriftlicher Zettel
                from .seitenbild import seite_als_bild
                png, w, h, inv = seite_als_bild(doc[p.index], p.ocr_rotation)
                bild = (leser.sehen(text[:MAX_ZEICHEN], png), w, h, inv)
            if text or bild:
                out.append((p, [leser.lesen(part) for part in chunks(text, MAX_ZEICHEN)] if text else [], bild))
    return out


def _llm_funde(s: Settings, a: dict, anfragen, emit, check) -> list[Finding]:
    """Antworten einsammeln und jede genannte Stelle auf ihrer Seite schwärzen, über die unscharfe Begriffssuche
    in allen Textebenen der Seite (OCR und Textschicht)."""
    if isinstance(anfragen, Exception):
        raise anfragen
    found = []
    kaesten: dict[int, list] = {}
    for p, futures, bild in anfragen or []:
        taetigkeit.melde(f"Sprachmodell liest Seite {p.index + 1} von {a.get('pages', 1)} · {a['rel']}")
        emit({"event": "detail", "text": f"Sprachmodell liest {a['rel']}"
              + (f", Seite {p.index + 1}" if a.get("pages", 1) > 1 else "")})
        hits = []
        for fut in futures:
            hits += _interruptible(fut.result, check)
        if bild:
            from .seitenbild import in_seite
            fut, w, h, inv = bild
            for t, c, box in _interruptible(fut.result, check):
                hits.append((t, c))
                if box:
                    kaesten.setdefault(p.index, []).append(in_seite(box, w, h, inv))
        found += _llm_stellen(s, p, hits)
    if any(b for _p, _f, b in anfragen or []):
        write_json(_seitenbild_pfad(s, a["sha"]), kaesten)  # vor dem Cache der Funde: der gilt als »fertig«
    emit({"event": "detail", "text": ""})
    return found


def sieht(s: Settings) -> bool:
    """Seitenbild an und möglich: eigenes Modell mit geladenem Bild-Projektor, oder ein fremder Server (der muss
    Bilder dann selbst können)."""
    if not experiment(s, "seitenbild"):
        return False
    cfg = s.opt("sprachmodell") or {}
    if cfg.get("quelle", "tacita") != "tacita":
        return True
    from . import llm_runtime
    stufe = llm_runtime.nutzbar(llm_runtime.aufgeloest(cfg.get("stufe"), **llm_wahl(s)))
    return bool(stufe and llm_runtime.sehen_pfad(stufe))


def _seitenbild_pfad(s: Settings, sha: str) -> Path:
    return _cache_path(s, "seitenbild", f"{sha}-{_model_key(s, 'sprachmodell')}")


def seitenbild_for(s: Settings, sha: str) -> dict:
    """Kästen, die das Sprachmodell auf dem Seitenbild gemeldet hat (experimentell), sonst leer."""
    if not (sieht(s) and (s.opt("sprachmodell") or {}).get("aktiv")):
        return {}
    got = read_json(_seitenbild_pfad(s, sha))
    return got if isinstance(got, dict) else {}


def _llm_stellen(s: Settings, p: PageData, hits: list[tuple]) -> list[Finding]:
    """Genannte Angaben auf der Seite finden, auch mit Lesefehlern. Mit Sicherheitswert (experimentell) bekommt
    jede Stelle die Sicherheit des Modells: unter 0,75 zeigt der Editor sie gelb."""
    groups: dict[float, list[Term]] = defaultdict(list)
    for hit in hits:
        t, c = trim_entity(hit[0], hit[1]), hit[1]
        conf = 0.8 if len(hit) < 3 or hit[2] >= 0.75 else round(hit[2], 2)
        if len(plain(t)) >= 2 and not is_exception(t, s.exceptions):
            groups[conf].append(Term(t, c, "sprachmodell"))
    found = []
    for conf, terms in groups.items():
        matcher = TermMatcher(terms)
        for stn, ws_ in p.streams.items():
            found += [Finding(f.page, f.stream, f.words, f.category, entity_key(f.category, f.text),
                              "sprachmodell", conf, f.text)
                      for f in term_findings(p.index, stn, ws_, matcher)]
    return found


def _emit_focus(s: Settings, emit, kind: str, a: dict, found: list[Finding]):
    """Live-Ansicht: die Seite des Dokuments mit den Stellen, die dieser Detektor gerade gefunden hat."""
    if not a.get("live"):
        return
    try:
        from .live import finding_boxes, focus_event
        shown = [f for f in found if _keep(s, f)]  # nur zeigen, was am Ende auch geschwärzt wird
        emit(focus_event(kind, a["rel"], a["live"], finding_boxes(load_pages(s, a["sha"]), shown)))
    except Exception:
        pass


def _load_model(s: Settings, kind: str, stack: contextlib.ExitStack | None = None):
    if kind == "ki":
        from .beschleunigung import ki_device
        from .ner import NerModel
        return NerModel(str(s.opt("ki_modell")), ki_device(s))
    if kind == "deid":
        from .deid_model import DeidModel, DeidUnavailable
        from .ner import NerUnavailable
        try:
            from .beschleunigung import ki_device
            return DeidModel(str(s.opt("ki_zweitmodell")), threshold=DEID_MIN, device=ki_device(s))
        except DeidUnavailable as e:
            raise NerUnavailable(str(e)) from e
    if kind == "sprachmodell2":
        from . import llm_runtime
        server = llm_runtime.Server(_zweites(s), **llm_wahl(s))
        stack.callback(server.__exit__, None, None, None)
        return server.__enter__()
    cfg = s.opt("sprachmodell") or {}
    if cfg.get("quelle", "tacita") == "tacita":
        from . import llm_runtime
        from .ner import NerUnavailable
        stufe = llm_runtime.nutzbar(llm_runtime.aufgeloest(cfg.get("stufe"), **llm_wahl(s)))
        if stufe is None:
            raise NerUnavailable("Kein Sprachmodell heruntergeladen (Einstellungen, Sprachmodell)")
        server = llm_runtime.Server(stufe, **llm_wahl(s), sehen=sieht(s), entwurf=experiment(s, "entwurf"))
        if stack is None:
            return server.__enter__()
        stack.callback(server.__exit__, None, None, None)  # schon vor dem Start, damit Anhalten ihn sicher beendet
        return server.__enter__()
    from .llm import check_endpoint
    url = cfg.get("adresse", "http://127.0.0.1:11434")
    check_endpoint(url)
    return url


def _snippet(words, idx) -> str:
    """Ausschnitt um einen Fund, der Fund selbst in »…«."""
    a, b = max(0, idx[0] - 8), min(len(words), idx[-1] + 9)
    parts = [("»" + w.text + "«") if i in idx else w.text for i, w in enumerate(words[a:b], a)]
    return ("… " if a else "") + " ".join(parts) + (" …" if b < len(words) else "")


def llm_problem(s: Settings) -> str | None:
    """Warum das Sprachmodell gerade nicht nutzbar ist, oder None. Ein fehlendes Sprachmodell darf den Lauf nicht
    abbrechen: es ist eine zusätzliche Meinung, und der Editor startet für jedes Speichern einen Lauf."""
    cfg = s.opt("sprachmodell") or {}
    if cfg.get("quelle", "tacita") == "tacita":
        from . import llm_runtime
        stufe = llm_runtime.aufgeloest(cfg.get("stufe"), **llm_wahl(s))
        if llm_runtime.nutzbar(stufe):
            return None
        name = next((m["name"] for m in llm_runtime.MODELLE if m["id"] == stufe), stufe)
        return f"Ohne Sprachmodell geschwärzt: {name} ist nicht heruntergeladen (Einstellungen, Sprachmodell)"
    if not cfg.get("aktiv"):
        return "Sprachmodell ist ausgeschaltet"  # fremder Server: nur, wenn ausdrücklich eingeschaltet
    from .llm import reachable
    url = cfg.get("adresse", "http://127.0.0.1:11434")
    return None if reachable(url) else f"Ohne Sprachmodell geschwärzt: unter {url} antwortet kein Server"


def llm_available(s: Settings) -> bool:
    return llm_problem(s) is None


def _review(s: Settings, by_rel: dict, findings: dict[str, list[list]], suggestions: list[Suggestion], emit,
            check) -> tuple[dict[str, list[list]], dict[str, list]]:
    """Gegenlesen (gegenlesen.py). Ohne installiertes Sprachmodell bleibt alles geschwärzt."""
    from .gegenlesen import candidates, review
    if not s.opt("gegenlesen") or not llm_available(s):
        return findings, {}
    parsed = {rel: [Finding.from_list(v) for v in fl] for rel, fl in findings.items()}
    if not any(candidates(fl) for fl in parsed.values()):
        return findings, {}
    cfg = s.opt("sprachmodell") or {}
    pages_cache: dict[str, list[PageData]] = {}

    def context_for(rel: str, f: Finding) -> str:
        sha = by_rel[rel]["sha"]
        if sha not in pages_cache:
            pages_cache.clear()  # nur ein Dokument im Speicher
            pages_cache[sha] = load_pages(s, sha)
        words = pages_cache[sha][f.page].streams.get(f.stream, [])
        return _snippet(words, list(f.words)) if f.words and f.words[-1] < len(words) else f.text

    todo = sum(1 for fl in parsed.values() if candidates(fl))
    emit({"event": "phase", "name": "gegenlesen", "total": todo})
    with contextlib.ExitStack() as stack:
        server: dict = {}

        def ask(prompt: str) -> str:
            from .llm import answer
            if "fehler" in server:
                raise server["fehler"]
            if "url" not in server:
                emit({"event": "detail", "text": "Sprachmodell wird geladen"})
                try:
                    server["url"] = _interruptible(lambda: _load_model(s, "sprachmodell", stack), check)
                except Exception as e:  # einmal gescheitert: Rest bleibt geschwärzt, kein neuer Startversuch
                    server["fehler"] = e
                    raise
                finally:
                    emit({"event": "detail", "text": ""})
            return _interruptible(lambda: answer(server["url"], cfg.get("modell") or "lokal", prompt), check)

        reviewed, freed = review(
            parsed, context_for, ask, s.intern / "gegenlesen" / _model_key(s, "sprachmodell"), check,
            lambda done, total, rel: emit({"event": "progress", "phase": "gegenlesen", "done": done,
                                           "total": total, "doc": rel}))
    # Jede Freigabe wird Rückfrage: »Schwärzen« macht sie beim nächsten Lauf wieder schwarz
    known = {fold(g.text, False) for g in suggestions}
    nr = max((g.nr for g in suggestions), default=0)
    grouped: dict[str, list] = {}
    for rel, items in freed.items():
        for f, ctx in items:
            grouped.setdefault(fold(f.text, False), []).append((rel, f, ctx))
    for key, items in grouped.items():
        if key in known or is_exception(items[0][1].text, s.exceptions):
            continue
        nr += 1
        rel, f, ctx = items[0]
        suggestions.append(Suggestion(nr, "vorschlag", f.category, f.text, len({r for r, _, _ in items}),
                                      "gegenlesen", round(f.confidence, 2), rel, ctx))
    return {rel: [f.to_list() for f in fl] for rel, fl in reviewed.items()}, freed


def _add_context(s: Settings, suggestions: list[Suggestion], analysed: list[dict]):
    """Textausschnitt für Rückfragen: nur lokal angezeigt, damit man entscheiden kann, was gemeint ist."""
    pages_cache: dict[str, list[PageData]] = {}
    for g in suggestions:
        first = getattr(g, "_first", None)
        if g.status != "vorschlag" or not first:
            continue
        rel, sha, page, stream, idx = first
        if sha not in pages_cache:
            pages_cache = {sha: load_pages(s, sha)}  # nur ein Dokument im Speicher
        words = pages_cache[sha][page].streams.get(stream, [])
        if not idx or idx[-1] >= len(words):
            continue
        g.context = _snippet(words, list(idx))


def _is_word(text: str) -> bool:
    t = text.strip(" ,.").lower()
    return t in common_words(False) or t in _COMMON_EN()


def _COMMON_EN() -> frozenset[str]:
    from wordfreq import top_n_list
    global _EN5000
    if _EN5000 is None:
        _EN5000 = frozenset(top_n_list("en", 5000))
    return _EN5000


_EN5000 = None


def _learn(s: Settings, analysed: list[dict], extra: dict[str, list[Finding]], base_terms: list[Term],
           doctors: set[str] = frozenset()):
    """Sicher erkannte Personen und Organisationen werden zu Begriffen für den ganzen Bestand."""
    known = TermMatcher(base_terms)
    auto_thr, sugg_thr = float(s.opt("ki_schwelle")), float(s.opt("ki_vorschlag_schwelle"))
    groups: dict[tuple[str, str], dict] = {}
    for a in analysed:
        cands = [Finding.from_list(v) for v in a["cues"]] + extra.get(a["rel"], [])
        for f in cands:
            if f.category not in ("PERSON", "ORGANISATION") or f.source not in AUTO_SOURCES or _doctor(f, doctors):
                continue
            text = re.sub(r"\s+", " ", f.text).strip(" ,.;:")
            if len(plain(text)) < 3 or is_numeric(text) or is_exception(text, s.exceptions) \
                    or (f.source in ("ki", "deid", "sprachmodell")
                        and not plausible_model_finding(text, f.category, f.source)) \
                    or (f.source == "hinweiswort" and _fachwort(f)):
                continue
            if known.find(text.split()):
                continue
            # Zögerliche Sprachmodell-Funde (experimentell) bleiben im eigenen Dokument geschwärzt, werden aber
            # nicht ungefragt im ganzen Bestand gelernt: sie kommen als Rückfrage
            auto = (f.source not in ("ki", "deid") or f.confidence >= auto_thr) \
                and not (f.source == "sprachmodell" and f.confidence < 0.75)
            if not auto and f.confidence < sugg_thr:
                continue
            g = groups.setdefault((f.category, fold(text, False)), {"texts": Counter(), "docs": set(),
                                                                     "sources": set(), "conf": 0.0,
                                                                     "auto": False,
                                                                     "first": (a["rel"], a["sha"], f.page,
                                                                               f.stream, f.words)})
            g["texts"][text] += 1
            g["docs"].add(a["rel"])
            g["sources"].add(f.source)
            g["conf"] = max(g["conf"], f.confidence)
            g["auto"] |= auto
    suggestions, learned = [], []
    multi_by_surname: dict[str, list[str]] = defaultdict(list)
    for (cat, key), g in groups.items():
        text = g["texts"].most_common(1)[0][0]
        if cat == "PERSON" and len(text.split()) > 1 and g["auto"]:
            multi_by_surname[fold(text.split()[-1].strip(","), False)].append(key)
    for (cat, key), g in sorted(groups.items(), key=lambda kv: (not kv[1]["auto"], -len(kv[1]["docs"]), kv[0])):
        text = g["texts"].most_common(1)[0][0]
        sug = Suggestion(len(suggestions) + 1, "automatisch" if g["auto"] else "vorschlag", cat, text,
                         len(g["docs"]), ",".join(sorted(g["sources"])), round(g["conf"], 2), g["first"][0])
        sug._first = g["first"]
        suggestions.append(sug)
        if not g["auto"]:
            continue
        entity = f"{cat}:{key}"
        if cat == "PERSON" and len(text.split()) == 1 and len(multi_by_surname.get(key, [])) == 1:
            entity = f"PERSON:{multi_by_surname[key][0]}"
        # Namen, die auch normale Wörter sind ("Leber", "Hoffmann", "Koch"), werden im Bestand nur im
        # Namenskontext gesucht: sonst verschwindet überall das Organ.
        single_word = len(text.split()) == 1 and _is_word(text)
        learned.append(Term(text, cat, "gelernt", entity, capital_only=single_word, word_guard=single_word))
        if cat == "PERSON" and len(text.split()) > 1:
            surname = (text.split(",")[0] if "," in text else text).split()[-1].strip(",")
            if len(fold(surname, False)) >= 4 and not is_exception(surname, s.exceptions) and not known.find([surname]):
                guard = _is_word(surname)
                learned.append(Term(surname, cat, "gelernt", entity, capital_only=guard, word_guard=guard))
    return suggestions, learned

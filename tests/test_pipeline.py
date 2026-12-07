import csv
from pathlib import Path

import pymupdf
import pytest

from conftest import _text_page as conftest_text_page
from conftest import ARZTBRIEF, BLEIBT, GEHEIM, RECHNUNG, make_digital, make_photo, make_scan
from tacita.ocr import ocr_pixmap, render_dpi
from tacita.pipeline import run


def visible_text(pdf: Path) -> str:
    """Was ein Mensch bzw. eine KI im Ausgabe-PDF sehen kann: Textebene plus OCR der Seitenbilder."""
    doc = pymupdf.open(pdf)
    parts = [str(doc.metadata)]
    for page in doc:
        parts.append(page.get_text())
        dpi = render_dpi(page.rect, 300)
        words = ocr_pixmap(page.get_pixmap(dpi=dpi), "deu+eng", dpi)
        parts.append(" ".join(w.text for w in words))
    return "\n".join(parts)


def contains_fuzzy(text: str, word: str) -> bool:
    """OCR darf einzelne Zeichen verfälschen ("Oberéarztin"), der Inhalt muss aber da sein."""
    from rapidfuzz.distance import Levenshtein
    return word in text or any(Levenshtein.distance(word, t.strip(".,:;")) <= 2 for t in text.split())


def assert_clean(text: str, label: str):
    leaks = [g for g in GEHEIM if g.lower() in text.lower()]
    assert not leaks, f"{label}: nicht geschwärzt: {leaks}"


@pytest.fixture
def corpus(workspace: Path) -> Path:
    eingang = workspace / "Eingang"
    make_digital(eingang / "arztbrief_digital.pdf", ARZTBRIEF)
    (eingang / "Rechnungen").mkdir()
    make_digital(eingang / "Rechnungen" / "rechnung.pdf", RECHNUNG)
    make_scan(eingang / "arztbrief_scan.pdf", ARZTBRIEF)
    make_scan(eingang / "arztbrief_halbe_ocr.pdf", ARZTBRIEF, partial_ocr_lines=4)
    make_photo(eingang / "rechnung_foto.jpg", RECHNUNG)
    make_scan(eingang / "arztbrief_quer.pdf", ARZTBRIEF, rotate=90)
    return workspace


def test_whole_corpus_is_redacted_but_medical_content_stays(corpus: Path):
    result = run(corpus)
    out = corpus / "Ausgang"
    expected = {
        "arztbrief_digital", "Rechnungen/rechnung", "arztbrief_scan", "arztbrief_halbe_ocr",
        "rechnung_foto", "arztbrief_quer",
    }
    assert {d.out_relpath for d in result.documents} == expected
    assert all(d.status != "FEHLER" for d in result.documents), [(d.relpath, d.reasons) for d in result.documents]
    for rel in expected:
        pdf, txt = out / f"{rel}.pdf", out / f"{rel}.txt"
        assert pdf.exists() and txt.exists(), rel
        text_out = txt.read_text(encoding="utf-8")
        assert_clean(text_out, f"{rel}.txt")
        assert_clean(visible_text(pdf), f"{rel}.pdf")
        source = RECHNUNG if "rechnung" in rel else ARZTBRIEF
        for word in BLEIBT:
            if word in source:
                assert contains_fuzzy(text_out, word), f"{rel}.txt: medizinischer Inhalt fehlt: {word}"


def test_placeholders_are_consistent_across_documents(corpus: Path):
    run(corpus)
    brief = (corpus / "Ausgang" / "arztbrief_digital.txt").read_text(encoding="utf-8")
    rechnung = (corpus / "Ausgang" / "Rechnungen" / "rechnung.txt").read_text(encoding="utf-8")
    assert "[PATIENT]" in brief and "[PATIENT]" in rechnung
    assert "[EHEFRAU]" in brief
    assert "[PATIENT_GEBURTSDATUM]" in brief
    hoffmann_brief = brief.split("Mit freundlichen Grüßen")[1].split()[2]
    assert hoffmann_brief.startswith("[PERSON_")
    assert hoffmann_brief.rstrip(",") in rechnung, "Dr. Hoffmann muss in beiden Dokumenten denselben Platzhalter haben"


def test_report_and_suggestions_are_written(corpus: Path):
    result = run(corpus)
    rows = list(csv.DictReader((corpus / "bericht.csv").open(encoding="utf-8-sig")))
    assert len(rows) == len(result.documents)
    assert all(r["status"] in {"OK", "PRÜFEN"} for r in rows), rows
    assert (corpus / "bericht.html").exists()
    learned = {s.text for s in result.suggestions if s.status == "automatisch"}
    assert any("Hoffmann" in t for t in learned)
    assert (corpus / "vorschlaege.csv").exists()
    # Im Ausgang liegen nur die Ergebnisse, kein Bericht und keine Zuordnungstabelle
    assert {p.suffix for p in (corpus / "Ausgang").rglob("*") if p.is_file()} == {".pdf", ".txt"}


def test_file_names_with_personal_data_are_renamed(workspace: Path):
    make_digital(workspace / "Eingang" / "Arztbrief_Behrendt_K482910375.pdf", ARZTBRIEF)
    result = run(workspace)
    assert result.documents[0].out_relpath == "Arztbrief_PATIENT_PATIENT_KENNUMMER"
    names = [p.name for p in (workspace / "Ausgang").rglob("*")]
    assert names and not any("Behrendt" in n or "K48" in n for n in names)


def test_rerun_uses_cache_and_picks_up_new_terms(corpus: Path):
    run(corpus)
    txt = corpus / "Ausgang" / "arztbrief_digital.txt"
    assert "Kardiologie" in txt.read_text(encoding="utf-8")
    with (corpus / "begriffe.txt").open("a", encoding="utf-8") as f:
        f.write("Kardiologie\n")
    result = run(corpus)
    assert result.ocr_cache_hits > 0
    assert "Kardiologie" not in txt.read_text(encoding="utf-8")


def test_unreadable_page_is_flagged_for_review(workspace: Path):
    import random
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1200, 1600), False)
    rnd = random.Random(1)
    pix.clear_with(255)
    for _ in range(4000):
        x, y = rnd.randrange(1190), rnd.randrange(1590)
        pix.set_rect(pymupdf.IRect(x, y, x + rnd.randrange(2, 10), y + rnd.randrange(2, 10)), (0, 0, 0))
    pix.save(workspace / "Eingang" / "gekritzel.png")
    result = run(workspace)
    doc = result.documents[0]
    assert doc.status == "PRÜFEN"
    assert doc.reasons


def test_short_names_are_followed_through_the_document(workspace):
    make_digital(workspace / "Eingang" / "kurz.pdf",
                 "Name: Pi Qi\nGeburtsdatum: 17.04.1929\nVerlauf: Qi wurde mobilisiert. Er erholte sich gut.\n")
    run(workspace)
    text = (workspace / "Ausgang" / "kurz.txt").read_text(encoding="utf-8")
    assert "Qi" not in text and "Pi" not in text
    assert "Er erholte" in text, "das Pronomen bleibt"


@pytest.mark.parametrize("text, category, keep", [
    ("pädiatrischen", "ORGANISATION", False),
    ("Pädiatrische", "ORGANISATION", False),
    ("Internistische", "ORGANISATION", False),
    ("Klinik für Infektiologie", "ORGANISATION", False),
    ("Intensivmedizin", "ORGANISATION", False),
    ("Kardiologie", "ORT", False),
    ("Pädiatrie", "ORGANISATION", False),
    ("Leitender Oberarzt", "PERSON", False),
    ("Stationsärztin", "PERSON", False),
    ("Chefarzt der Klinik für Kardiologie", "PERSON", False),
    ("Oberarzt Dr. Wacker", "PERSON", True),
    ("KVNR:", "KENNUMMER", False),
    ("Fall-Nr.:", "KENNUMMER", False),
    ("Pat.-ID:", "KENNUMMER", False),
    ("E-Mail:", "EMAIL", False),
    ("Krankenhaus Stuttgart-Mitte", "ORGANISATION", True),
    ("Fachklinik Essen für Venerologie", "ORGANISATION", True),
    ("Giovanni Neri", "PERSON", True),
    ("Signal Iduna", "ORGANISATION", True),
])
def test_model_findings_spare_medical_terms_and_field_labels(workspace, text, category, keep):
    """Fachrichtungen und Feldnamen verraten niemanden. Die KI hält sie manchmal für Namen."""
    from tacita.config import load_settings
    from tacita.detect import Finding
    from tacita.pipeline import _keep
    s = load_settings(workspace)
    for source in ("ki", "deid", "sprachmodell"):
        assert _keep(s, Finding(0, "ocr", (0,), category, "x", source, 0.95, text)) is keep, (source, text)


def test_rules_and_own_terms_are_never_overruled_by_the_medical_guard(workspace):
    from tacita.config import load_settings
    from tacita.detect import Finding
    from tacita.pipeline import _keep
    s = load_settings(workspace)
    assert _keep(s, Finding(0, "ocr", (0,), "SELTENE_ERKRANKUNG", "x", "selten", 1.0, "Fabry-Krankheit"))
    assert _keep(s, Finding(0, "ocr", (0,), "ORGANISATION", "x", "begriff", 1.0, "Kardiologie"))


@pytest.mark.parametrize("text, category, source, keep", [
    ("Hypertonie.", "PERSON", "sprachmodell", False),
    ("Gastritis", "PERSON", "ki", False),
    ("Herzinsuffizienz", "ORGANISATION", "deid", False),
    ("Koronare Herzkrankheit", "PERSON", "sprachmodell", False),
    ("GOÄ 1 Beratung 10,72 EUR", "PERSON", "sprachmodell", False),
    ("Summe 21,44 EUR", "PERSON", "sprachmodell", False),
    ("12.05.2026", "GEBURTSDATUM", "sprachmodell", False),
    ("10", "KENNUMMER", "deid", False),
    ("72", "KENNUMMER", "deid", False),
    ("DE89 3704 0044", "KENNUMMER", "deid", True),
    ("Hoffmann", "PERSON", "sprachmodell", True),
    ("Stephanie Krüger", "PERSON", "ki", True),
    ("Melanie", "PERSON", "deid", True),
    ("Rose", "PERSON", "ki", True),
    ("Asthma bronchiale", "PERSON", "sprachmodell", False),
    ("Vorhofflimmern", "ORGANISATION", "deid", False),
    ("Krebs", "PERSON", "ki", True),  # Nachname, auch wenn es eine Diagnose ist
    ("Parkinson", "PERSON", "ki", False),  # medizinischer Eigenname (medizin_ausnahmen.txt), Kontextprüfung entscheidet
])
def test_model_findings_must_look_like_what_they_claim(workspace, text, category, source, keep):
    """Kleine Sprachmodelle halluzinieren. Was nicht nach Name oder Nummer aussieht, wird nicht geschwärzt."""
    from tacita.config import load_settings
    from tacita.detect import Finding
    from tacita.pipeline import _keep
    s = load_settings(workspace)
    assert _keep(s, Finding(0, "ocr", (0,), category, "x", source, 0.95, text)) is keep


def test_text_layer_boxes_hug_the_glyphs():
    """Balken sollen nur den Text abdecken, nicht den Zeilenabstand drumherum."""
    from tacita.document import _layer_words
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Behrendt typing", fontsize=11, fontname="helv")
    words = _layer_words(page)
    assert [w.text for w in words] == ["Behrendt", "typing"]
    for w in words:
        assert w.y1 - w.y0 <= 11 * 1.1, f"{w.text}: {w.y1 - w.y0:.1f} pt hoch"
        assert w.y0 < 100 - 11 * 0.6 and w.y1 > 100 + 11 * 0.15, "Ober- und Unterlängen bleiben abgedeckt"
    assert pymupdf.TOOLS.set_small_glyph_heights() is False, "globale Einstellung wird zurückgesetzt"


def test_live_view_only_frames_what_will_really_be_redacted(workspace, monkeypatch):
    from tacita import pipeline
    from tacita.config import load_settings
    from tacita.detect import Finding
    s = load_settings(workspace)
    shown = {}
    monkeypatch.setattr(pipeline, "load_pages", lambda _s, _sha: [])
    import tacita.live as live
    monkeypatch.setattr(live, "finding_boxes", lambda _p, found: {0: [[0, 0, 1, 1, f.text] for f in found]})
    found = [Finding(0, "ocr", (0,), "ORGANISATION", "x", "ki", 0.9, "Pädiatrie"),
             Finding(0, "ocr", (1,), "PERSON", "y", "ki", 0.9, "Wigbert Wacker")]
    pipeline._emit_focus(s, lambda ev: shown.update(ev), "ki", {"rel": "a.pdf", "sha": "x",
                         "live": [{"page": 0, "image": "i.png", "boxes": [], "rules": []}]}, found)
    assert [b[4] for b in shown["pages"][0]["boxes"]] == ["Wigbert Wacker"]


def test_builtin_word_list_is_readable_and_used():
    from tacita.detect import fachwoerter, harmless_model_text
    words = fachwoerter()
    assert "*ologie" in words and "klinik" in words and not any(w.startswith("#") for w in words)
    assert harmless_model_text("Neuroradiologie") and harmless_model_text("Oberärztin")
    assert not harmless_model_text("Wacker")


@pytest.mark.parametrize("text, category, keep", [
    ("Nephrologie", "PERSON", False),     # "Leitender Oberarzt Nephrologie" im Scan
    ("Pädiatrie", "ORGANISATION", False),
    ("Hypertonie", "PERSON", False),
    ("Wacker", "PERSON", True),
    ("Szczepański", "PERSON", True),
    ("12", "KENNUMMER", True),            # "Zimmer 12": Hinweiswort-Nummern bleiben geschwärzt
])
def test_cue_findings_spare_specialties(workspace, text, category, keep):
    from tacita.config import load_settings
    from tacita.detect import Finding
    from tacita.pipeline import _keep
    s = load_settings(workspace)
    assert _keep(s, Finding(0, "ocr", (0,), category, "x", "hinweiswort", 0.8, text)) is keep


@pytest.mark.parametrize("text, category, keep", [
    ("Schulter", "ORT", False),
    ("Axilla", "ORT", False),
    ("rechter Unterbauch", "ORT", False),
    ("Labor", "ORGANISATION", False),
    ("Essen", "ORT", True),          # Stadt, auch wenn »Essen« im Diagnoseverzeichnis steht
    ("Klinikum Essen", "ORGANISATION", True),
    ("Marburg", "ORT", True),
    ("Potsdam", "ORT", True),
    ("Horn", "PERSON", True),        # Nachname, Personen prüft diese Regel nicht
    ("KEINE", "PERSON", False),
])
def test_language_model_places_must_not_be_body_parts(workspace, text, category, keep):
    from tacita.config import load_settings
    from tacita.detect import Finding
    from tacita.pipeline import _keep
    s = load_settings(workspace)
    assert _keep(s, Finding(0, "ocr", (0,), category, "x", "sprachmodell", 0.8, text)) is keep


def test_turbo_overrides_settings_without_changing_them(workspace):
    from tacita.config import load_settings, set_option
    set_option(workspace, "sprachmodell.aktiv", True)
    set_option(workspace, "prozesse", 2)
    s = load_settings(workspace)
    assert s.opt("ki_zweitmodell") and s.opt("sprachmodell")["aktiv"] is True and s.opt("prozesse") == 2
    set_option(workspace, "turbo", True)
    t = load_settings(workspace)
    assert t.opt("ki_zweitmodell") == "" and t.opt("sprachmodell")["aktiv"] is False
    assert t.opt("prozesse") == 0, "alle Kerne"
    assert t.opt("gegenlesen") is True
    assert t.opt("datumsangaben") == s.opt("datumsangaben"), "was Turbo nicht betrifft, bleibt"
    set_option(workspace, "turbo", False)
    back = load_settings(workspace)
    assert back.opt("sprachmodell")["aktiv"] is True and back.opt("prozesse") == 2, "Ausschalten stellt alles wieder her"


def _fake_kinds(monkeypatch, seconds, fail=None):
    import time as _t

    from tacita import pipeline
    log = []

    def fake(s, kind, analysed, extra, llm_cfg, say, emit, check, stack):
        log.append((kind, "start", _t.monotonic()))
        end = _t.monotonic() + seconds
        while _t.monotonic() < end:
            check()
            _t.sleep(0.02)
        if kind == fail:
            raise RuntimeError(f"{kind} kaputt")
        extra["a.pdf"].append(kind)
        log.append((kind, "ende", _t.monotonic()))
    monkeypatch.setattr(pipeline, "_run_kind", fake)
    monkeypatch.setattr(pipeline, "llm_problem", lambda _s: None)  # als wäre das Sprachmodell installiert
    return log


def test_language_model_runs_alongside_the_ki_models(workspace, monkeypatch):
    """Sprachmodell (GPU) und KI-Modelle (CPU) laufen gleichzeitig: es zählt die langsamere Seite, nicht die Summe."""
    import time as _t

    from tacita import pipeline
    from tacita.config import load_settings, set_option
    set_option(workspace, "sprachmodell.aktiv", True)
    set_option(workspace, "ki_erkennung", True)
    log = _fake_kinds(monkeypatch, 0.4)
    t0 = _t.monotonic()
    extra = pipeline._run_models(load_settings(workspace), [{"rel": "a.pdf"}], [], lambda m: None)
    assert _t.monotonic() - t0 < 1.0, "ki 0,4 s + deid 0,4 s parallel zu sprachmodell 0,4 s"
    assert sorted(extra["a.pdf"]) == ["deid", "ki", "sprachmodell"]
    starts = {k: t for k, what, t in log if what == "start"}
    assert starts["sprachmodell"] < starts["deid"], "Sprachmodell wartet nicht auf die KI-Modelle"


def test_errors_and_stop_reach_the_caller_from_both_lanes(workspace, monkeypatch):
    import threading

    from tacita import pipeline
    from tacita.config import load_settings, set_option
    set_option(workspace, "sprachmodell.aktiv", True)
    set_option(workspace, "ki_erkennung", True)
    s = load_settings(workspace)
    _fake_kinds(monkeypatch, 0.2, fail="sprachmodell")
    with pytest.raises(RuntimeError, match="sprachmodell kaputt"):
        pipeline._run_models(s, [{"rel": "a.pdf"}], [], lambda m: None)
    _fake_kinds(monkeypatch, 5)
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()

    def check():
        if cancel.is_set():
            raise pipeline.Cancelled()
    import time as _t
    t0 = _t.monotonic()
    with pytest.raises(pipeline.Cancelled):
        pipeline._run_models(s, [{"rel": "a.pdf"}], [], lambda m: None, check=check)
    assert _t.monotonic() - t0 < 2, "beide Fäden hören auf"


def test_cached_model_results_count_as_progress(workspace):
    """Zweiter Lauf: KI-Ergebnisse aus dem Zwischenspeicher. Der Fortschritt muss trotzdem bis zum Ende laufen,
    sonst steht in der App »0 von 15«, obwohl die KI längst fertig ist."""
    from collections import defaultdict

    from tacita import pipeline
    from tacita.config import load_settings
    s = load_settings(workspace)
    analysed = [{"rel": f"{i}.pdf", "sha": f"{i:064d}"} for i in range(3)]
    for a in analysed:
        cache = pipeline._cache_path(s, "ki", f"{a['sha']}-{pipeline._model_key(s, 'ki')}")
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("[]", encoding="utf-8")
    events = []
    pipeline._run_kind(s, "ki", analysed, defaultdict(list), {}, lambda m: None, events.append, lambda: None, None)
    done = [e["done"] for e in events if e.get("event") == "progress"]
    assert done == [1, 2, 3]


@pytest.mark.parametrize("group, category", [("personen", "PERSON"), ("adressen", "ADRESSE"), ("adressen", "ORT"),
                                             ("kontakt", "TELEFON"), ("kontakt", "EMAIL"), ("nummern", "KENNUMMER"),
                                             ("nummern", "IBAN")])
def test_each_kind_of_data_can_be_switched_off(workspace, group, category):
    """»Ich möchte nur das und das schwärzen«: jede Art lässt sich abschalten, eigene Begriffe gelten trotzdem."""
    from tacita.config import load_settings, set_option
    from tacita.detect import Finding
    from tacita.pipeline import _keep
    f = Finding(0, "ocr", (0,), category, "x", "regel", 1.0, "Hans Behrendt")
    assert _keep(load_settings(workspace), f)
    set_option(workspace, f"schwaerzen.{group}", False)
    s = load_settings(workspace)
    assert not _keep(s, f)
    assert not _keep(s, Finding(0, "ocr", (0,), category, "x", "profil", 1.0, "Hans Behrendt"))
    assert _keep(s, Finding(0, "ocr", (0,), category, "x", "begriff", 1.0, "Hans Behrendt")), "eigene Begriffe"


def test_birthdate_can_be_kept(workspace):
    from tacita.config import load_settings, set_option
    from tacita.detect import Finding
    from tacita.pipeline import _keep, leak_categories
    f = Finding(0, "ocr", (0,), "GEBURTSDATUM", "x", "regel", 1.0, "14.06.1957")
    s = load_settings(workspace)
    assert _keep(s, f) and "GEBURTSDATUM" in leak_categories(s)
    set_option(workspace, "geburtsdatum", "aus")
    s = load_settings(workspace)
    assert not _keep(s, f)
    assert "GEBURTSDATUM" not in leak_categories(s), "die Gegenprüfung schwärzt es dann auch nicht nach"
    set_option(workspace, "schwaerzen.kontakt", False)
    assert "TELEFON" not in leak_categories(load_settings(workspace))


@pytest.mark.parametrize("make", ["digital", "scan"])
def test_partial_birthdate_and_phone_end_to_end(workspace, make):
    """Nur der Tag des Geburtsdatums und die Telefonnummer ohne Vorwahl werden geschwärzt, im Text und im Bild.
    Das Bild wird an den bekannten Wortpositionen geprüft, nicht per Texterkennung (die liest je nach
    Tesseract-Version 0421 als 0427)."""
    import hashlib

    from tacita.config import load_settings, set_option
    from tacita.pipeline import load_pages
    set_option(workspace, "geburtsdatum", "tag")
    set_option(workspace, "telefon", "vorwahl")
    src = (make_digital if make == "digital" else make_scan)(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    text = (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
    assert "TT.06.1957" in text, text
    assert "14.06.1957" not in text and "555 12-34" not in text
    assert "0421" in text, "Vorwahl bleibt"
    s = load_settings(workspace)
    page = load_pages(s, hashlib.sha256(src.read_bytes()).hexdigest())[0]
    words = page.streams[page.text_stream()]
    pix = pymupdf.open(workspace / "Ausgang" / "brief.pdf")[0].get_pixmap(dpi=100, colorspace=pymupdf.csGRAY)
    k = 100 / 72

    def dark(x0, y0, x1, y1):
        """Anteil dunkler Pixel im Rechteck (Seitenpunkte)."""
        xs, ys = range(int(x0 * k) + 1, int(x1 * k) - 1), range(int(y0 * k) + 1, int(y1 * k) - 1)
        vals = [pix.pixel(x, y)[0] for x in xs for y in ys]
        return sum(v < 80 for v in vals) / max(1, len(vals))

    def word(pred):
        return next(w for w in words if pred(w.text))
    birth = word(lambda t: "1957" in t)
    wd = birth.x1 - birth.x0
    assert dark(birth.x0, birth.y0, birth.x0 + wd * 0.2, birth.y1) > 0.9, "Tag schwarz"
    assert dark(birth.x0 + wd * 0.6, birth.y0, birth.x1, birth.y1) < 0.5, "Jahr bleibt lesbar"
    area = word(lambda t: t == "0421")
    assert dark(area.x0, area.y0, area.x1, area.y1) < 0.5, "Vorwahl bleibt lesbar"
    rest = word(lambda t: t == "555")
    assert dark(rest.x0, rest.y0, rest.x1, rest.y1) > 0.9, "Rufnummer schwarz"


def test_mode_from_cautious_to_aggressive(workspace):
    """Zurückhaltend schwärzt nur sichere KI-Funde, aggressiv auch unsichere und gibt nichts per Gegenlesen frei."""
    from tacita.config import load_settings, set_option
    from tacita.detect import Finding
    from tacita.pipeline import _keep
    weak = Finding(0, "ocr", (0,), "PERSON", "x", "ki", 0.2, "Hans Behrendt")
    mid = Finding(0, "ocr", (0,), "PERSON", "x", "ki", 0.4, "Hans Behrendt")
    deid_weak = Finding(0, "ocr", (0,), "PERSON", "x", "deid", 0.005, "Hans Behrendt")
    rule = Finding(0, "ocr", (0,), "TELEFON", "x", "regel", 1.0, "0421 5551234")
    s = load_settings(workspace)
    assert (_keep(s, weak), _keep(s, mid), _keep(s, deid_weak)) == (False, True, False)
    set_option(workspace, "modus", "zurueckhaltend")
    s = load_settings(workspace)
    assert (_keep(s, weak), _keep(s, mid), _keep(s, rule)) == (False, False, True), "Regeln gelten immer"
    set_option(workspace, "modus", "aggressiv")
    s = load_settings(workspace)
    assert (_keep(s, weak), _keep(s, mid), _keep(s, deid_weak)) == (True, True, True)
    assert s.opt("gegenlesen") is False
    set_option(workspace, "turbo", True)
    assert load_settings(workspace).opt("gegenlesen") is False, "aggressiv gewinnt auch im Turbo"


def test_check_misreading_the_kept_year_does_not_black_it_out(workspace, monkeypatch):
    """So scheiterte es in der CI: die Prüf-OCR las »▇06.1957« als »B06.1957« (wie eine Kennnummer) und schwärzte
    das Jahr nach. Was bewusst sichtbar bleibt, ist kein Rest."""
    from tacita import output
    from tacita.config import set_option
    from tacita.ocr import Word
    set_option(workspace, "geburtsdatum", "tag")
    set_option(workspace, "prozesse", 1)  # im selben Prozess, damit die ersetzte Texterkennung greift
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    real = output.ocr_best

    def misread(pix, lang, dpi, binary=None):
        return [Word("B06.1957", w.x0, w.y0, w.x1, w.y1, w.conf, w.line) if "1957" in w.text else w
                for w in real(pix, lang, dpi, binary)]
    monkeypatch.setattr(output, "ocr_best", misread)
    seen = []
    real_check = output.leak_check

    def spy(words, matcher, categories):
        hits = real_check(words, matcher, categories)
        seen.extend((words[i].text, round(words[i].x0), round(words[i].x1)) for i in hits)
        return hits
    monkeypatch.setattr(output, "leak_check", spy)
    result = run(workspace)
    assert result.documents[0].healed == 0, f"nachgeschwärzt wurde: {seen}"


def test_render_dpi_is_capped_for_huge_pages():
    from tacita.ocr import MAX_PIXELS, render_dpi

    a4 = pymupdf.Rect(0, 0, 595, 842)
    assert render_dpi(a4, 300) == 300  # normale Seiten bleiben unverändert
    foto = pymupdf.Rect(0, 0, 6000, 4500)  # 48-MP-Handyfoto ohne dpi-Angabe
    dpi = render_dpi(foto, 300)
    assert dpi < 300
    assert (foto.width * dpi / 72) * (foto.height * dpi / 72) <= MAX_PIXELS


def test_large_phone_photo_is_redacted(workspace: Path):
    """Handyfotos ohne dpi-Angabe wurden als riesige Seite mit 300 dpi gerendert (MuPDF: Overly large image)."""
    eingang = workspace / "Eingang"
    src = pymupdf.open()
    page = conftest_text_page(src, ARZTBRIEF)
    page.get_pixmap(matrix=pymupdf.Matrix(8000 / 595, 8000 / 595), alpha=False).save(
        eingang / "foto_gross.jpg", jpg_quality=80)
    result = run(workspace)
    doc = result.documents[0]
    assert doc.status != "FEHLER", doc.reasons
    out = workspace / "Ausgang" / f"{doc.out_relpath}.pdf"
    assert_clean((workspace / "Ausgang" / f"{doc.out_relpath}.txt").read_text(encoding="utf-8"), "txt")
    assert_clean(visible_text(out), "pdf")


def test_images_mupdf_refuses_are_opened_scaled_down(tmp_path, monkeypatch):
    """Scans mit z. B. 2400 dpi überschreiten MuPDFs Bildgrenze schon beim Öffnen. Dann liest Pillow das Bild,
    verkleinert es und die Seite behält ihre echte Größe."""
    from PIL import Image

    from tacita import document
    from tacita.document import analyse, open_document

    src = make_scan(tmp_path / "x.pdf", ARZTBRIEF)
    pix = pymupdf.open(src)[0].get_pixmap(dpi=200, alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    frames = [img, img.rotate(180)]
    path = tmp_path / "scan.tif"
    frames[0].save(path, dpi=(200, 200), save_all=True, append_images=frames[1:])

    def refuse(*_a, **_k):
        raise pymupdf.mupdf.FzErrorLimit(5, "Overly large image")
    monkeypatch.setattr(pymupdf.Document, "convert_to_pdf", refuse)
    monkeypatch.setattr(document, "MAX_PIXELS", 2_000_000)  # erzwingt das Verkleinern

    document._image_pdf.cache_clear()
    with open_document(path) as doc:
        assert len(doc) == 2
        assert doc[0].rect.width == pytest.approx(595, abs=2) and doc[0].rect.height == pytest.approx(842, abs=2)
    pages = analyse(path, "deu", "auto", 300, None)
    for page in pages:
        assert "Behrendt" in " ".join(w.text for w in page.ocr_words)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("size", [(595, 842), (12000, 9000)])
def test_boxes_are_burned_in_for_every_rotation(tmp_path, rotation, size):
    """Gedrehte Seiten kommen aufrecht heraus. Die Balken müssen dabei genau auf dem Wort landen, auch wenn die
    Seite so groß ist, dass mit weniger dpi gerendert wird."""
    from tacita.output import Box, render_pdf

    w, h = size
    src = pymupdf.open()
    page = src.new_page(width=w, height=h)
    target = pymupdf.Rect(w * 0.1, h * 0.2, w * 0.4, h * 0.3)
    page.draw_rect(target, color=None, fill=(0.2, 0.2, 0.2))  # graue Fläche, der Balken macht sie schwarz
    src.save(tmp_path / "in.pdf")
    result, _ = render_pdf(tmp_path / "in.pdf", tmp_path / "out.pdf", [Box(0, target, "[X]")], 100, False, "deu",
                           None, set(), None, rotations={0: rotation}, preview_dir=tmp_path / "vorschau")
    x0, y0, x1, y1, _label = result.previews[0]["boxes"][0]  # die App zeichnet den Balken relativ zur Seite
    assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1 and (x1 - x0) * (y1 - y0) == pytest.approx(0.03, abs=0.005)
    out = pymupdf.open(tmp_path / "out.pdf")[0]
    pix = out.get_pixmap(dpi=int(min(72, 72 * 800 / max(w, h))), colorspace=pymupdf.csGRAY)
    mat = pymupdf.Matrix(pix.width / out.rect.width, pix.height / out.rect.height)
    # Mitte des Wortes in der aufrecht gedrehten Ausgabe
    rot = pymupdf.Matrix(1, 1).prerotate(rotation)
    shift = (page.rect * rot).tl
    centre = (pymupdf.Point((target.x0 + target.x1) / 2, (target.y0 + target.y1) / 2) * rot - shift) * mat
    assert pix.pixel(int(centre.x), int(centre.y))[0] < 20


@pytest.mark.parametrize("mode", ["I;16", "RGBA", "P", "1", "CMYK"])
def test_large_image_modes_keep_white_paper_and_dark_text(tmp_path, monkeypatch, mode):
    """16-Bit-Scans, Transparenz und Paletten dürfen beim Verkleinern weder weiß absaufen noch schwarz werden."""
    from PIL import Image, ImageDraw

    from tacita import document

    img = Image.new("L", (400, 300), 255)
    ImageDraw.Draw(img).rectangle((100, 100, 300, 200), fill=0)
    if mode == "I;16":
        img = img.convert("I").point(lambda v: 6000 + v * 212).convert("I;16")  # Text 6000, Papier 60000 von 65535
    elif mode == "RGBA":
        rgba = Image.new("RGBA", img.size, (0, 0, 0, 0))  # Papier durchsichtig
        rgba.paste((0, 0, 0, 255), (100, 100, 300, 200))
        img = rgba
    else:
        img = img.convert(mode)
    path = tmp_path / ("scan.tif" if mode in ("I;16", "CMYK", "1") else "scan.png")
    img.save(path)
    monkeypatch.setattr(document, "MAX_PIXELS", 50_000)
    document._image_pdf.cache_clear()
    page = pymupdf.open("pdf", document._image_pdf(*document._stamp(path)))[0]
    pix = page.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY)
    sx, sy = pix.width / 400, pix.height / 300
    assert pix.pixel(int(20 * sx), int(20 * sy))[0] > 200, "Papier muss hell bleiben"
    assert pix.pixel(int(200 * sx), int(150 * sy))[0] < 60, "Text muss dunkel bleiben"


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_rotated_scans_are_turned_upright(tmp_path, rotation):
    """Tesseract liest auch um 90° gedrehte Zeilen gut, die Lesequalität verrät die Lage deshalb nicht. Die
    Ausgabe muss trotzdem aufrecht sein."""
    from tacita.document import analyse

    path = make_scan(tmp_path / "scan.pdf", ARZTBRIEF, rotate=rotation)
    page = analyse(path, "deu+eng", "auto", 300, None)[0]
    assert page.ocr_rotation == (360 - rotation) % 360

    from tacita.ocr import orientation
    from tacita.output import render_pdf
    render_pdf(path, tmp_path / "out.pdf", [], 150, False, "deu", None, set(), None,
               rotations={0: page.ocr_rotation})
    out = pymupdf.open(tmp_path / "out.pdf")[0]
    assert out.rect.width < out.rect.height and orientation(out) == 0


def _jpx_pdf(path: Path, dpi: int = 300) -> Path:
    """A4-Scan als PDF mit JPEG-2000-Bild, wie es viele Scanner für PDF/A schreiben."""
    import io

    from PIL import Image

    src = pymupdf.open(make_scan(path.with_suffix(".src.pdf"), ARZTBRIEF))
    pix = src[0].get_pixmap(dpi=dpi, alpha=False)
    buf = io.BytesIO()
    Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(buf, "JPEG2000", num_resolutions=6)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xref = page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 4, 4), 0),
                             keep_proportion=False)
    doc.update_stream(xref, buf.getvalue(), compress=False)
    for k, v in {"Width": str(pix.width), "Height": str(pix.height), "Filter": "/JPXDecode",
                 "DecodeParms": "null", "SMask": "null", "ColorSpace": "/DeviceRGB", "BitsPerComponent": "8"}.items():
        doc.xref_set_key(xref, k, v)
    doc.save(path)
    return path


def test_huge_jpeg2000_images_in_pdfs_are_decoded_scaled_down(tmp_path, monkeypatch):
    """MuPDF dekodiert JPEG 2000 immer in voller Größe. Ab etwa 2 GB rendert es die Seite dann leer
    ("Overly large image"), deshalb werden große JPX-Bilder vorher verkleinert ersetzt."""
    from tacita import document
    from tacita.document import analyse, open_document

    path = _jpx_pdf(tmp_path / "scan.pdf")  # 2480 x 3508
    monkeypatch.setattr(document, "MAX_PIXELS", 4_000_000)
    with open_document(path) as doc:
        drawn, = doc[0].get_image_info()
        assert drawn["width"] * drawn["height"] <= 4_000_000
        assert pymupdf.Rect(drawn["bbox"]) == doc[0].rect, "Platzierung bleibt"
    page = analyse(path, "deu", "auto", 300, None)[0]
    assert "Behrendt" in " ".join(w.text for w in page.ocr_words)


def test_unreadable_page_images_fail_loudly_instead_of_coming_out_blank(tmp_path, monkeypatch):
    """Meldet MuPDF ein zu großes Bild nur als Warnung, wäre die Seite leer und der Lauf trotzdem OK."""
    from tacita.document import analyse

    path = make_scan(tmp_path / "scan.pdf", ARZTBRIEF)
    monkeypatch.setattr(pymupdf.TOOLS, "mupdf_warnings", lambda *a, **k: "limit error: Overly large image")
    with pytest.raises(ValueError, match="Seite 1"):
        analyse(path, "deu", "auto", 300, None)


def _poor_scan(path: Path, kind: str) -> Path:
    """Arztbrief als schlechter Scan: Schatten wie bei Handyfotos oder starkes Rauschen bei wenig Kontrast."""
    import numpy as np

    from conftest import _scan_pixmap

    base = _scan_pixmap(ARZTBRIEF)
    a = np.frombuffer(base.samples, np.uint8).reshape(base.height, base.width, base.n)[..., :3].mean(2) / 255
    h, w = a.shape
    if kind == "schatten":
        g = (150 + a * 40) * (0.45 + 0.75 * np.mgrid[0:h, 0:w][1] / w)
    else:
        g = 200 + a * 40 + np.random.default_rng(1).normal(0, 14, a.shape)
    g = np.clip(g, 0, 255).astype(np.uint8)
    doc = pymupdf.open()
    page = doc.new_page(width=w * 72 / 200, height=h * 72 / 200)
    page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, w, h, g.tobytes(), 0))
    doc.save(path)
    return path


@pytest.mark.parametrize("kind", ["schatten", "rauschen"])
def test_low_contrast_scans_are_still_read(tmp_path, kind):
    """Schatten und Rauschen bei wenig Kontrast: ohne Aufbereitung las die OCR hier fast nichts, die Namen wären
    ungeschwärzt geblieben."""
    from tacita.document import analyse

    page = analyse(_poor_scan(tmp_path / "scan.pdf", kind), "deu", "auto", 300, None)[0]
    text = " ".join(w.text for w in page.ocr_words)
    found = [x for x in ["Behrendt", "Lindenallee", "26131", "Hoffmann", "Brigitte", "14.06.1957", "K482910375"]
             if x in text]
    assert len(found) >= 6, found


def test_engine_says_what_it_is_working_on(corpus: Path):
    """Die Zeile am Spinner zeigt ehrlich die aktuelle Arbeit, auch aus den Worker-Prozessen (prozesse: 2)."""
    events = []
    run(corpus, on_event=events.append)
    texts = [e["text"] for e in events if e["event"] == "activity"]
    assert any(t.startswith("Texterkennung Seite 1 von 1") for t in texts), texts
    assert any(t.startswith("Schwärzt Seite") for t in texts), texts
    assert any(t.startswith("Prüft die Ausgabe auf Reste") for t in texts), texts
    assert any("arztbrief_scan.pdf" in t for t in texts), "nennt das Dokument"
    assert texts[-1] == "", "nach dem Lauf ist die Zeile leer"


def test_broken_document_reports_a_clean_error_to_the_app(workspace):
    """Ein kaputtes Dokument kommt als doc_done mit Bericht für fraw an, ohne seinen Dateinamen."""
    (workspace / "Eingang" / "Befund_Mueller_Hans.pdf").write_bytes(b"%PDF-1.7 kaputt")
    events = []
    run(workspace, on_event=events.append)
    done = [e for e in events if e["event"] == "doc_done" and e["status"] == "FEHLER"]
    assert len(done) == 1, events
    b = done[0]["bericht"]
    assert b["fingerprint"].startswith("engine.lesen.") and b["component"] == "engine"
    assert "Mueller" not in str(b), b


def test_upright_pages_skip_the_orientation_check(tmp_path, monkeypatch):
    """Die Lageerkennung kostet je Seite einen Tesseract-Lauf. Liest sich die Seite ungedreht gut und liegen die
    Wörter waagerecht, ist sie aufrecht."""
    from tacita import ocr
    from tacita.document import analyse

    calls = []
    real = ocr._osd
    monkeypatch.setattr(ocr, "_osd", lambda *a, **k: calls.append(1) or real(*a, **k))
    page = analyse(make_scan(tmp_path / "scan.pdf", ARZTBRIEF), "deu", "auto", 300, None)[0]
    assert page.ocr_rotation == 0 and "Behrendt" in " ".join(w.text for w in page.ocr_words)
    assert calls == []


def test_tesseract_gets_grayscale_images(workspace, monkeypatch):
    """Tesseract rechnet Farbe ohnehin in Graustufen um. Graue PNGs sind ein Drittel so groß, schneller kodiert und
    gelesen (17 % je Seite), das Ergebnis bleibt Wort für Wort gleich."""
    from tacita import ocr

    seen = []
    real = ocr._run_tesseract
    monkeypatch.setattr(ocr, "_run_tesseract", lambda png, *a, **k: seen.append(png[25]) or real(png, *a, **k))
    from tacita.config import set_option
    set_option(workspace, "prozesse", 1)  # im selben Prozess, damit der Spion greift
    make_scan(workspace / "Eingang" / "scan.pdf", ARZTBRIEF)
    run(workspace)
    assert seen and set(seen) == {0}, f"PNG-Farbtypen: {set(seen)} (0 = grau, 2 = RGB)"


def _lader_leer():
    """Ein früherer Test kann noch ein echtes Modell im Vorlade-Faden laden. Warten, bis er frei ist."""
    from concurrent.futures import Future

    from tacita import pipeline
    pipeline.vergessen()
    if pipeline._LADER is not None:
        f = Future()
        pipeline._LADER.put((f, None, "leer"))
        f.exception(timeout=300)


def test_ki_models_load_while_documents_are_read(workspace, monkeypatch):
    """GLiNER braucht rund 7 s zum Laden. Das passiert parallel zum Lesen statt danach."""
    from tacita import ner, pipeline
    from tacita.config import set_option

    set_option(workspace, "ki_erkennung", True)
    set_option(workspace, "ki_zweitmodell", "")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    _lader_leer()
    order = []
    monkeypatch.setattr(pipeline, "_load_model", lambda s, kind, stack=None: order.append(f"lade {kind}") or object())
    monkeypatch.setattr(ner, "ner_findings", lambda *a, **k: [])
    run(workspace, on_event=lambda e: e["event"] == "phase" and order.append(f"phase {e['name']}"))
    assert order.index("lade ki") < order.index("phase ki"), order
    assert order.count("lade ki") == 1, order


def test_one_process_pool_serves_all_phases(corpus, monkeypatch):
    """Jeder neue Pool startet 15 Prozesse und lädt Orphanet, Diagnosen und Begriffe neu, das kostete je Phase
    mehrere Sekunden. Ein Pool für den ganzen Lauf, gelernte Begriffe kommen trotzdem an."""
    from tacita import pipeline

    starts = []
    real = pipeline.ProcessPoolExecutor
    monkeypatch.setattr(pipeline, "ProcessPoolExecutor", lambda *a, **k: starts.append(1) or real(*a, **k))
    result = run(corpus)
    assert len(starts) == 1, f"{len(starts)} Pools"
    assert all(d.status != "FEHLER" for d in result.documents)
    for d in result.documents:
        assert_clean((corpus / "Ausgang" / f"{d.out_relpath}.txt").read_text(encoding="utf-8"), d.relpath)


def test_ki_runs_while_documents_are_still_read(workspace, monkeypatch):
    """Beim Lesen sind die Worker-Prozesse ausgelastet, ein Kern bleibt frei. Dort rechnet die KI schon an
    gelesenen Dokumenten, statt auf das letzte zu warten."""
    from tacita import ner, pipeline
    from tacita.config import set_option

    set_option(workspace, "ki_erkennung", True)
    set_option(workspace, "ki_zweitmodell", "")
    set_option(workspace, "prozesse", 2)
    for i in range(4):
        make_scan(workspace / "Eingang" / f"scan_{i}.pdf", ARZTBRIEF)
    seen = []
    monkeypatch.setattr(pipeline, "_load_model", lambda s, kind, stack=None: object())
    monkeypatch.setattr(ner, "ner_findings", lambda model, page, *a, **k: seen.append(page) or [])
    events = []
    run(workspace, on_event=events.append)
    order = [(e["event"], e.get("name") or e.get("phase"), e.get("done")) for e in events
             if e["event"] in ("phase", "progress")]
    ki_start = order.index(("phase", "ki", None))
    last_read = max(i for i, o in enumerate(order) if o[:2] == ("progress", "lesen"))
    assert ki_start < last_read, order
    ki_done = [o for o in order if o[:2] == ("progress", "ki")]
    assert ki_done and ki_done[-1][2] == 4, ki_done
    assert len(seen) == 4, "jedes Dokument einmal"


def test_models_are_preloaded_one_after_another(workspace, monkeypatch):
    """Paralleles Laden ließ das Klinik-Sprachmodell zufällig als »nicht installiert« scheitern (Importrennen)."""
    import threading

    from tacita import deid_model, ner, pipeline
    from tacita.config import set_option

    set_option(workspace, "ki_erkennung", True)
    set_option(workspace, "ki_zweitmodell", "LukasKunhardt/german-clinical-deid-base")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    active, overlap = [], []
    lock = threading.Lock()

    def load(s, kind, stack=None):
        with lock:
            active.append(kind)
            overlap.append(len(active))
        import time
        time.sleep(0.2)
        with lock:
            active.remove(kind)
        return object()
    monkeypatch.setattr(pipeline, "_load_model", load)
    monkeypatch.setattr(ner, "ner_findings", lambda *a, **k: [])
    monkeypatch.setattr(deid_model, "deid_findings", lambda *a, **k: [])
    run(workspace)
    assert overlap and max(overlap) == 1, overlap


@pytest.mark.parametrize("quelle", ["tacita", "extern"])
def test_missing_language_model_skips_it_instead_of_failing_the_run(workspace, monkeypatch, quelle):
    """Sprachmodell eingeschaltet, aber nicht heruntergeladen (oder eigener Server aus): der Lauf brach ab, und
    damit auch »Speichern und neu schwärzen« im Editor. Jetzt läuft er ohne Sprachmodell und sagt das."""
    from tacita import llm, llm_runtime
    from tacita.config import set_option

    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    set_option(workspace, "sprachmodell.aktiv", True)
    set_option(workspace, "sprachmodell.quelle", quelle)
    set_option(workspace, "sprachmodell.stufe", "gemma4-e4b")
    set_option(workspace, "sprachmodell.adresse", "http://127.0.0.1:9")
    monkeypatch.setattr(llm_runtime, "installiert", lambda _m: False)
    events = []
    result = run(workspace, on_event=events.append)
    assert [d.status for d in result.documents] == ["OK"]
    done = next(e for e in events if e["event"] == "done")
    assert any("Sprachmodell" in h for h in done["summary"]["hinweise"]), done
    assert_clean((workspace / "Ausgang" / f"{result.documents[0].out_relpath}.txt").read_text(encoding="utf-8"),
                 "txt")


def test_outputs_carry_no_metadata_at_all(workspace: Path):
    """Kein Producer, keine XMP-Daten, keine Dokument-ID, kein Farbprofil, kein Bearbeitungszeitpunkt."""
    import os

    src = make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    doc = pymupdf.open(src)
    doc.set_xml_metadata("<x:xmpmeta><dc:creator>Behrendt</dc:creator></x:xmpmeta>")
    doc.saveIncr()
    result = run(workspace)
    base = workspace / "Ausgang" / result.documents[0].out_relpath
    raw = Path(f"{base}.pdf").read_bytes()
    for marker in (b"Producer", b"MuPDF", b"/Info", b"/Metadata", b"/ID", b"ICCBased", b"Creator", b"Date"):
        assert marker not in raw, marker
    out = pymupdf.open(f"{base}.pdf")
    assert not any(out.metadata[k] for k in ("producer", "creator", "author", "title", "creationDate", "modDate"))
    for ext in (".pdf", ".txt"):
        assert os.stat(f"{base}{ext}").st_mtime == 946684800, "fester Zeitstempel 01.01.2000 statt Bearbeitungszeit"


def test_downloaded_model_is_used_even_if_another_one_is_chosen(workspace, monkeypatch):
    from tacita import llm_runtime, pipeline
    from tacita.config import load_settings, set_option
    set_option(workspace, "sprachmodell.aktiv", True)
    set_option(workspace, "sprachmodell.stufe", "gemma4-e4b")
    monkeypatch.setattr(llm_runtime, "installiert", lambda m: m == "qwen3-4b")
    started = []
    monkeypatch.setattr(llm_runtime, "Server", lambda stufe, **kw: started.append(stufe) or (_ for _ in ()).throw(
        RuntimeError("nur Auswahl prüfen")))
    s = load_settings(workspace)
    assert pipeline.llm_problem(s) is None
    with pytest.raises(RuntimeError):
        pipeline._load_model(s, "sprachmodell")
    assert started == ["qwen3-4b"]


def test_results_stay_when_the_original_leaves_the_inbox(workspace: Path):
    """Wer erledigte Originale wegräumt, behält die geschwärzten Ergebnisse."""
    a = make_digital(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    make_digital(workspace / "Eingang" / "b.pdf", RECHNUNG)
    run(workspace)
    a.unlink()
    run(workspace)
    assert (workspace / "Ausgang" / "a.pdf").exists() and (workspace / "Ausgang" / "a.txt").exists()


def test_a_renamed_result_replaces_the_old_one(workspace: Path):
    """Neuer Begriff im Dateinamen: das alte Ergebnis mit dem Namen darin verschwindet."""
    make_digital(workspace / "Eingang" / "Befund_Zebrastreifen.pdf", ARZTBRIEF)
    run(workspace)
    assert (workspace / "Ausgang" / "Befund_Zebrastreifen.pdf").exists()
    with (workspace / "begriffe.txt").open("a", encoding="utf-8") as f:
        f.write("\nZebrastreifen\n")
    run(workspace)
    assert not any("Zebrastreifen" in p.name for p in (workspace / "Ausgang").rglob("*"))


def test_a_file_changed_during_the_run_is_not_redacted_with_old_boxes(workspace: Path):
    """Balken stammen aus der Analyse. Wurde die Datei danach überschrieben, passen sie nicht mehr."""
    import hashlib

    from tacita.config import load_settings
    from tacita.pipeline import _init_worker, _render_doc
    doc = make_digital(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    run(workspace)
    sha = hashlib.sha256(doc.read_bytes()).hexdigest()
    make_digital(doc, RECHNUNG)
    (workspace / "Ausgang" / "a.pdf").unlink()
    _init_worker(load_settings(workspace), [])
    r = _render_doc({"rel": "a.pdf", "out_rel": "a", "sha": sha, "findings": [], "labels": []})
    assert r["status"] == "FEHLER" and "geändert" in r["reasons"][0]
    assert not (workspace / "Ausgang" / "a.pdf").exists()


def test_a_better_redaction_logic_redoes_old_results(workspace: Path, monkeypatch):
    """Ändert ein Update das Schwärzen, dürfen alte Ergebnisse nicht unverändert liegen bleiben."""
    from tacita import pipeline
    make_digital(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    run(workspace)
    assert run(workspace).rendered == 0
    monkeypatch.setattr(pipeline, "RENDER_VERSION", pipeline.RENDER_VERSION + 1)
    assert run(workspace).rendered == 1


def test_a_model_error_on_one_document_does_not_stop_the_run(workspace, monkeypatch):
    """Ein Dokument bringt die KI zum Absturz: die anderen werden trotzdem fertig, das eine landet in der Prüfliste."""
    from tacita import ner, pipeline
    from tacita.config import set_option

    set_option(workspace, "ki_erkennung", True)
    set_option(workspace, "ki_zweitmodell", "")
    make_digital(workspace / "Eingang" / "gut.pdf", ARZTBRIEF)
    make_digital(workspace / "Eingang" / "schlecht.pdf", RECHNUNG)
    monkeypatch.setattr(pipeline, "_load_model", lambda s, kind, stack=None: object())

    def ner_findings(model, page, stream, text, *a, **k):
        if "Rechnung" in text or "RECHNUNG" in text:
            raise RuntimeError("CUDA out of memory")
        return []
    monkeypatch.setattr(ner, "ner_findings", ner_findings)
    docs = {d.relpath: d for d in run(workspace).documents}
    assert docs["gut.pdf"].status == "OK"
    assert docs["schlecht.pdf"].status == "PRÜFEN"
    assert any("KI" in r for r in docs["schlecht.pdf"].reasons), docs["schlecht.pdf"].reasons
    monkeypatch.setattr(ner, "ner_findings", lambda *a, **k: [])
    docs = {d.relpath: d for d in run(workspace).documents}
    assert docs["schlecht.pdf"].status == "OK", "beim nächsten Lauf wird es noch einmal versucht"


def test_files_tacita_cannot_read_are_named_in_the_summary(workspace: Path):
    """Bisher standen sie nur im Bericht. Wer nur die App ansieht, hält sie sonst für erledigt."""
    make_digital(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    (workspace / "Eingang" / "Brief.pages").write_bytes(b"PK")
    (workspace / "Eingang" / "Notiz.xyz").write_bytes(b"x")
    events = []
    run(workspace, on_event=events.append)
    hints = [e for e in events if e["event"] == "done"][0]["summary"]["hinweise"]
    assert any("2 Dateien" in h and ".xyz" in h for h in hints), hints


def _llm_on(workspace, monkeypatch, answers):
    """Sprachmodell eingeschaltet, Server und Antworten gefälscht: answers(seitentext, versuch) -> Rohtext."""
    from tacita import llm, pipeline
    from tacita.config import set_option
    set_option(workspace, "sprachmodell.aktiv", True)
    set_option(workspace, "sprachmodell.quelle", "extern")
    set_option(workspace, "sprachmodell.adresse", "http://127.0.0.1:9")
    set_option(workspace, "ki_erkennung", False)
    monkeypatch.setattr(pipeline, "llm_problem", lambda _s: None)
    monkeypatch.setattr(pipeline, "_load_model", lambda s, kind, stack=None: "http://127.0.0.1:9")
    calls = []

    def frage(_url, _model, messages, timeout=300, wahrscheinlich=False, schema=None):
        calls.append(messages)
        raw = answers(messages[0]["content"], len(messages) // 2 + 1)
        if not wahrscheinlich:
            return raw
        import math
        i = raw.find("Zwackelmann")  # das Modell zögert bei diesem Namen
        return raw, ([(raw, 0.0)] if i < 0 else [(raw[:i], 0.0), ("Zwackelmann", math.log(0.35)), (raw[i + 11:], 0.0)])
    monkeypatch.setattr(llm, "frage", frage)
    return calls


def test_the_language_model_reads_every_page_and_redacts_what_it_names(workspace, monkeypatch):
    """Ein Name, den keine Regel und keine KI kennt, wird geschwärzt, weil das Sprachmodell ihn nennt. Die erste
    Antwort ist kaputt: sie geht mit dem Fehler zurück, die zweite gilt."""
    import json
    text = ARZTBRIEF.replace("Die Ehefrau Ilse Behrendt war", "Nachbar Quirinus Zwackelmann war")

    def answers(page, versuch):
        if versuch == 1:
            return '{"schwaerzen": [{"text": "Quirinus'
        return json.dumps({"schwaerzen": [{"text": "Quirinus Zwackelmann", "kategorie": "PERSON"}]})
    calls = _llm_on(workspace, monkeypatch, answers)
    make_digital(workspace / "Eingang" / "brief.pdf", text)
    result = run(workspace)
    out = (workspace / "Ausgang" / f"{result.documents[0].out_relpath}.txt").read_text(encoding="utf-8")
    assert "Zwackelmann" not in out and "Quirinus" not in out
    assert any(len(m) == 3 and "ungültig" in m[2]["content"] for m in calls), "Korrektur wurde angefragt"
    assert "Seite:" in calls[0][0]["content"] and "Lindenallee" in calls[0][0]["content"], "ganze Seite gelesen"


def test_a_page_the_language_model_cannot_answer_goes_to_review(workspace, monkeypatch):
    """Bleibt die Antwort ungültig, darf das Dokument nicht als sicher gelten."""
    _llm_on(workspace, monkeypatch, lambda page, versuch: "Ich kann das nicht.")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    result = run(workspace)
    doc = result.documents[0]
    assert doc.status != "OK" and any("Sprachmodell" in r for r in doc.reasons), (doc.status, doc.reasons)


def test_progress_tells_how_many_pages_each_document_had(workspace):
    """Die App rechnet daraus »Sekunden je Seite«."""
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    events = []
    run(workspace, on_event=events.append)
    progress = [e for e in events if e["event"] == "progress"]
    assert progress and all(e.get("seiten") == 1 for e in progress if e["phase"] in ("lesen", "schwaerzen", "ki")), \
        progress


def test_experimental_unsure_findings_of_the_language_model_show_up_yellow(workspace, monkeypatch):
    import json

    from tacita.bearbeiten import detail
    from tacita.config import load_settings, set_option
    text = ARZTBRIEF.replace("Die Ehefrau Ilse Behrendt war", "Nachbar Quirinus Zwackelmann war")
    _llm_on(workspace, monkeypatch, lambda page, versuch: json.dumps({"schwaerzen": [
        {"text": "Quirinus Zwackelmann", "kategorie": "PERSON"}]}))
    set_option(workspace, "experimentell.aktiv", True)
    set_option(workspace, "experimentell.unsicherheit", True)
    make_digital(workspace / "Eingang" / "brief.pdf", text)
    run(workspace)
    boxes = [b for pg in detail(load_settings(workspace), "brief.pdf")["pages"] for b in pg["boxes"]]
    hit = [b for b in boxes if "Zwackelmann" in b["text"]]
    assert hit and all(b["unsicher"] for b in hit), hit

"""Fehlerberichte für fraw: was die Engine der App mitgibt, darf nichts über Patienten verraten."""
from pathlib import Path

from tacita.fehlerbericht import bericht


def _raise(e: BaseException):
    try:
        raise e
    except BaseException as caught:  # noqa: BLE001
        return caught


def test_report_has_stable_fingerprint_and_no_personal_data():
    e = _raise(FileNotFoundError(2, "No such file", r"C:\Users\Arzt\Eingang\Befund_Mueller_Hans.pdf"))
    b = bericht(e, "lesen")
    assert b["component"] == "engine" and b["stage"] == "lesen" and b["kind"] == "FileNotFoundError"
    assert b["fingerprint"] == "engine.lesen.FileNotFoundError"
    assert "Mueller" not in b["message"] and "Users" not in b["message"], b["message"]


def test_quoted_values_paths_and_mail_are_removed_from_messages():
    e = _raise(ValueError("Begriff »Hans Müller« in '/home/tom/Eingang/a.pdf' bei h.mueller@praxis.de"))
    msg = bericht(e, "funde")["message"]
    for leak in ("Hans", "Müller", "home", "a.pdf", "mueller", "praxis.de"):
        assert leak not in msg, msg


def test_trace_names_only_files_lines_and_functions():
    def innen():
        raise RuntimeError("kaputt")
    e = _raise_from(innen)
    trace = bericht(e, "schwaerzen")["trace"]
    assert trace and all(":" in t and " " in t for t in trace)
    assert any(t.startswith("test_fehlerbericht.py:") and t.endswith(" innen") for t in trace), trace
    assert not any(str(Path.home()) in t for t in trace)


def test_limits_of_the_fraw_contract_are_kept():
    e = _raise(RuntimeError("x" * 5000))
    b = bericht(e, "lauf")
    assert len(b["message"]) <= 2000 and len(b["trace"]) <= 64 and all(len(t) <= 300 for t in b["trace"])


def _raise_from(fn):
    try:
        fn()
    except BaseException as caught:  # noqa: BLE001
        return caught


def test_unreadable_pages_are_warnings_everything_else_a_defect():
    from tacita.document import UnreadablePage
    assert bericht(_raise(UnreadablePage("Seite 1: zu groß")), "lesen")["severity"] == "WARNUNG"
    assert bericht(_raise(KeyError("x")), "funde")["severity"] == "SCHWER"


def test_paths_with_spaces_do_not_leak_the_rest():
    """Windows-Benutzerordner heißen oft wie der Mensch: »C:\\Users\\Hans Müller\\…«."""
    from tacita.fehlerbericht import sauber
    for text in (r"Kann C:\Users\Hans Müller\Befunde Mai\x.pdf nicht öffnen",
                 r"[WinError 32] Datei belegt: C:\Users\Hans Müller\Tacita\Ausgang\Brief von Hans.pdf",
                 "Fehlt: /home/hans müller/Eingang/Brief von Hans",
                 r"\\praxis-server\Patienten\Hans Müller\Akte"):
        msg = sauber(text)
        assert "Müller" not in msg and "Hans" not in msg, msg


def test_fractions_and_page_counts_survive():
    from tacita.fehlerbericht import sauber
    assert sauber("Seite 1/2 hat 3/4 Tinte") == "Seite 1/2 hat 3/4 Tinte"

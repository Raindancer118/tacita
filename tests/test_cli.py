import csv
import socket
import subprocess
import sys

import pytest

from conftest import ARZTBRIEF, make_digital
from tacita.cli import main
from tacita.config import load_settings


def test_startup_smoke(tmp_path):
    """Startet das installierte Programm wie ein Nutzer: Hilfe, Einrichten, Lauf auf leerem Eingang."""
    exe = [sys.executable, "-m", "tacita.cli"]
    assert subprocess.run(exe + ["--help"], capture_output=True).returncode == 0
    ws = tmp_path / "ws"
    assert subprocess.run(exe + ["einrichten", str(ws)], capture_output=True).returncode == 0
    for name in ("einstellungen.yaml", "begriffe.txt", "ausnahmen.txt", "Eingang", "Ausgang"):
        assert (ws / name).exists()
    (ws / "einstellungen.yaml").write_text("optionen:\n  ki_erkennung: false\n", encoding="utf-8")
    r = subprocess.run(exe + ["start", str(ws)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "Fertig" in r.stdout


def test_terms_and_exceptions_via_cli(workspace):
    assert main(["begriff", "Dr. Kurt Wenzel", "--kategorie", "person", "--ordner", str(workspace)]) == 0
    assert main(["begriff", "Dr. Kurt Wenzel", "--kategorie", "person", "--ordner", str(workspace)]) == 0
    assert main(["ausnahme", "Kardiologie", "--ordner", str(workspace)]) == 0
    s = load_settings(workspace)
    assert [t.text for t in s.user_terms].count("Dr. Kurt Wenzel") == 1
    assert next(t for t in s.user_terms if t.text == "Dr. Kurt Wenzel").category == "PERSON"
    assert "kardiologie" in s.exceptions


def test_accepting_and_rejecting_suggestions(workspace):
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    assert main(["start", str(workspace)]) == 0
    rows = list(csv.DictReader((workspace / "vorschlaege.csv").open(encoding="utf-8-sig")))
    hoffmann = next(r for r in rows if "Hoffmann" in r["text"])
    weserland = next(r for r in rows if "Weserland" in r["text"])
    main(["vorschlaege", str(workspace), "--schwaerzen", hoffmann["nr"], "--nie", weserland["nr"]])
    s = load_settings(workspace)
    assert any("Hoffmann" in t.text and t.category == "PERSON" for t in s.user_terms)
    assert "weserland" in s.exceptions
    main(["start", str(workspace)])
    text = (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
    assert "Weserland" in text and "Hoffmann" not in text


def test_network_guard_blocks_internet_but_allows_localhost():
    from tacita import netguard
    netguard.install()
    with pytest.raises(ConnectionRefusedError, match="Netzsperre"):
        socket.create_connection(("1.1.1.1", 443), timeout=2)
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    with socket.create_connection(srv.getsockname(), timeout=2):
        pass
    srv.close()


def test_windows_starters_are_created(tmp_path):
    from tacita.config import init_workspace
    ws = init_workspace(tmp_path / "w", windows=True)
    bat = (ws / "1 Schwaerzen starten.bat").read_bytes()
    assert b'tacita start "%~dp0."\r\n' in bat and bat.startswith(b"@echo off\r\n")
    assert not list((init_workspace(tmp_path / "l", windows=False)).glob("*.bat"))


def test_options_are_written_without_losing_comments(workspace):
    from tacita.config import OPTIONEN, set_option
    set_option(workspace, "datumsangaben", "schwaerzen")
    set_option(workspace, "seltene_erkrankungen", "selten")
    set_option(workspace, "prozesse", 3)
    set_option(workspace, "sprachmodell.aktiv", True)
    set_option(workspace, "sprachmodell.modell", "qwen3:14b")
    s = load_settings(workspace)
    assert s.opt("datumsangaben") == "schwaerzen" and s.opt("seltene_erkrankungen") == "selten"
    assert s.opt("prozesse") == 3 and s.opt("sprachmodell")["aktiv"] is True
    assert s.opt("sprachmodell")["modell"] == "qwen3:14b"
    assert s.persons and s.persons[0].rolle == "PATIENT", "Personen bleiben erhalten"
    with pytest.raises(ValueError):
        set_option(workspace, "datumsangaben", "vielleicht")
    with pytest.raises(ValueError):
        set_option(workspace, "unbekannt", 1)
    assert "datumsangaben" in OPTIONEN


def test_options_in_fresh_template_keep_comments(tmp_path):
    from tacita.config import init_workspace, set_option
    ws = init_workspace(tmp_path / "w", windows=False)
    set_option(ws, "organisationen", "behalten")
    text = (ws / "einstellungen.yaml").read_text(encoding="utf-8")
    assert "organisationen: behalten" in text and "# Kliniken, Praxen" in text

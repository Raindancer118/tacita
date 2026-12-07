import hashlib
import os
from pathlib import Path

from conftest import ARZTBRIEF, make_digital
from tacita.pipeline import run


def test_write_atomic_retries_when_windows_holds_the_file(tmp_path, monkeypatch):
    """Virenscanner und Indexdienst halten frische Dateien unter Windows kurz fest."""
    from tacita import dateien
    real, calls = os.replace, []

    def busy(src, dst):
        calls.append(dst)
        if len(calls) < 3:
            raise PermissionError(13, "Zugriff verweigert")
        real(src, dst)
    monkeypatch.setattr(dateien.os, "replace", busy)
    monkeypatch.setattr(dateien.time, "sleep", lambda _s: None)
    dateien.write_atomic(tmp_path / "a.json", "{}")
    assert (tmp_path / "a.json").read_text() == "{}" and len(calls) == 3
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"], "keine Reste"


def test_read_json_treats_a_broken_file_as_missing(tmp_path):
    from tacita.dateien import read_json
    (tmp_path / "kaputt.json").write_bytes(b'{"halb": [1, 2')
    (tmp_path / "leer.json").write_bytes(b"")
    (tmp_path / "binaer.json").write_bytes(b"\xff\xfe\x00")
    for name in ("kaputt.json", "leer.json", "binaer.json", "fehlt.json"):
        assert read_json(tmp_path / name) is None


def test_a_half_written_cache_from_a_crash_does_not_break_every_run(workspace: Path):
    """Rechner aus mitten im Schreiben: die nächsten Läufe müssen trotzdem gehen."""
    doc = make_digital(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    run(workspace)
    intern = workspace / ".tacita"
    sha = hashlib.sha256(doc.read_bytes()).hexdigest()
    for p in [intern / "status.json", *intern.rglob(f"{sha}*.json")]:
        p.write_bytes(p.read_bytes()[: len(p.read_bytes()) // 2])
    result = run(workspace)
    assert result.documents[0].status != "FEHLER"
    assert "Behrendt" not in (workspace / "Ausgang" / "a.txt").read_text(encoding="utf-8")

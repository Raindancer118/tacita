"""Orphanet- und Diagnosetabellen werden einmal berechnet und als Datei abgelegt. Vorher baute jeder
Worker-Prozess sie bei jedem Start neu, etwa 3 s Rechenzeit je Prozess."""
import pickle
import subprocess
import sys
import time

import pytest

from tacita import tabellen


@pytest.fixture
def ordner(tmp_path, monkeypatch):
    monkeypatch.setenv("TACITA_TABELLEN", str(tmp_path / "tabellen"))
    return tmp_path / "tabellen"


def test_a_table_is_built_once_and_then_read_from_disk(ordner):
    calls = []
    assert tabellen.laden("probe", lambda: calls.append(1) or {"a": 1}) == {"a": 1}
    assert tabellen.laden("probe", lambda: calls.append(1) or {"a": 2}) == {"a": 1}
    assert calls == [1]
    assert len(list(ordner.glob("probe-*.pickle"))) == 1


def test_a_damaged_file_is_rebuilt(ordner):
    tabellen.laden("probe", lambda: [1, 2, 3])
    (f,) = ordner.glob("probe-*.pickle")
    f.write_bytes(b"kaputt")
    assert tabellen.laden("probe", lambda: [4]) == [4]
    assert pickle.loads(f.read_bytes()) == [4]


def test_a_new_version_replaces_the_old_file(ordner, monkeypatch):
    tabellen.laden("probe", lambda: "alt")
    monkeypatch.setattr(tabellen, "schluessel", lambda: "neu123")
    assert tabellen.laden("probe", lambda: "neu") == "neu"
    assert [f.name for f in ordner.glob("probe-*.pickle")] == ["probe-neu123.pickle"]


def test_without_a_writable_folder_tables_are_still_built(tmp_path, monkeypatch):
    blocker = tmp_path / "datei"
    blocker.write_text("x")
    monkeypatch.setenv("TACITA_TABELLEN", str(blocker / "unter"))
    assert tabellen.laden("probe", lambda: 42) == 42


def test_the_key_changes_with_the_code_building_the_tables():
    """Ändert sich rare.py oder diagnoses.py, darf keine alte Tabelle mehr passen."""
    from pathlib import Path

    import tacita
    names = {Path(p).name for p in tabellen.quellen()}
    assert {"rare.py", "diagnoses.py", "textnorm.py", "seltene_erkrankungen.tsv", "alphaidse2027.zip",
            "medizin_ausnahmen.txt"} <= names
    assert all(Path(p).is_relative_to(Path(tacita.__file__).parent) for p in tabellen.quellen())


def test_rare_diseases_and_diagnoses_come_from_the_file_in_a_new_process(ordner):
    """Der erste Prozess baut, jeder weitere liest nur noch: so schnell starten Worker."""
    code = ("import time; t=time.perf_counter(); from tacita import rare, diagnoses; "
            "m=rare.matcher('selten'); c=diagnoses._common(); v=diagnoses.vocabulary(); "
            "print(time.perf_counter()-t, len(m.exact), len(c), len(v))")
    env = {**__import__("os").environ, "TACITA_TABELLEN": str(ordner)}
    first = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
    second = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
    t1, *sizes1 = first.stdout.split()
    t2, *sizes2 = second.stdout.split()
    assert sizes1 == sizes2 and int(sizes1[0]) > 1000
    assert float(t2) < float(t1) / 3, (t1, t2)

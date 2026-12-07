"""Wer die App öffnet, will schwärzen: die KI-Modelle laden schon beim Start und nach jedem Lauf im Hintergrund,
damit »Schwärzen starten« nicht erst auf sie wartet."""
import io
import threading
import time

import pytest

from conftest import ARZTBRIEF, RECHNUNG, make_digital
from tacita import deid_model, ner, pipeline
from tacita.config import load_settings, set_option
from tacita.engine import Engine
from tacita.pipeline import run


@pytest.fixture
def loads(workspace, monkeypatch):
    set_option(workspace, "ki_erkennung", True)
    set_option(workspace, "ki_zweitmodell", "LukasKunhardt/german-clinical-deid-base")
    calls = []
    monkeypatch.setattr(pipeline, "_load_model", lambda s, kind, stack=None: calls.append(kind) or object())
    monkeypatch.setattr(ner, "ner_findings", lambda *a, **k: [])
    monkeypatch.setattr(deid_model, "deid_findings", lambda *a, **k: [])
    pipeline.vergessen()
    yield calls
    # Vorlade-Fäden der Engine laufen sonst nach dem Test weiter und laden das echte Modell
    _until(lambda: not any(t.name == "vorwaermen" for t in threading.enumerate()))
    pipeline.vergessen()


def _until(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "Zeitüberschreitung"
        time.sleep(0.02)


def test_a_run_uses_the_models_loaded_in_advance(workspace, loads):
    pipeline.vorladen(load_settings(workspace))
    _until(lambda: sorted(loads) == ["deid", "ki"])
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    assert sorted(loads) == ["deid", "ki"], "der Lauf lud die Modelle noch einmal"


def test_loading_twice_does_not_load_twice(workspace, loads):
    s = load_settings(workspace)
    pipeline.vorladen(s)
    pipeline.vorladen(s)
    _until(lambda: len(loads) >= 2)
    time.sleep(0.2)
    assert sorted(loads) == ["deid", "ki"]


def test_another_model_in_the_settings_is_loaded_fresh(workspace, loads):
    pipeline.vorladen(load_settings(workspace))
    _until(lambda: len(loads) == 2)
    set_option(workspace, "ki_zweitmodell", "")
    set_option(workspace, "ki_modell", "urchade/gliner_multi-v2.1")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    assert loads == ["ki", "deid", "ki"] or loads == ["deid", "ki", "ki"], loads


def test_a_failed_preload_is_retried_by_the_run(workspace, monkeypatch, loads):
    """Beim App-Start fehlte das Modell noch (etwa vor dem Herunterladen): der Lauf darf nicht am alten Fehler
    scheitern, sondern lädt neu."""
    attempts = []

    def flaky(s, kind, stack=None):
        attempts.append(kind)
        if attempts.count(kind) == 1:
            raise RuntimeError("noch nicht heruntergeladen")
        return object()
    monkeypatch.setattr(pipeline, "_load_model", flaky)
    pipeline.vorladen(load_settings(workspace))
    _until(lambda: len(attempts) == 2)
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    result = run(workspace)
    assert result.documents[0].status != "FEHLER"
    assert sorted(attempts) == ["deid", "deid", "ki", "ki"]


def test_nothing_is_loaded_without_ki(workspace, loads):
    set_option(workspace, "ki_erkennung", False)
    pipeline.vorladen(load_settings(workspace))
    time.sleep(0.3)
    assert loads == []


def test_the_engine_loads_at_start_and_again_after_each_run(workspace, loads):
    e = Engine(workspace, io.StringIO())
    e.vorwaermen()
    _until(lambda: sorted(loads) == ["deid", "ki"])
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    e.handle({"cmd": "start"})
    e.worker.join(60)
    # der Lauf hat die Modelle verbraucht (Speicher frei fürs Sprachmodell), danach liegen sie wieder bereit
    _until(lambda: sorted(loads) == ["deid", "deid", "ki", "ki"])


def test_switching_the_model_in_the_settings_preloads_it(workspace, loads):
    e = Engine(workspace, io.StringIO())
    e.vorwaermen()
    _until(lambda: len(loads) == 2)
    e.handle({"cmd": "set_option", "key": "ki_zweitmodell", "value": ""})
    e.handle({"cmd": "set_option", "key": "ki_modell", "value": "urchade/gliner_multi-v2.1"})
    _until(lambda: len(loads) == 3)
    assert loads[-1] == "ki"


@pytest.fixture
def warm_pool(monkeypatch):
    """Wie in der App: die Worker-Prozesse bleiben über Läufe hinweg bestehen."""
    monkeypatch.setattr(pipeline, "WARM_HALTEN", True)
    starts = []
    real = pipeline.ProcessPoolExecutor
    monkeypatch.setattr(pipeline, "ProcessPoolExecutor", lambda *a, **k: starts.append(1) or real(*a, **k))
    yield starts
    pipeline.pool_schliessen()


def test_worker_processes_are_started_once_for_all_runs(workspace, warm_pool):
    make_digital(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    pipeline.pool_vorwaermen(load_settings(workspace))
    run(workspace)
    make_digital(workspace / "Eingang" / "b.pdf", RECHNUNG)
    result = run(workspace)
    assert len(warm_pool) == 1
    assert [d.status for d in result.documents] == ["OK", "OK"]


def test_warm_workers_follow_changed_settings(workspace, warm_pool):
    """Die Worker leben länger als ein Lauf: geänderte Einstellungen müssen trotzdem bei ihnen ankommen."""
    make_digital(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    make_digital(workspace / "Eingang" / "b.pdf", RECHNUNG)
    set_option(workspace, "datumsangaben", "schwaerzen")
    run(workspace)
    assert "03.04.2026" not in (workspace / "Ausgang" / "a.txt").read_text(encoding="utf-8")
    set_option(workspace, "datumsangaben", "behalten")
    run(workspace)
    assert len(warm_pool) == 1
    assert "03.04.2026" in (workspace / "Ausgang" / "a.txt").read_text(encoding="utf-8")


def test_a_dead_worker_does_not_break_the_next_run(workspace, warm_pool):
    make_digital(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    make_digital(workspace / "Eingang" / "b.pdf", RECHNUNG)
    run(workspace)
    procs = list(pipeline._POOL.ex._processes.values())
    for proc in procs:
        proc.kill()
    for proc in procs:
        proc.join(10)  # tot, aber der Pool hat es womöglich noch nicht bemerkt: so eilig wie ein Klick danach
    make_digital(workspace / "Eingang" / "c.pdf", ARZTBRIEF.replace("Behrendt", "Albers"))
    result = run(workspace)
    assert all(d.status != "FEHLER" for d in result.documents), [(d.relpath, d.reasons) for d in result.documents]
    assert len(result.documents) == 3


def test_a_replaced_model_still_waiting_is_not_loaded(workspace, monkeypatch, loads):
    """Schnell zweimal umgeschaltet: das erste Modell lädt nicht mehr umsonst."""
    gate = threading.Event()
    seen = []

    def slow(s, kind, stack=None):
        seen.append((kind, s.opt("ki_modell")))
        gate.wait(5)
        return object()
    monkeypatch.setattr(pipeline, "_load_model", slow)
    set_option(workspace, "ki_zweitmodell", "")
    pipeline.vorladen(load_settings(workspace))  # lädt (wartet am Tor)
    _until(lambda: len(seen) == 1)
    set_option(workspace, "ki_modell", "a/eins")
    pipeline.vorladen(load_settings(workspace))  # wartet in der Schlange
    set_option(workspace, "ki_modell", "b/zwei")
    pipeline.vorladen(load_settings(workspace))
    gate.set()
    _until(lambda: len(seen) >= 2)
    time.sleep(0.3)
    assert [m for _k, m in seen[1:]] == ["b/zwei"], seen

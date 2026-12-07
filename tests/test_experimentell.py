"""Experimentelle Funktionen: alle aus, solange der Hauptschalter aus ist, danach einzeln schaltbar."""
import pytest

from tacita.config import EXPERIMENTE, experiment, load_settings, options_flat, set_option


def test_nothing_runs_while_the_main_switch_is_off(workspace):
    for name in EXPERIMENTE:
        set_option(workspace, f"experimentell.{name}", True)
    s = load_settings(workspace)
    assert not any(experiment(s, n) for n in EXPERIMENTE)
    set_option(workspace, "experimentell.aktiv", True)
    s = load_settings(workspace)
    assert all(experiment(s, n) for n in EXPERIMENTE)


def test_each_feature_switches_on_its_own(workspace):
    set_option(workspace, "experimentell.aktiv", True)
    set_option(workspace, "experimentell.unsicherheit", True)
    s = load_settings(workspace)
    assert [n for n in EXPERIMENTE if experiment(s, n)] == ["unsicherheit"]
    flat = options_flat(s)
    assert flat["experimentell.aktiv"] is True and flat["experimentell.angriff"] is False


def test_the_six_features_exist():
    assert set(EXPERIMENTE) == {"angriff", "seitenbild", "konsens", "entwurf", "unsicherheit", "fein_auslagern"}


def test_unknown_values_are_refused(workspace):
    with pytest.raises(ValueError):
        set_option(workspace, "experimentell.angriff", "vielleicht")


# --- Zusatzdateien und zweites Modell ---

from tests.test_grafikkarten import hw  # noqa: E402


@pytest.mark.parametrize("name, vram, erstes, zweites", [
    ("NVIDIA GeForce RTX 5090", 32, "qwen3.8-27b-q8", "gemma4-31b"),
    ("NVIDIA GeForce RTX 3080", 10, "gemma4-12b", "qwen3.5-9b"),
    ("NVIDIA GeForce RTX 5060", 8, "qwen3.5-9b", "gemma4-e4b"),
])
def test_the_second_model_comes_from_another_family(name, vram, erstes, zweites):
    from tacita import llm_runtime as rt
    assert rt.empfehlung(hw(name, vram)) == erstes
    assert rt.zweites_modell(hw(name, vram), erstes) == zweites


def test_without_a_card_there_is_no_second_model():
    from tacita import llm_runtime as rt
    assert rt.zweites_modell(hw(), "qwen3-4b") is None


def test_the_hardware_event_says_which_extras_the_chosen_model_has(workspace, monkeypatch):
    from tacita import engine as eng
    from tacita import llm_runtime as rt
    set_option(workspace, "sprachmodell.stufe", "qwen3.5-9b")
    monkeypatch.setattr(eng, "detect", lambda url: hw("NVIDIA GeForce RTX 5060", 8))
    out = []
    e = eng.Engine.__new__(eng.Engine)
    e.ws, e.emit = workspace, out.append
    e._hardware()
    z = out[-1]["zusatz"]
    assert z["modell"] == "qwen3.5-9b"
    assert z["sehen"] == {"key": "sehen:qwen3.5-9b", "gb": 0.9, "da": False}
    assert z["entwurf"] == {"key": "entwurf:qwen3.5", "gb": 0.8, "da": False}
    assert z["zweites"]["id"] == "gemma4-e4b" and z["zweites"]["installiert"] is False
    set_option(workspace, "sprachmodell.stufe", "mistral-small-3.2")
    e._hardware()
    assert out[-1]["zusatz"]["entwurf"] is None and rt.SEHEN_FUER["mistral-small-3.2"]


def test_extras_are_installed_without_changing_the_choice(workspace, monkeypatch):
    from tacita import engine as eng
    started = []
    monkeypatch.setattr(eng.Engine, "_install_llm", lambda self, m, waehlen=True: started.append((m, waehlen)))
    monkeypatch.setattr(eng.threading, "Thread", lambda target, args, kwargs=None, daemon=None: type(
        "T", (), {"start": lambda self: target(*args, **(kwargs or {}))})())
    out = []
    e = eng.Engine.__new__(eng.Engine)
    e.ws, e.emit = workspace, out.append
    e.handle({"cmd": "install_llm", "model": "sehen:qwen3.8"})
    e.handle({"cmd": "install_llm", "model": "sehen:gibt-es-nicht"})
    assert started == [("sehen:qwen3.8", False)]
    assert out[-1]["event"] == "error"


def test_the_server_gets_eyes_and_a_draft_only_when_switched_on_and_present(workspace, monkeypatch):
    from tacita import llm_runtime as rt
    from tacita import pipeline
    set_option(workspace, "sprachmodell.aktiv", True)
    set_option(workspace, "sprachmodell.stufe", "qwen3.5-9b")
    monkeypatch.setattr(rt, "nutzbar", lambda m: m)
    seen = []

    class FakeServer:
        def __init__(self, stufe, **kw):
            seen.append(kw)

        def __enter__(self):
            return "http://127.0.0.1:9"
    monkeypatch.setattr(rt, "Server", FakeServer)
    pipeline._load_model(load_settings(workspace), "sprachmodell")
    assert seen[-1]["sehen"] is False and seen[-1]["entwurf"] is False
    set_option(workspace, "experimentell.aktiv", True)
    set_option(workspace, "experimentell.seitenbild", True)
    set_option(workspace, "experimentell.entwurf", True)
    pipeline._load_model(load_settings(workspace), "sprachmodell")
    assert seen[-1]["entwurf"] is True
    assert seen[-1]["sehen"] is False, "ohne Bild-Projektor sieht das Modell nichts"
    assert not pipeline.sieht(load_settings(workspace))
    monkeypatch.setattr(rt, "sehen_pfad", lambda m: "/x/mmproj.gguf")
    pipeline._load_model(load_settings(workspace), "sprachmodell")
    assert seen[-1]["sehen"] is True and pipeline.sieht(load_settings(workspace))

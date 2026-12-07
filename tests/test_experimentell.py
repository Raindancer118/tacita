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

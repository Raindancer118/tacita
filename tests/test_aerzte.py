"""Auf Wunsch bleiben Namen von Ärztinnen und Ärzten stehen. Patienten bleiben immer geschwärzt, auch mit Doktortitel."""
from pathlib import Path

from conftest import ARZTBRIEF, RECHNUNG, make_digital
from tacita.config import set_option
from tacita.pipeline import run


def _texts(workspace: Path, result) -> dict[str, str]:
    return {d.relpath: (workspace / "Ausgang" / f"{d.out_relpath}.txt").read_text(encoding="utf-8")
            for d in result.documents}


def test_doctors_are_redacted_by_default(workspace: Path):
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    text = _texts(workspace, run(workspace))["brief.pdf"]
    assert "Hoffmann" not in text and "Behrendt" not in text


def test_doctors_can_be_kept(workspace: Path):
    set_option(workspace, "aerzte", "behalten")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    make_digital(workspace / "Eingang" / "rechnung.pdf", RECHNUNG)
    texts = _texts(workspace, run(workspace))
    assert "Brigitte Hoffmann, Oberärztin" in texts["brief.pdf"], texts["brief.pdf"]
    assert "Sven Albrecht" in texts["rechnung.pdf"], texts["rechnung.pdf"]
    for t in texts.values():
        assert "Behrendt" not in t and "Behrent" not in t and "Ilse" not in t
        assert "K482910375" not in t


def test_a_doctor_is_kept_in_documents_without_title_too(workspace: Path):
    """Ein Name, der sonst gelernt und im ganzen Bestand geschwärzt würde, bleibt auch dort stehen."""
    set_option(workspace, "aerzte", "behalten")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    make_digital(workspace / "Eingang" / "notiz.pdf",
                 "Rückruf von Brigitte Hoffmann wegen der Laborwerte.\nPatient: Behrendt, Hans-Jürgen")
    text = _texts(workspace, run(workspace))["notiz.pdf"]
    assert "Brigitte Hoffmann" in text, text
    assert "Behrendt" not in text


def test_a_patient_with_a_doctor_title_stays_redacted(workspace: Path):
    set_option(workspace, "aerzte", "behalten")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF.replace(
        "Patient: Behrendt, Hans-Jürgen", "Patient: Dr. Behrendt, Hans-Jürgen").replace(
        "Herr Behrendt wurde", "Herr Dr. Behrendt wurde"))
    text = _texts(workspace, run(workspace))["brief.pdf"]
    assert "Behrendt" not in text, text
    assert "Hoffmann" in text


def test_kept_doctors_survive_the_check_of_the_result(workspace: Path):
    """Die Gegenprüfung darf stehen gelassene Ärzte nicht nachträglich schwärzen."""
    import pymupdf

    set_option(workspace, "aerzte", "behalten")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    result = run(workspace)
    pdf = workspace / "Ausgang" / f"{result.documents[0].out_relpath}.pdf"
    words = [w[4] for w in pymupdf.open(pdf)[0].get_text("words")]
    if words:  # Ausgabe mit Textebene
        assert "Hoffmann," in words or "Hoffmann" in words
    assert result.documents[0].status == "OK", result.documents[0].reasons

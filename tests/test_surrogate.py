import re

from tacita.surrogate import Surrogates


def test_same_entity_same_surrogate_and_shape(tmp_path):
    s = Surrogates(tmp_path / "geheim.key")
    a = s.value("PERSON", "PERSON:hansjuergenbehrendt", "Hans-Jürgen Behrendt")
    assert len(a.split()) == 2 and a != "Hans-Jürgen Behrendt"
    assert a == s.value("PERSON", "PERSON:hansjuergenbehrendt", "Hans-Jürgen Behrendt"), "stabil"
    surname = s.value("PERSON", "PERSON:hansjuergenbehrendt", "Behrendt")
    assert len(surname.split()) == 1 and surname == a.split()[-1], "Nachname allein passt zum vollen Ersatznamen"
    assert s.value("PERSON", "PERSON:x", "Dr. Pi Qi") != a
    # andere Arbeitsordner, andere Ersatzwerte (geheimer Schlüssel)
    assert Surrogates(tmp_path / "anderer.key").value("PERSON", "PERSON:hansjuergenbehrendt", "Hans Behrendt") != a


def test_formats_are_kept(tmp_path):
    s = Surrogates(tmp_path / "k")
    tel = s.value("TELEFON", "TELEFON:0441123456", "0441 / 123 45-67")
    assert re.fullmatch(r"\d{4} / \d{3} \d{2}-\d{2}", tel) and tel != "0441 / 123 45-67"
    kv = s.value("KENNUMMER", "KENNUMMER:k482910375", "K482910375")
    assert re.fullmatch(r"[A-Z]\d{9}", kv)
    iban = s.value("IBAN", "IBAN:x", "DE89 3704 0044 0532 0130 00")
    assert iban.startswith("DE") and len(iban) == len("DE89 3704 0044 0532 0130 00")
    assert "@" in s.value("EMAIL", "EMAIL:x", "b.hoffmann@klinikum-weserland.de")
    adr = s.value("ADRESSE", "ADRESSE:x", "Lindenallee 7")
    assert re.fullmatch(r"\D+ \d+[a-z]?", adr)
    plz = s.value("ADRESSE", "ADRESSE:y", "26131 Oldenburg")
    assert re.fullmatch(r"\d{5} \S.*", plz)
    assert s.value("ORGANISATION", "ORGANISATION:x", "Weserland")
    assert s.value("GEBURTSDATUM", "x", "14.06.1957") == "[GEBURTSDATUM]", "Geburtsdaten nie erfinden"


def test_pipeline_with_surrogates(workspace):
    from conftest import ARZTBRIEF, make_digital
    from tacita.config import set_option
    from tacita.pipeline import run
    set_option(workspace, "ersetzen", "ersatznamen")
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    run(workspace)
    text = (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
    assert "Behrendt" not in text and "Hoffmann" not in text
    assert "[PERSON" not in text and "[PATIENT]" not in text, "statt Platzhaltern stehen Namen"
    assert "Diabetes mellitus" in text and "Morbus Parkinson" in text

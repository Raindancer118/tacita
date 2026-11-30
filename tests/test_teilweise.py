"""Nur einen Teil schwärzen: Tag des Geburtsdatums, Telefonnummer ohne Vorwahl."""
import pytest

from tacita.teilweise import cuts_for, text_after


@pytest.mark.parametrize("words, mode, expected", [
    (["14.06.1957"], "tag", {0: (0, 3)}),                 # "14." schwarz, ".06.1957" bleibt (Punkt mit abgedeckt)
    (["14.06.1957"], "tag_monat", {0: (0, 6)}),           # "14.06." schwarz, "1957" bleibt
    (["14.", "Juni", "1957"], "tag", {0: None}),          # ganzes Wort »14.« schwarz, Monat und Jahr bleiben
    (["14.", "Juni", "1957"], "tag_monat", {0: None, 1: None}),
    (["4.6.1957"], "tag", {0: (0, 2)}),
    (["14/06/1957"], "tag_monat", {0: (0, 6)}),
])
def test_birthdate_cuts(words, mode, expected):
    assert cuts_for("GEBURTSDATUM", words, {"geburtsdatum": mode}) == expected


@pytest.mark.parametrize("words, expected", [
    (["0421", "/", "555", "12-34"], {1: None, 2: None, 3: None}),   # Vorwahl bleibt
    (["0421/5551234"], {0: (4, 12)}),                               # ab dem Schrägstrich schwarz
    (["0421-5551234"], {0: (4, 12)}),
    (["+49", "421", "5551234"], {2: None}),                         # Länderkennung und Vorwahl bleiben
    (["04215551234"], {0: None}),                                   # nicht erkennbar, wo die Vorwahl endet: alles
    (["555", "12", "34"], {0: None, 1: None, 2: None}),             # ohne Vorwahl: alles
    (["Tel.:", "0421", "/", "555", "12-34"], {2: None, 3: None, 4: None}),  # Beschriftung bleibt sichtbar
    (["Fax", "0421/5551234"], {1: (4, 12)}),
])
def test_phone_keeps_only_the_area_code(words, expected):
    assert cuts_for("TELEFON", words, {"telefon": "vorwahl"}) == expected


def test_whole_finding_when_not_partial():
    assert cuts_for("TELEFON", ["0421", "555"], {"telefon": "ganz"}) == {0: None, 1: None}
    assert cuts_for("PERSON", ["Hans"], {}) == {0: None}


def test_text_after_partial_cut():
    assert text_after("14.06.1957", (0, 3), "TT") == "TT.06.1957"
    assert text_after("0421/5551234", (4, 12), "[TELEFON]") == "0421/[TELEFON]"
    assert text_after("14.06.1957", (0, 6), "TT.MM") == "TT.MM.1957"

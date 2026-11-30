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


def test_visible_parts_are_handed_to_the_check():
    """Was bewusst sichtbar bleibt (Monat und Jahr, Vorwahl), darf die Gegenprüfung nicht nachschwärzen, egal wie
    die Texterkennung es liest (»B06.1957« sah wie eine Kennnummer aus)."""
    from tacita.detect import Finding
    from tacita.ocr import Word
    from tacita.pipeline import kept_areas
    words = [Word("geb.", 200, 100, 225, 110, 95, "1"), Word("14.06.1957", 230, 100, 290, 110, 95, "1"),
             Word("Tel.:", 50, 200, 70, 210, 95, "2"), Word("0421", 75, 200, 100, 210, 95, "2"),
             Word("555", 105, 200, 125, 210, 95, "2")]
    birth = Finding(0, "ocr", (1,), "GEBURTSDATUM", "x", "regel", 1.0, "14.06.1957")
    phone = Finding(0, "ocr", (2, 3, 4), "TELEFON", "y", "regel", 1.0, "Tel.: 0421 555")
    cuts = {0: {0: (0, 3)}, 1: {2: None}}
    from types import SimpleNamespace
    pages = [SimpleNamespace(streams={"ocr": words})]
    areas = kept_areas(pages, [birth, phone], cuts)
    year = next(a for a in areas if a.rect.y0 < 150)
    assert year.rect.x0 > 240 and year.rect.x1 >= 290, "Monat und Jahr, ohne den geschwärzten Tag"
    assert sum(1 for a in areas if a.rect.y0 > 150) == 2, "Tel.: und 0421 bleiben sichtbar, 555 nicht"


def test_check_ignores_misreadings_that_lack_the_hidden_digits():
    import pymupdf

    from tacita.output import Box, _allowed
    kept = Box(0, pymupdf.Rect(250, 179, 290, 190), "14")
    # wie in der CI: Wort ragt in den schwarzen Tag hinein, enthält die 14 aber nicht
    assert _allowed(pymupdf.Rect(243, 176, 289, 192), "B06.1957", kept)
    assert _allowed(pymupdf.Rect(200, 176, 289, 192), "geb.B06.1957", kept), "auch stark verschoben"
    assert not _allowed(pymupdf.Rect(236, 176, 289, 192), "14.06.1957", kept), "zeigt es den Tag, ist es ein Rest"
    assert not _allowed(pymupdf.Rect(10, 10, 50, 20), "B06.1957", kept), "woanders auf der Seite: normaler Rest"

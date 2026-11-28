import pytest

from tarnkappe.patterns import find_patterns


def found(text):
    return {(text[s.start:s.end], s.category) for s in find_patterns(text)}


@pytest.mark.parametrize("text,value,category", [
    ("IBAN: DE89 3704 0044 0532 0130 00 bitte", "DE89 3704 0044 0532 0130 00", "IBAN"),
    ("IBAN DE89370400440532013000", "DE89370400440532013000", "IBAN"),
    ("IBAN: DE89 37O4 OO44 O532 O13O OO", "DE89 37O4 OO44 O532 O13O OO", "IBAN"),
    ("Mail: hans.mueller@example.de.", "hans.mueller@example.de", "EMAIL"),
    ("Tel.: 0441 / 123 45-67", "0441 / 123 45-67", "TELEFON"),
    ("Tel +49 (0)441 1234567", "+49 (0)441 1234567", "TELEFON"),
    ("Fax: 04402-98765", "04402-98765", "TELEFON"),
    ("Musterweg 12a, 26122 Oldenburg", "Musterweg 12a", "ADRESSE"),
    ("Am Alten Hafen 3", "Am Alten Hafen 3", "ADRESSE"),
    ("Hauptstr. 7", "Hauptstr. 7", "ADRESSE"),
    ("Musterweg 12a, 26122 Oldenburg", "26122 Oldenburg", "ADRESSE"),
    ("geb. 12.03.1958 in", "12.03.1958", "GEBURTSDATUM"),
    ("Geburtsdatum: 12. März 1958", "12. März 1958", "GEBURTSDATUM"),
    ("* 12.3.58", "12.3.58", "GEBURTSDATUM"),
    ("Versichertennummer: A123456789", "A123456789", "KENNUMMER"),
    ("Patienten-Nr.: 4711-0815", "4711-0815", "KENNUMMER"),
    ("Rechnungsnummer 2026/12345", "2026/12345", "KENNUMMER"),
    ("Rechnung Nr. 2026/4711", "2026/4711", "KENNUMMER"),
    ("Fall-Nr. 98765432", "98765432", "KENNUMMER"),
    ("Steuer-ID: 12 345 678 901", "12 345 678 901", "KENNUMMER"),
    ("www.praxis-beispiel.de", "www.praxis-beispiel.de", "URL"),
])
def test_patterns(text, value, category):
    assert (value, category) in found(text)


def test_plain_dates_and_amounts_are_kept_by_default():
    text = "Behandlung am 03.04.2026, Betrag 123,45 EUR, GOÄ-Ziffer 1, Hb 13,2 g/dl"
    cats = {c for _, c in found(text)}
    assert "GEBURTSDATUM" not in cats
    assert all(c == "DATUM" for c in cats)


def test_lab_values_and_icd_codes_are_not_phone_numbers():
    text = "Diagnose E11.9, LDL 145 mg/dl, Kreatinin 1,1 mg/dl, Leukozyten 7.200/µl"
    assert found(text) == set()

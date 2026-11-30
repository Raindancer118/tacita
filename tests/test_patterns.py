import pytest

from tacita.patterns import find_patterns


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


@pytest.mark.parametrize("text,value,category", [
    ("Patienten Euripedes Erler (FN:445544767), geb.", "445544767", "KENNUMMER"),
    ("PIZ: 1933309807", "1933309807", "KENNUMMER"),
    ("Fallzahl: \t103354008", "103354008", "KENNUMMER"),
    ("SV Nr.: \t4445311299", "4445311299", "KENNUMMER"),
    ("E-Nr.: 17217277: NE Oberbauch", "17217277", "KENNUMMER"),
    ("Histologie (H25440/51): Kein Nachweis", "H25440/51", "KENNUMMER"),
    ("Befund vom Labor 37848/2019 liegt vor", "37848/2019", "KENNUMMER"),
    ("Fallzahl: A-2029461541  SV: 6444030763", "A-2029461541", "KENNUMMER"),
    ("Medical Record Number: 12235904", "12235904", "KENNUMMER"),
    ("Patient ID 4711-0815", "4711-0815", "KENNUMMER"),
    ("Case Number 01776324221", "01776324221", "KENNUMMER"),
    ("A-9011 Neustadt, Erich-Kästner-Platz 5", "A-9011 Neustadt", "ADRESSE"),
    ("CH-8001 Zürich", "CH-8001 Zürich", "ADRESSE"),
    ("A-9011 Neustadt, Erich-Kästner-Platz 5", "Erich-Kästner-Platz 5", "ADRESSE"),
    ("Iris-Leber-Straße 42", "Iris-Leber-Straße 42", "ADRESSE"),
    ("Kaiserstrße 33", "Kaiserstrße 33", "ADRESSE"),
    ("lives at 22 Maple Grove Road, Lincoln", "22 Maple Grove Road", "ADRESSE"),
    ("Liberty Avenue 55", "Liberty Avenue 55", "ADRESSE"),
    ("Boston, MA 02115", "MA 02115", "ADRESSE"),
    ("Doctor of Medicine Emily Watkins *12/24/1999", "12/24/1999", "GEBURTSDATUM"),
    ("geb.am: 21/06/1967", "21/06/1967", "GEBURTSDATUM"),
    ("date of birth: March 3, 1951", "March 3, 1951", "GEBURTSDATUM"),
    ("DOB 03/04/1951", "03/04/1951", "GEBURTSDATUM"),
    ("Phone: 617 555-2612", "617 555-2612", "TELEFON"),
    ("call (617) 555-2612 or", "(617) 555-2612", "TELEFON"),
])
def test_patterns_extended(text, value, category):
    assert (value, category) in found(text)


@pytest.mark.parametrize("text", [
    "TNM: T3aN0M1c, ICD C43.5, GOÄ 1234",
    "Leukozyten 12.300/µl, Thrombozyten 245.000/µl",
    "Summe 1.234,56 EUR",
    "Dosis 2 x 500 mg, 3-0-1",
])
def test_medical_numbers_are_no_ids(text):
    assert not {c for _, c in found(text)} & {"KENNUMMER", "TELEFON"}


def test_several_dates_stay_dates_next_to_long_numbers():
    text = "Fall 12345678, Aufnahme 03.04.2026, Entlassung 09.04.2026, Kontrolle 10.05.2026"
    cats = {text[s.start:s.end]: s.category for s in find_patterns(text)}
    assert cats["12345678"] == "KENNUMMER"
    assert cats["09.04.2026"] == "DATUM" and cats["10.05.2026"] == "DATUM"


@pytest.mark.parametrize("text,value,category", [
    ("Albert S., * 3.2.1959, wohnhaft in 9020 Klagenfurt, Alois-Alzheimer-Gasse 21", "9020 Klagenfurt", "ADRESSE"),
    ("Hauptstraße 3a\nA-3337 St. Anna im Tale\n", "A-3337 St. Anna im Tale", "ADRESSE"),
    ("60311 Frankfurt am Main", "60311 Frankfurt am Main", "ADRESSE"),
    ("26122 Oldenburg (Oldb)", "26122 Oldenburg (Oldb)", "ADRESSE"),
    ("Claudia Dupuytren\nAm Hasenstall\n20223 Klein Haasbeck\n", "Am Hasenstall", "ADRESSE"),
    ("Station: A31. OG. Viszeralchirurgie", "A31", "KENNUMMER"),
    ("Zi: 119 ", "119", "KENNUMMER"),
    ("lives in Lincoln, Nebraska", "Lincoln", "ORT"),
    ("wohnhaft in Bad Arolsen, verheiratet", "Bad Arolsen", "ORT"),
])
def test_patterns_address_blocks(text, value, category):
    assert (value, category) in found(text)


def test_line_before_plz_is_only_taken_when_short():
    text = "Wir bitten um Rückmeldung zum weiteren Vorgehen und danken für die Überweisung.\n26122 Oldenburg\n"
    assert not any(c == "ADRESSE" and "Rückmeldung" in v for v, c in found(text))


@pytest.mark.parametrize("text,value,category", [
    ("Klinik - Station PS3 erfolgt", "PS3", "KENNUMMER"),
    ("scheduled on Ward 1502 at the", "1502", "KENNUMMER"),
    ("your patient Mr. Adam Carter, from Weston (Boston, MA), who", "Weston (Boston, MA)", "ORT"),
])
def test_wards_and_origin(text, value, category):
    assert (value, category) in found(text)


def test_from_weekday_is_no_place():
    assert not any(c == "ORT" for _, c in found("from Monday to Friday, from March on"))


@pytest.mark.parametrize("text,value,category", [
    ("Web: klinikum-stuttgart.de | Tel", "klinikum-stuttgart.de", "URL"),
    ("Hammer Deich 179a, 20537 Hamburg", "Hammer Deich 179a", "ADRESSE"),
    ("Theodor-Heuss-Ring 13, 50668 Köln", "Theodor-Heuss-Ring 13", "ADRESSE"),
    ("Fax 06131 916388", "06131 916388", "TELEFON"),
])
def test_domains_and_streets(text, value, category):
    assert (value, category) in found(text)


def test_abbreviations_are_no_domains():
    assert not any(c == "URL" for _, c in found("z.B. bzw. u.a. ca. 5 mg, Dr.med. Huber"))


@pytest.mark.parametrize("text,value,category", [
    ("Patientin: Lu Do, geb. Schlüter am 19.05.1960\n", "19.05.1960", "GEBURTSDATUM"),
    ("Aufnahmebefund: 55J., 12.12.1968 als verifiziertes Geburtsdatum erfasst", "12.12.1968", "GEBURTSDATUM"),
    ("Hinter der Mauer 58, 54290 Trier", "Hinter der Mauer 58", "ADRESSE"),
    ("Vor dem Tor 3", "Vor dem Tor 3", "ADRESSE"),
])
def test_birthdates_with_birth_name_and_more_streets(text, value, category):
    assert (value, category) in found(text)


@pytest.mark.parametrize("text,value", [
    ("Pat.-ID 533396 | Fall", "533396"),
    ("Betriebsstätten-Nr. 531122566", "531122566"),
])
def test_more_id_labels(text, value):
    assert (value, "KENNUMMER") in found(text)


@pytest.mark.parametrize("text", ["geb. 06.1957", "seit 06.2019 in Behandlung", "Erstdiagnose 3.2021"])
def test_month_and_year_is_a_date_not_an_id(text):
    """Bleibt beim teilweise geschwärzten Geburtsdatum »06.1957« stehen, darf die Gegenprüfung das nicht als
    Kennnummer nachschwärzen. Monat.Jahr ist auch sonst ein Datum, keine Nummer."""
    from tacita.patterns import find_patterns
    assert not [m for m in find_patterns(text) if m.category in ("KENNUMMER", "NUMMER")]

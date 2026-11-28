from tarnkappe.detect import cue_findings
from tarnkappe.ocr import Word


def words_of(text):
    out = []
    for li, line in enumerate(text.splitlines()):
        for wi, t in enumerate(line.split()):
            out.append(Word(t, wi * 10, li * 10, wi * 10 + 9, li * 10 + 9, 90, f"{li}"))
    return out


def persons(text):
    return {f.text for f in cue_findings(0, "ocr", words_of(text), frozenset(), False) if f.category == "PERSON"}


def orgs(text):
    return {f.text for f in cue_findings(0, "ocr", words_of(text), frozenset(), False) if f.category == "ORGANISATION"}


def test_address_block_name_on_next_line():
    assert persons("Herrn\nHans-Jürgen Behrendt\nLindenallee 7") == {"Hans-Jürgen Behrendt"}


def test_role_does_not_reach_into_next_line():
    assert persons("Dr. med. Brigitte Hoffmann, Oberärztin\nTel.: 0421 555") == {"Brigitte Hoffmann"}


def test_label_with_surname_first():
    assert "Behrendt, Hans-Jürgen" in persons("Patient: Behrendt, Hans-Jürgen, geb. 14.06.1957")


def test_relatives_and_titles():
    assert persons("Die Ehefrau Ilse Behrendt war da. Rücksprache mit Prof. Dr. Kurt von Wenzel.") == {
        "Ilse Behrendt", "Kurt von Wenzel"}


def test_organisations_without_department_names():
    assert orgs("Klinikum Weserland · Klinik für Kardiologie") == {"Weserland"}
    assert orgs("Überweisung vom St. Josef-Hospital") == {"Josef-Hospital"}


def test_disease_eponyms_are_not_people():
    assert persons("Morbus Parkinson, Z. n. Hashimoto-Thyreoiditis") == set()

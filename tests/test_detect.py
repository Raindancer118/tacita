from tacita.config import builtin_exceptions
from tacita.detect import cue_findings
from tacita.ocr import Word
from tacita.textnorm import plain

EX = frozenset(plain(x) for x in builtin_exceptions())


def words_of(text):
    out = []
    for li, line in enumerate(text.splitlines()):
        for wi, t in enumerate(line.split()):
            out.append(Word(t, wi * 10, li * 10, wi * 10 + 9, li * 10 + 9, 90, f"{li}"))
    return out


def persons(text):
    return {f.text for f in cue_findings(0, "ocr", words_of(text), EX, False) if f.category == "PERSON"}


def orgs(text):
    return {f.text for f in cue_findings(0, "ocr", words_of(text), EX, False) if f.category == "ORGANISATION"}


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


def test_all_caps_names_and_hospitals():
    assert "CHRIST, Charlotte" in persons("Patientin: CHRIST, Charlotte, geb. 1.2.1950")
    assert orgs("UNIKLINIK DEPPENDORF Abteilung") == {"DEPPENDORF"}
    assert "Bärental" in orgs("Klinik für Allgemeinchirurgie des Diakonissenkrankenhauses Bärental")
    assert orgs("Landeskrankenhaus Neustadt, Epilepsie-Einheit") == {"Neustadt"}


def test_academic_titles_and_initials():
    assert persons("Univ. Prof. Dr. mult. Pinocchio Cwerg-Nase") == {"Pinocchio Cwerg-Nase"}
    assert persons("Univ.-Prof. Dr. Horst Auenbrugger") == {"Horst Auenbrugger"}
    assert "J. Thiel" in persons("Befund: J. Thiel, OA")
    assert persons("V. a. M. Parkinson") == set()


def test_english_cues():
    assert persons("Dear Mrs. Katherine Willis, the patient Mr. John Doe") == {"Katherine Willis", "John Doe"}
    assert "Willis, Katherine" in persons("Patient: Willis, Katherine")
    assert "Benjamin Cartwright" in persons("accompanied by her husband Benjamin Cartwright.")
    assert orgs("St. Anthony Medical Center, Manchester") >= {"St. Anthony"} or \
        "Anthony" in " ".join(orgs("St. Anthony Medical Center, Manchester"))


def test_person_spans_are_trimmed_to_the_name():
    from tacita.detect import trim_entity
    assert trim_entity("Frau Kollegin Weigel", "PERSON") == "Weigel"
    assert trim_entity("Frau Kollegin", "PERSON") == ""
    assert trim_entity("Die Patientin", "PERSON") == ""
    assert trim_entity("OA Doz. Dr. Leber Ronny", "PERSON") == "Leber Ronny"
    assert trim_entity("Frau Beatrice DE BEAUHARNAIS", "PERSON") == "Beatrice DE BEAUHARNAIS"
    assert trim_entity("Frau de Beauharnais", "PERSON") == "de Beauharnais"
    assert trim_entity("Mutter der Patientin", "PERSON") == ""
    assert trim_entity("80 jährige Patientin", "PERSON") == ""
    assert trim_entity("Mrs. Katherine Willis", "PERSON") == "Katherine Willis"
    assert trim_entity("Klinik für Onkologie", "ORGANISATION") == ""
    assert trim_entity("Gesundheitszentrum Rastede", "ORGANISATION") == "Gesundheitszentrum Rastede"


def test_surname_first_in_caps_after_salutation():
    assert "DAMARIS, Dyonisia" in persons("Aufenthalt von Frau DAMARIS, Dyonisia, vom 2.5.2018")


def test_glued_titles_and_name_before_birthdate():
    assert "Theodor" in persons("unseren Patienten, Herrn Mag.Theodor, der sich")
    assert "Leitner" in persons("Mobilisation von Fr. Dr.Leitner unter TB")
    assert "Carter, Milo" in persons("Carter, Milo, born on 12/03/1950")
    assert "Weil, Klementine" in persons("Weil, Klementine, geb. 16.01.1993, PIZ: 1822544")


def test_city_after_hospital_name():
    found = {(f.category, f.text) for f in cue_findings(0, "ocr", words_of(
        "General Surgery Department, Mount Sinai Hospital, Denver\nUCLA Medical Center, Los Angeles"), EX, False)}
    assert ("ORT", "Denver") in found and ("ORT", "Los Angeles") in found


def test_english_titles_roles_and_hospitals():
    assert "Gregory Lee" in persons("Examiner: Attending Physician MD Gregory Lee / Attending")
    assert "Stephanie Cartwright" in persons("M.D. Stephanie Cartwright,\nAttending Physician")
    assert "Bechterew" in persons("GKCT-Befund (Dr. Bechterew): Keine Thrombosen")
    assert persons("Verdacht auf Morbus Bechterew") == set()
    o = orgs("Rehabilitation Hospital St. Andrew in the Woods, Portland, ME 04102")
    assert any("Andrew" in x for x in o), o
    assert any("Stony Brook" in x for x in orgs("Clinic at Stony Brook University School of Medicine"))


def test_comma_after_role():
    assert "An Yi" in persons("wir berichten über unseren Kollege, An Yi, geb. 04.05.1983")

from tarnkappe.placeholders import Registry


def test_labels_are_stable_and_merge_ocr_variants(tmp_path):
    path = tmp_path / "z.json"
    r = Registry(path)
    a = r.label("ADRESSE", "ADRESSE:brueckenstrasse12")
    assert r.label("ADRESSE", "ADRESSE:bruckenstrasse12") == a
    assert r.label("ADRESSE", "ADRESSE:hauptstrasse3") != a
    assert r.label("PERSON", "profil:PATIENT", "PATIENT") == "PATIENT"
    r.save()
    assert Registry(path).label("ADRESSE", "ADRESSE:brueckenstrasse12") == a

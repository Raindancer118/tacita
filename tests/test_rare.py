from conftest import make_digital
from tarnkappe.pipeline import run
from tarnkappe.rare import matcher


def hits(text, level="sehr_selten"):
    tokens = text.split()
    return [(h.text, h.code) for h in matcher(level).find(tokens)]


def test_very_rare_disease_names_in_german_and_english():
    assert hits("Diagnose: Hutchinson-Gilford-Progerie-Syndrom, Z. n. Sturz") or \
        hits("Diagnose: Progerie, Z. n. Sturz") == [("Progerie,", "740")]
    assert [c for _, c in hits("known Hutchinson-Gilford progeria syndrome since birth")] == ["740"]
    assert [c for _, c in hits("Verdacht auf MELAS")] == ["550"]
    assert hits("TPHA negativ, HGPS") == []


def test_ocr_typos_in_long_names():
    assert [c for _, c in hits("bekanntes Hutchinson-Gilford-Syndrorn")] == ["740"]


def test_common_diseases_stay():
    assert hits("Diabetes mellitus Typ 2, arterielle Hypertonie, Morbus Parkinson, Asthma bronchiale") == []
    assert hits("Gaucher-Krankheit") == []  # selten, aber nicht sehr selten
    assert [c for _, c in hits("Morbus Gaucher", "selten")] == ["355"]


def test_exclusive_icd_codes():
    assert [c for _, c in hits("ICD-10: Q55.5, I10")] == ["49"]


def test_pipeline_replaces_rare_disease_consistently(workspace):
    make_digital(workspace / "Eingang" / "a.pdf", "Diagnosen: Progerie, Diabetes mellitus Typ 2\n")
    make_digital(workspace / "Eingang" / "b.pdf", "Bekannte Progerie seit Kindheit, Hypertonie\n")
    run(workspace)
    a = (workspace / "Ausgang" / "a.txt").read_text(encoding="utf-8")
    b = (workspace / "Ausgang" / "b.txt").read_text(encoding="utf-8")
    assert "Progerie" not in a + b
    assert "[SELTENE_ERKRANKUNG_1]" in a and "[SELTENE_ERKRANKUNG_1]" in b
    assert "Diabetes mellitus" in a and "Hypertonie" in b


def test_bare_names_and_anatomy_are_no_rare_diseases():
    text = ("Christian-Drosten-Klinik, Dr. Anderson, Herr Schnitzler, retroperitoneal und mediastinal, "
            "occipital, insulin 0.122, Rhabdomyosarkom vom Typ")
    found = [t for t, _ in hits(text)]
    assert found == [] or all("Rhabdomyosarkom" in t and "vom" not in t for t in found), found

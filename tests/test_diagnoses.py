"""Alpha-ID-SE (BfArM): gängige Diagnosen bleiben stehen, seltene (mit Orpha-Code) werden erkannt."""
import hashlib
from importlib import resources

import pytest

from tacita.diagnoses import common_diagnosis, orpha_terms


def test_file_is_shipped_unchanged():
    """Änderungsverbot (§ 62 UrhG): die Datei des BfArM wird nie verändert mitgeliefert."""
    data = resources.files("tacita").joinpath("data/alphaidse2027.zip").read_bytes()
    assert hashlib.sha256(data).hexdigest() == "97cce416b64a928e49407bb3aa0fcf9e9b55cd29df97004ea994d7d21f9a3fed"


@pytest.mark.parametrize("text, category, common", [
    ("Hypertonie", "PERSON", True),
    ("Hypertonie.", "ORGANISATION", True),
    ("Koronare Herzkrankheit", "PERSON", True),
    ("Gastritis", "ORT", True),
    ("Asthma", "ORGANISATION", True),
    ("Krebs", "PERSON", False),  # auch ein Nachname
    ("Brand", "PERSON", False),
    ("Hunger", "PERSON", False),
    ("Fabry-Krankheit", "ORGANISATION", False),  # selten: Orpha-Code, wird geschwärzt
    ("Hans-Jürgen Behrendt", "PERSON", False),
    ("Wegener", "PERSON", False),
])
def test_common_diagnoses(text, category, common):
    assert common_diagnosis(text, category) is common


def test_rare_terms_come_with_orpha_codes():
    terms = orpha_terms()
    assert len(terms) > 10_000
    assert all(code.isdigit() for code, _ in terms[:100])
    assert any("Fabry" in t for _, t in terms)


def test_rare_matcher_learns_german_synonyms_from_alpha_id():
    """Ein Synonym, das nur in der Alpha-ID-SE steht, wird über den Orpha-Code als selten erkannt."""
    from tacita.rare import _rows, matcher
    ranks = {code: rank for code, rank, _, _ in _rows()}
    names = {value for _, _, kind, value in _rows() if kind == "name"}
    m = matcher("sehr_selten")
    extra = [(c, t) for c, t in orpha_terms() if ranks.get(c, 9) <= 2 and t not in names
             and len(t.split()) <= 4 and t.endswith("syndrom")]
    assert extra, "Alpha-ID-SE kennt Schreibweisen, die in Orphanet fehlen"
    found = sum(1 for code, term in extra[:50] if (h := m.find(term.split())) and h[0].code == code)
    assert found >= len(extra[:50]) * 0.8, f"{found} von {len(extra[:50])}"


def test_common_diagnoses_are_not_rare():
    """Gegenprobe: eine Volkskrankheit darf durch die Alpha-ID-Synonyme nicht als selten gelten."""
    from tacita.rare import matcher
    m = matcher("selten")
    for text in ["Hypertonie", "Diabetes mellitus Typ 2", "Koronare Herzkrankheit", "Asthma bronchiale",
                 "Morbus Parkinson", "Vorhofflimmern", "Pneumonie", "Gastritis"]:
        assert not m.find(text.split()), text

import pytest

from tacita.terms import Term, TermMatcher


def hits(matcher, text):
    tokens = text.split()
    return [" ".join(tokens[m.start:m.end]) for m in matcher.find(tokens)]


@pytest.fixture
def mueller():
    return TermMatcher([Term("Müller", "PERSON")])


@pytest.mark.parametrize("variant", [
    "Müller", "MÜLLER", "Mueller", "Muller", "Mülller", "Mül1er", "Müiler", "Müller,", "(Müller)",
])
def test_fuzzy_variants_of_a_name_match(mueller, variant):
    assert hits(mueller, f"Sehr geehrter Herr {variant} wir berichten") == [variant]


def test_split_token_is_matched(mueller):
    assert hits(mueller, "Herrn Mül ler wohnhaft") == ["Mül ler"]


def test_glued_token_is_matched(mueller):
    assert hits(mueller, "Patient HansMüller geb.") == ["HansMüller"]


def test_common_words_are_not_fuzzy_matched():
    m = TermMatcher([Term("Koch", "PERSON"), Term("Mohr", "PERSON")])
    assert hits(m, "Er war noch nie mehr dort") == []
    assert hits(m, "Herr Koch und Frau Mohr") == ["Koch", "Mohr"]


def test_short_terms_need_exact_match():
    m = TermMatcher([Term("Ott", "PERSON")])
    assert hits(m, "Herr Ott kam mit Otto") == ["Ott"]


def test_multi_word_term_with_ocr_errors():
    m = TermMatcher([Term("Kreiskrankenhaus Ammerland", "ORGANISATION")])
    assert hits(m, "im Kreiskrankenhaus Amerland behandelt") == ["Kreiskrankenhaus Amerland"]
    assert hits(m, "im Kreiskranken haus Ammerland behandelt") == ["Kreiskranken haus Ammerland"]


def test_number_term_tolerates_spacing_and_lookalikes():
    m = TermMatcher([Term("A123456789", "VERSICHERTENNUMMER")])
    assert hits(m, "Vers.-Nr. A 123 456 789 gültig") == ["A 123 456 789"]
    assert hits(m, "Vers.-Nr. A12345G789 gültig") == ["A12345G789"]


def test_longest_match_wins_and_matches_do_not_overlap():
    m = TermMatcher([Term("Hans", "PERSON"), Term("Hans Müller", "PERSON")])
    found = m.find("Herr Hans Müller kam".split())
    assert [(f.start, f.end, f.term.text) for f in found] == [(1, 3, "Hans Müller")]


def test_digits_inside_text_terms_must_match_exactly():
    m = TermMatcher([Term("Lindenallee 7", "ADRESSE"), Term("26131 Oldenburg", "ADRESSE")])
    assert hits(m, "wohnhaft Lindenalee 7 in") == ["Lindenalee 7"]
    assert hits(m, "wohnhaft Lindenallee 9 in") == []
    assert hits(m, "Praxis 26122 Oldenburg") == []


def test_eponym_combinations_count_as_exceptions():
    from tacita.textnorm import is_exception
    ex = frozenset({"parkinson", "hashimoto", "weserland"})
    assert is_exception("Morbus Parkinson", ex)
    assert is_exception("Hashimoto-Thyreoiditis", ex)
    assert is_exception("Weserland", ex)
    assert not is_exception("Dr. Parkinson Meier", ex)
    assert not is_exception("Morbus", ex)


def test_word_like_surnames_only_in_name_context():
    m = TermMatcher([Term("Leber", "PERSON", word_guard=True, capital_only=True)])
    assert hits(m, "Befund von Leber liegt vor") == ["Leber"]
    assert hits(m, "Rücksprache mit Dr. Leber erfolgt") == ["Leber"]
    assert hits(m, "Sonographie der Leber unauffällig") == []
    assert hits(m, "eine vergrößerte Leber tastbar") == []
    assert hits(m, "Abdomen: Leber: glatt begrenzt") == []
    assert hits(m, "Milz unauffällig. Leber vergrößert") == []



def test_pure_numbers_never_match_text_terms():
    m = TermMatcher([Term("Ol-lo", "ORGANISATION"), Term("Müller", "PERSON")])
    assert hits(m, "brief 0110 von Mül1er") == ["Mül1er"]


def test_word_guard_respects_medical_context_and_compounds():
    m = TermMatcher([Term("Alzheimer", "PERSON", word_guard=True, capital_only=True)])
    assert hits(m, "Frau Amanda Alzheimer kam. Mit Alzheimer besprochen") == ["Alzheimer", "Alzheimer"]
    assert hits(m, "Verdacht auf Morbus Alzheimer") == []
    assert hits(m, "bei bekannter Alzheimer-Demenz") == []
    assert hits(m, "V. a. M. Alzheimer") == []


def test_word_like_surnames_after_verbs_but_not_after_articles():
    m = TermMatcher([Term("Winter", "PERSON", word_guard=True, capital_only=True),
                     Term("Koch", "PERSON", word_guard=True, capital_only=True)])
    assert hits(m, "Im Verlauf entwickelte Koch Fieber") == ["Koch"]
    assert hits(m, "Wir entlassen Winter heute") == ["Winter"]
    assert hits(m, "Die Aufnahme von Winter erfolgte") == ["Winter"]
    assert hits(m, "Angehörigen (Winter, Winter und Winter) hatten") == ["(Winter,", "Winter", "Winter)"]
    assert hits(m, "im Winter gestürzt, der Koch der Klinik") == []


def test_organ_names_keep_the_strict_guard():
    m = TermMatcher([Term("Leber", "PERSON", word_guard=True, capital_only=True)])
    assert hits(m, "Sonographie: vergrößerte Leber") == []
    assert hits(m, "Befund von Leber liegt vor") == ["Leber"]


def test_ner_chunks_overlap_and_cover_everything():
    from tacita.ner import CHUNK, OVERLAP, _chunks
    text = "\n".join(f"Zeile {i} mit etwas Text und dem Namen Kowalczyk" for i in range(120))
    chunks = list(_chunks(text))
    assert all(len(c) <= CHUNK for _, c in chunks)
    covered = set()
    for start, c in chunks:
        assert text[start:start + len(c)] == c
        covered.update(range(start, start + len(c)))
    assert covered >= set(i for i, ch in enumerate(text) if ch != "\n")
    assert all(chunks[k + 1][0] < chunks[k][0] + len(chunks[k][1]) for k in range(len(chunks) - 1)), "überlappen"
    assert len(list(_chunks("kurz"))) == 1

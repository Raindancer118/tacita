"""Unscharfe Suche nach bekannten Begriffen in Tokenfolgen (Tippfehler, OCR-Fehler, zerrissene oder verklebte Wörter)."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein

from .textnorm import allowed_edits, common_words, fold, is_numeric, plain, subtokens


@dataclass(frozen=True)
class Term:
    text: str
    category: str
    source: str = "begriff"
    entity: str = ""  # gleiche Entität -> gleicher Platzhalter, auch bei verschiedenen Schreibweisen
    label: str = ""  # fester Platzhalter, z. B. PATIENT
    capital_only: bool = False  # nur großgeschriebene Fundstellen (Nachnamen, die auch Wörter sind)
    word_guard: bool = False  # Name, der auch ein normales Wort ist: Satzkontext prüfen ("der Leber" ist das Organ)


@dataclass(frozen=True)
class TermMatch:
    start: int  # Token-Index, inklusiv
    end: int  # Token-Index, exklusiv
    term: Term
    distance: int


@dataclass(frozen=True)
class _Prepared:
    term: Term
    key: str
    numeric: bool
    allowed: int
    digits: str  # Ziffern in Text-Begriffen ("Lindenallee 7") müssen exakt stimmen
    n_sub: int  # Wortteile des Begriffs


class TermMatcher:
    def __init__(self, terms):
        self._by_len: dict[int, list[_Prepared]] = defaultdict(list)
        self._max_len = 0
        seen = set()
        for t in terms:
            numeric = is_numeric(t.text)
            key = fold(t.text, numeric)
            if len(key) < 2 or (key, numeric) in seen:
                continue
            seen.add((key, numeric))
            digits = "" if numeric else "".join(c for c in plain(t.text) if c.isdigit())
            p = _Prepared(t, key, numeric, allowed_edits(len(key), numeric), digits, len(subtokens(t.text)))
            self._by_len[len(key)].append(p)
            self._max_len = max(self._max_len, len(key) + p.allowed)

    def __bool__(self):
        return bool(self._by_len)

    def find(self, tokens: list[str]) -> list[TermMatch]:
        if not self._by_len:
            return []
        subs: list[tuple[str, int]] = [(s, i) for i, tok in enumerate(tokens) for s in subtokens(tok)]
        alpha = [fold(s, False) for s, _ in subs]
        digit = [fold(s, True) for s, _ in subs]
        raw_digits = ["".join(c for c in plain(s) if c.isdigit()) for s, _ in subs]
        has_alpha = [any(c.isalpha() for c in s) for s, _ in subs]
        first_sub = [k == 0 or subs[k - 1][1] != subs[k][1] for k in range(len(subs))]
        last_sub = [k == len(subs) - 1 or subs[k + 1][1] != subs[k][1] for k in range(len(subs))]
        # Großgeschriebene Fundstellen nur gegen deutsche Wörter prüfen, sonst wäre "Muller" (englisch) gesperrt
        common_lower, common_upper = common_words(True), common_words(False)
        candidates: list[TermMatch] = []
        for a in range(len(subs)):
            for numeric, folded in ((False, alpha), (True, digit)):
                joined = ""
                for b in range(a, len(subs)):
                    joined += folded[b]
                    if len(joined) > self._max_len:
                        break
                    for length in range(max(1, len(joined) - 3), len(joined) + 4):
                        for p in self._by_len.get(length, ()):
                            if p.numeric != numeric or abs(length - len(joined)) > p.allowed:
                                continue
                            d = Levenshtein.distance(joined, p.key, score_cutoff=p.allowed)
                            if d > p.allowed:
                                continue
                            if d and a == b:
                                tok = subs[a][0]
                                if tok.lower() in (common_upper if tok[:1].isupper() else common_lower):
                                    continue
                            if p.term.capital_only and not subs[a][0][:1].isupper():
                                continue
                            if p.term.word_guard and (b - a + 1 != p.n_sub or not first_sub[a] or not last_sub[b]
                                                      or not _name_context(tokens, subs[a][1], subs[b][1])):
                                continue  # "Alzheimer-Demenz", "Morbus Alzheimer", "der Leber"
                            if p.digits and "".join(raw_digits[a:b + 1]) != p.digits:
                                continue
                            if not numeric and not any(has_alpha[a:b + 1]):
                                continue  # "011" ist keine OCR-Variante von "O-11"
                            candidates.append(TermMatch(subs[a][1], subs[b][1] + 1, p.term, d))
        return _select(candidates)


_ARTIKEL = frozenset("""der die das den dem des ein eine einen einem einer eines kein keine keinen keinem keiner
meine meiner seine seiner ihre ihrer ihrem ihren unsere unserer im am vom zum zur beim ins the a an his her its their
this that""".split())
# Namen, die auch Körperteile oder Befunde sind, brauchen den strengen Schutz ("vergrößerte Leber", Satzanfang)
_MEDIZIN_NOMEN = frozenset("""leber herz hals kopf fuss fuß hand bein arm blut galle niere magen darm brust ruecken rücken
knie haut mund nase auge ohr zahn puls fieber husten schmerz druck stein kern lunge milz hirn nerv muskel knochen
gelenk schulter huefte hüfte zunge lippe""".split())
_MEDIZIN_DAVOR = frozenset({"morbus", "m.", "mb.", "v.a.", "dd", "typ", "z.n.", "st.p.", "nach"})
_ADJEKTIV = re.compile(r"[a-zäöüß]{3,}(?:e|en|er|es|em)$")


def _name_context(tokens: list[str], first: int, last: int) -> bool:
    if tokens[last].rstrip().endswith(":"):
        return False
    if first == 0:
        return True
    prev = tokens[first - 1].strip("(\"'„")
    low = prev.lower()
    if low in _MEDIZIN_DAVOR:
        return False
    if prev[:1].islower() and low in _ARTIKEL:
        return False  # "im Winter", "ein Freund", "der Leber"
    word = tokens[first].strip("(\"'„,.;:)").lower()
    if word not in _MEDIZIN_NOMEN:
        return True  # "entwickelte Koch", "entlassen Winter": Verben vor Namen sind normal
    if prev.endswith((".", ":", ";")) and not re.fullmatch(r"(?:Dr|Prof|Fr|Hr|med|Mr|Mrs|Ms|[A-ZÄÖÜ])\.", prev):
        return False  # Satz- oder Abschnittsanfang
    return not (prev[:1].islower() and _ADJEKTIV.fullmatch(low))


def _select(candidates: list[TermMatch]) -> list[TermMatch]:
    candidates.sort(key=lambda m: (-len(fold(m.term.text, False)), m.distance, m.end - m.start, m.start))
    taken: set[int] = set()
    chosen = []
    for m in candidates:
        span = range(m.start, m.end)
        if any(i in taken for i in span):
            continue
        taken.update(span)
        chosen.append(m)
    return sorted(chosen, key=lambda m: m.start)

"""Erkennung auf Wortströmen: Regeln, Hinweiswörter (Herr, Dr., Klinikum ...) und bekannte Begriffe."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .ocr import Word
from .patterns import find_patterns
from .terms import TermMatcher
from .textnorm import fold, is_exception, is_numeric, plain

# Reihenfolge = Vorrang bei Überschneidungen (kleiner gewinnt)
SOURCE_PRIORITY = {"profil": 0, "begriff": 1, "regel": 2, "selten": 2, "gelernt": 3, "dokument": 3, "hinweiswort": 4, "sprachmodell": 5,
                   "ki": 6, "deid": 6, "nachpruefung": 7}


@dataclass(frozen=True)
class Finding:
    page: int
    stream: str
    words: tuple[int, ...]
    category: str
    entity: str
    source: str
    confidence: float
    text: str
    label: str = ""

    def to_list(self):
        return [self.page, self.stream, list(self.words), self.category, self.entity, self.source,
                self.confidence, self.text, self.label]

    @classmethod
    def from_list(cls, v):
        return cls(v[0], v[1], tuple(v[2]), v[3], v[4], v[5], v[6], v[7], v[8])


def stream_text(words: list[Word]) -> tuple[str, list[tuple[int, int]]]:
    parts, offsets, pos, last_line = [], [], 0, None
    for w in words:
        if last_line is not None:
            sep = " " if w.line == last_line else "\n"
            parts.append(sep)
            pos += 1
        offsets.append((pos, pos + len(w.text)))
        parts.append(w.text)
        pos += len(w.text)
        last_line = w.line
    return "".join(parts), offsets


def words_in_span(offsets: list[tuple[int, int]], start: int, end: int) -> tuple[int, ...]:
    return tuple(i for i, (s, e) in enumerate(offsets) if s < end and start < e)


# Fachrichtungen und allgemeine Klinikwörter: verraten niemanden, die KI hält sie aber gern für Einrichtungen
_FACH = re.compile(
    r"^(?:\w*(?:olog(?:ie|isch\w*|e|en|in)|iatr(?:ie|isch\w*)|medizin(?:isch\w*)?|chirurg(?:ie|isch\w*|en)?|"
    r"ästhesi\w*|internist\w*|orthopäd\w*|pädie|pädisch\w*|therapie|therapeut\w*|pflege|diagnostik)|"
    r"klinik|kliniken|klinikum|abteilung|station|ambulanz|zentrum|bereich|fachbereich|sektion|institut|praxis|"
    r"poliklinik|notaufnahme|intensivstation|hno|innere|allgemeine|spezielle|operative|konservative|koronare|"
    r"akute|akuter|chronische|chronischer|arterielle|essentielle|"
    # Funktionen und Rollen: verraten niemanden, der Name daneben wird eigens geschwärzt
    r"\w*(?:arzt|ärztin|ärzte)|leitend\w*|stellvertretend\w*|geschäftsführend\w*|komm|kommissarisch\w*|"
    r"assistenz|pflegekraft|pflegedienstleitung|stationsleitung|krankenschwester|krankenpfleger\w*|"
    r"psycholog\w*|physiotherapeut\w*|ergotherapeut\w*|logopäd\w*|sozialdienst|mfa|pdl|"
    r"für|und|der|die|das|des|den|dem|f\.)$", re.I)
# Feldnamen ohne Wert, etwa "KVNR:" oder "Pat.-ID:", der Wert selbst wird über die Muster geschwärzt
_FELD = re.compile(
    r"^(?:kvnr|kv-?nr|fall-?nr|fallnummer|pat(?:ienten)?-?id|pat-?nr|patientennummer|e-?mail|mail|tel|telefon|"
    r"telefax|fax|mobil|handy|geb|geboren|name|anschrift|adresse|bsnr|lanr|ik|ik-?nr|versichertennummer|"
    r"krankenkasse|kostenträger|aufnahme-?nr|zimmer|station)$", re.I)


# Diagnosen an typischen Fachendungen. Nur lange Wörter, damit Vornamen wie Melanie oder Rose sicher bleiben.
_DIAGNOSE = re.compile(
    r"^\w{3,}(?:tonie|ämie|itis|osen?|algie|pathie|plegie|trophie|insuffizienz|stenose|sklerose|karzinom|syndrom|"
    r"ektomie|skopie|gra(?:ph|f)ie|tomie|urie|krankheit|erkrankung|infarkt|fraktur|diabetes|zirrhose|embolie|"
    r"thrombose|blutung|schmerzen?|fieber)$", re.I)
_BETRAG = re.compile(r"\d+,\d{2}\b|\b(?:EUR|Euro)\b|€")


def plausible_model_finding(text: str, category: str, source: str) -> bool:
    """Modelle, vor allem kleine Sprachmodelle, melden auch Diagnosen, Beträge oder Behandlungsdaten. Ein Fund
    zählt nur, wenn er nach dem aussieht, was er sein soll."""
    if harmless_model_text(text):
        return False
    from .diagnoses import common_diagnosis
    if common_diagnosis(text, category):
        return False
    words = [re.sub(r"[^\wÄÖÜäöüß-]", "", w) for w in text.split()]
    words = [w for w in words if w]
    if words and all(_DIAGNOSE.match(w) or _FACH.match(w) for w in words) and any(_DIAGNOSE.match(w) for w in words):
        return False
    if _BETRAG.search(text):
        return False
    digits = sum(c.isdigit() for c in text)
    if category in ("KENNUMMER", "TELEFON", "NUMMER") and digits < 5:
        return False
    if source == "sprachmodell" and category in ("DATUM", "GEBURTSDATUM"):
        return False  # Daten erkennen die Regeln zuverlässiger, das Modell verwechselt Behandlungs- und Geburtsdatum
    if category == "PERSON" and (digits or len(words) > 5):
        return False
    return True


def harmless_model_text(text: str) -> bool:
    """Besteht ein Modellfund nur aus Fachbegriffen, Klinik-Füllwörtern oder Feldnamen, wird er nicht geschwärzt.
    Seltene Erkrankungen laufen über eine eigene Regel und sind davon nicht betroffen."""
    tokens = [t for t in re.split(r"[\s/]+", text.strip()) if t]
    if not tokens:
        return True
    cleaned = [re.sub(r"^[^\wÄÖÜäöü]+|[^\wÄÖÜäöü]+$", "", t).replace(".", "").replace("-", "") or "-" for t in tokens]
    fields = [_FELD.match(c) is not None for c in cleaned]
    medical = [_FACH.match(c) is not None for c in cleaned]
    return all(f or m or c == "-" for f, m, c in zip(fields, medical, cleaned))


def entity_key(category: str, text: str) -> str:
    return f"{category}:{fold(text, is_numeric(text))}"


def pattern_findings(page: int, stream: str, words: list[Word], text_offsets=None) -> list[Finding]:
    text, offsets = text_offsets or stream_text(words)
    out = []
    for s in find_patterns(text):
        idx = words_in_span(offsets, s.start, s.end)
        if idx:
            value = text[s.start:s.end]
            out.append(Finding(page, stream, idx, s.category, entity_key(s.category, value), "regel", 1.0, value))
    return out


_TITEL = (r"(?:Doctor of Medicine|(?:Dr|Drs|DDr|Prof|med|dent|vet|rer|nat|phil|habil|[Uu]niv|PD|Dipl|MUDr|Doz|Prim|mult|"
          r"Ing|Mag|Doctor|Professor|Dott|MD|M\.D|PhD|Mrs|Mr|Ms|Mx|Attending|Physician|Associate|Assistant|Surgeon)\.?(?:-[\wäöü]+\.?)?|h\.\s?c\.)")
_NAMENSWORT = (r"(?:[A-ZÄÖÜ][a-zäöüßéèáçñ']+(?:-[A-ZÄÖÜ][a-zäöüßéèáçñ']+)?|[A-ZÄÖÜ]{2,}(?:-[A-ZÄÖÜ]{2,})?(?![a-zäöü])|"
               r"[A-ZÄÖÜ]\.(?:-[A-ZÄÖÜ]\.)?)")
_PARTIKEL = r"(?:von der|van der|von|van|de la|de|der|zu|ten|vom|da|di|del|le|la|O')"
_NAME = rf"((?:{_PARTIKEL}[ \t]+)?{_NAMENSWORT}(?:[ \t]+(?:{_PARTIKEL}[ \t]+)?{_NAMENSWORT}){{0,2}})"
_ROLLEN = (r"Ehefrau|Ehemann|Ehegattin|Ehegatte|Lebensgefährtin|Lebensgefährte|Tochter|Sohn|Bruder|Schwester|Mutter|"
           r"Vater|Enkelin|Enkel|Betreuerin|Betreuer|Hausärztin|Hausarzt|Oberärztin|Oberarzt|Chefärztin|Chefarzt|"
           r"Assistenzärztin|Assistenzarzt|Stationsärztin|Stationsarzt|Fachärztin|Facharzt|Kollegin|Kollege|"
           r"Pflegerin|Pfleger|Therapeutin|Therapeut|Physiotherapeutin|Physiotherapeut|OA|OÄ|CA|FA|Dr\.|Prof\.|"
           r"wife|husband|daughter|son|mother|father|brother|sister|partner|nurse|physician|surgeon|consultant|"
           r"Doctor|Professor|Physician|Surgeon|Consultant|Nurse|Attending|Resident|Examiner|Chair|MD|M\.D\.")
# Nach einer Anrede darf der Name in der nächsten Zeile stehen (Anschriftenfeld), nach Rollen nicht.
_PERSON_CUE = re.compile(
    rf"\b(?:(?:Herrn?|Frau|Fr\.|Hr\.|z\.\s?Hd\.?|Mr\.?|Mrs\.?|Ms\.?|Miss|Mx\.?|Dear)[ \t]*\n?|(?:{_ROLLEN}),?)"
    rf"[ \t]*(?:{_TITEL}(?:[ \t]+|(?<=\.)))*{_NAME}")
_LABEL_CUE = re.compile(
    r"(?:Patient(?:in)?|Pat\.|Name|Nachname|Vorname|Name,\s?Vorname|Patientenname|Versicherte[r]?|Empfänger|"
    r"Rechnungsempfänger|Absender|Unterschrift|Arzt|Ärztin|Behandler(?:in)?|Untersucher(?:in)?|Befunder(?:in)?|"
    r"Einsender(?:in)?|Überweiser(?:in)?|Ansprechpartner(?:in)?|Patient Name|Physician|Referring Physician|"
    r"Attending|Signed|Surgeon|Examiner|Recipient|Next of kin)\s*:[ \t]*"
    rf"(?:(?:{_TITEL}[ \t]+)*)({_NAMENSWORT}(?:[ \t]+{_NAMENSWORT}){{0,2}}(?:,[ \t]*{_NAMENSWORT}(?:[ \t]+{_NAMENSWORT})?)?)",
    re.I)
# Nachname zuerst in Versalien: "Frau DAMARIS, Dyonisia"
_VERSAL_ZUERST = re.compile(rf"\b(?:Herrn?|Frau|Fr\.|Hr\.|Mr\.?|Mrs\.?|Ms\.?)[ \t]+([A-ZÄÖÜ]{{2,}}(?:-[A-ZÄÖÜ]{{2,}})?,"
                            rf"[ \t]*{_NAMENSWORT}(?:[ \t]+{_NAMENSWORT})?)")
# "Carter, Milo, born on …" / "Weil, Klementine, geb. …"
_NAME_VOR_GEBURT = re.compile(rf"({_NAMENSWORT},[ \t]*{_NAMENSWORT}(?:[ \t]+{_NAMENSWORT})?),?[ \t]*"
                              rf"(?:born|geb\.|geboren|\*|DOB|date of birth)", re.I)
_ORT_NACH_ORG = re.compile(r",[ \t]*((?:St\.[ \t])?[A-Z][a-z]+(?:[ \t][A-Z][a-z]+){0,2})(?:,[ \t]*[A-Z]{2}\b)?")
_INITIALE = re.compile(r"(?<![\w.])([A-ZÄÖÜ]\.(?:-[A-ZÄÖÜ]\.)?[ \t]?[A-ZÄÖÜ][a-zäöüß]{2,}(?:-[A-ZÄÖÜ][a-zäöüß]+)?)\b")
_ORG_NAME = r"((?:St\.[ \t]+|Sankt[ \t]+)?[A-ZÄÖÜ][\wäöüß.-]+(?:[ \t]+(?:am|an[ \t]der|im|in|zu|bei)?[ \t]*[A-ZÄÖÜ][\wäöüß-]+){0,2})"
_ORG_CUE = re.compile(
    r"\b(?:[\wäöüß-]*(?i:krankenhaus|klinikum|kliniken|klinik|spital|hospital)(?:es|s|en)?|(?i:Uniklinik|Praxis|"
    r"Gemeinschaftspraxis|Praxisgemeinschaft|Gemeinschaftslabor|MVZ|Labor|Apotheke|Pflegedienst|Pflegeheim|"
    r"Seniorenheim|Seniorenzentrum|Sanitätshaus|Hospiz|Diakonie|Stift))"
    rf"[ \t]+{_ORG_NAME}")
_ORG_COMPOUND = re.compile(r"\b([A-ZÄÖÜ][\wäöüß]+(?:-[A-ZÄÖÜ][\wäöüß]+)*-(?:Krankenhaus|Klinik|Klinikum|Hospital|"
                           r"Stift|Apotheke|Praxis|Kliniken|Heim))\b")
_ORG_EN = re.compile(r"\b((?:St\.[ \t]+)?[A-Z][\w'-]+(?:[ \t]+[A-Z][\w'-]+){0,3})[ \t]+(?:Medical Cent(?:er|re)|"
                     r"Hospital|Clinic|Infirmary|Health Cent(?:er|re)|Medical Practice|Healthcare|Surgery|"
                     r"University|College|Institute)\b")
# Name nach dem Gattungswort: "Hospital St. Andrew in the Woods", "Hospital of Saint Mary"
_ORG_EN_NACH = re.compile(r"\b(?:Hospital|Clinic|Infirmary|Medical Cent(?:er|re))[ \t]+(?:of[ \t]+)?"
                          r"((?:St\.|Saint)[ \t]+[A-Z][\w'-]+(?:[ \t]+(?:in|of|on)[ \t]+the[ \t]+[A-Z][\w'-]+)?)")

# Wörter, die an den Rändern eines Personen- oder Organisationsfundes nichts mit dem Namen zu tun haben
_RAND = frozenset("""frau fr herr herrn hr mr mrs ms miss mx dear sir madam patient patientin patienten pat kollege
kollegin kollegen dr drs ddr prof prim doz med univ mult dent rer nat phil habil pd dipl mudr ing mag oa oä ca fa
mutter vater tochter sohn eltern ehefrau ehemann großmutter grossmutter großvater grossvater bruder schwester freundin
freund mädchen junge kind baby die der das des den dem ihre ihrer ihren ihr ihrem unsere unserer unser unseren
gemeinsame gemeinsamen gemeinsamer o g og per the our your his her doctor professor of medicine mother father wife
husband daughter son nurse chefarzt oberarzt oberärztin chefärztin assistenzarzt assistenzärztin hausarzt hausärztin
stationsarzt stationsärztin facharzt fachärztin team station und and z hd tel telefon fax mail email seite datum
anlage anlagen betreff rechnung bitte sehr liebe lieber mit für zur zum dank attending physician surgeon
consultant resident examiner chair md m.d associate assistant phd""".split())
_ORG_GENERISCH = frozenset("""klinik klinikum krankenhaus kliniken abteilung station ambulanz zentrum praxis für fuer
der die das des den und innere medizin intensivstation normalstation notaufnahme department unit of the and for
clinic hospital ward center centre service services team bereich sektion institut""".split())
_ORG_ENDUNG = re.compile(r"(?:logie|medizin|chirurgie|therapie|station|ambulanz|einheit|iatrie|ologie|ology|"
                         r"medicine|surgery)$", re.I)
_PARTIKEL_SET = frozenset({"von", "van", "de", "der", "zu", "ten", "vom", "da", "di", "del", "le", "la"})


def _tok(t: str) -> str:
    return t.strip(".,;:()·-*\"'„“").casefold()


def trim_entity(text: str, category: str) -> str:
    """Schneidet Anreden, Rollen, Titel und Abteilungsnamen ab; leer, wenn kein Name übrig bleibt."""
    toks = list(re.finditer(r"\S+", text))
    if category == "PERSON":
        def is_edge(m, left):
            t = _tok(m.group())
            if not t or t in _RAND or any(c.isdigit() for c in t) or "jährig" in t or t.endswith("jaehrige"):
                return True
            first = m.group().lstrip("(\"'„")[:1]
            return first.islower() and not (left and t in _PARTIKEL_SET)
    elif category == "ORGANISATION":
        def is_edge(m, left):
            t = _tok(m.group())
            return not t or t in _ORG_GENERISCH or bool(_ORG_ENDUNG.search(t)) or m.group()[:1].islower()
    else:
        return text.strip()
    while toks and is_edge(toks[0], True):
        toks.pop(0)
    while toks and is_edge(toks[-1], False):
        toks.pop()
    if not toks:
        return ""
    value = text[toks[0].start():toks[-1].end()].strip(" ,.;:·")
    if category == "PERSON" and toks[0].group()[-1:] == "." and len(toks[0].group()) == 2:
        value = text[toks[0].start():toks[-1].end()].rstrip(" ,;:·")
    if category == "ORGANISATION" and all(_tok(t.group()) in _ORG_GENERISCH or _ORG_ENDUNG.search(_tok(t.group()))
                                         for t in toks):
        return ""
    return value


def cue_findings(page: int, stream: str, words: list[Word], exceptions: frozenset[str],
                 keep_orgs: bool, text_offsets=None) -> list[Finding]:
    text, offsets = text_offsets or stream_text(words)
    out = []

    def add(category, start, end, conf, named=False):
        raw = text[start:end]
        value = trim_entity(raw, category)
        if not value or len(plain(value)) < 2:
            return
        # "Morbus Bechterew" bleibt, "Dr. Bechterew" ist ein Mensch
        if is_exception(value, exceptions) and not named:
            return
        s = start + raw.index(value)
        idx = words_in_span(offsets, s, s + len(value))
        if idx:
            out.append(Finding(page, stream, idx, category, entity_key(category, value), "hinweiswort", conf,
                               value))

    for rx, conf in ((_VERSAL_ZUERST, 0.9), (_NAME_VOR_GEBURT, 0.9), (_PERSON_CUE, 0.9), (_LABEL_CUE, 0.9),
                     (_INITIALE, 0.75)):
        for m in rx.finditer(text):
            add("PERSON", m.start(1), m.end(1), conf, named=rx is not _INITIALE)
    if not keep_orgs:
        for rx in (_ORG_CUE, _ORG_COMPOUND, _ORG_EN, _ORG_EN_NACH):
            for m in rx.finditer(text):
                if re.match(_TITEL + r"\s", m.group(1)):
                    continue
                add("ORGANISATION", m.start(1), m.end(1), 0.8)
                after = _ORT_NACH_ORG.match(text, m.end())
                if after:  # "Mount Sinai Hospital, Denver"
                    add("ORT", after.start(1), after.end(1), 0.8)
    return out


def term_findings(page: int, stream: str, words: list[Word], matcher: TermMatcher) -> list[Finding]:
    tokens = [w.text for w in words]
    out = []
    for m in matcher.find(tokens):
        t = m.term
        out.append(Finding(page, stream, tuple(range(m.start, m.end)), t.category, t.entity or entity_key(t.category, t.text),
                           t.source, 1.0 if m.distance == 0 else 0.95, " ".join(tokens[m.start:m.end]), t.label))
    return out

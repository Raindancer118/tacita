"""Arbeitsordner, Einstellungen, Profil und Begriffslisten."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import yaml

from .llm_runtime import MODELLE as _LLM
from .terms import Term
from .textnorm import plain

EINGANG, AUSGANG, INTERN = "Eingang", "Ausgang", ".tacita"

KATEGORIEN = {"PERSON", "ORGANISATION", "ADRESSE", "ORT", "KENNUMMER", "TELEFON", "EMAIL", "BEGRIFF", "DATUM"}

VORLAGE_EINSTELLUNGEN = """\
# Tacita – Einstellungen
#
# Personen, deren Daten in JEDEM Dokument geschwärzt werden, auch mit Tipp- und OCR-Fehlern.
# Die Rolle wird zum Platzhalter: aus "Hans Muster" wird [PATIENT], aus seiner Adresse [PATIENT_ADRESSE].
personen:
  - rolle: PATIENT
    name: Vorname Nachname
    weitere_namen: []          # Geburtsname, Spitzname, andere Schreibweisen
    geburtsdatum: 01.01.1950
    adressen: ["Musterstraße 1, 12345 Musterstadt"]
    telefon: []
    email: []
    kennnummern: []            # Versichertennummer, IBAN, Steuer-ID, Patientennummern ...
#  - rolle: EHEFRAU
#    name: Vorname Nachname

optionen:
  ocr: auto                    # auto: Seiten mit Bildanteil werden immer selbst erkannt | immer
  ocr_sprache: deu+eng
  tesseract_pfad: ""           # leer = automatisch suchen
  ki_erkennung: true           # lokales KI-Modell (GLiNER) findet Namen, Praxen, Adressen
  ki_modell: urchade/gliner_multi_pii-v1
  ki_zweitmodell: LukasKunhardt/german-clinical-deid-base  # deutsches Klinikmodell als zweiter Detektor, leer = aus
  ki_schwelle: 0.5             # ab dieser Sicherheit wird automatisch geschwärzt
  ki_vorschlag_schwelle: 0.3   # darunter ignorieren, dazwischen nur vorschlagen
  sprachmodell:                # optional: lokales Sprachmodell als zusätzlicher Detektor
    aktiv: false
    quelle: tacita             # tacita (eingebaut, per Klick installiert) | extern (Ollama, LM Studio)
    stufe: auto                # auto = das beste Modell für diese Grafikkarte, sonst eine Kennung wie qwen3.8-27b
    auslagern: false           # große MoE-Modelle teils in den Arbeitsspeicher: klüger, aber langsamer
    adresse: http://127.0.0.1:11434
    modell: qwen3:8b
  experimentell:               # Funktionen im Test. Wirken nur, wenn aktiv: true
    aktiv: false
    angriff: false             # Sprachmodell versucht, im Ergebnis noch jemanden zu erkennen
    seitenbild: false          # Sprachmodell sieht das Seitenbild: Handschrift, Stempel, Fotos
    konsens: false             # zweites Sprachmodell einer anderen Familie liest mit
    entwurf: false             # kleines Entwurfsmodell beschleunigt das große
    unsicherheit: false        # zögerliche Funde des Sprachmodells im Editor gelb
    fein_auslagern: false      # beim Auslagern nur so viele Experten in den RAM wie nötig
  datumsangaben: behalten      # behalten | schwaerzen (Geburtsdaten werden immer geschwärzt)
  organisationen: schwaerzen   # Kliniken, Praxen, Labore: schwaerzen | behalten
  unterschriften: schwaerzen   # handschriftliche Unterschriften und Stempel im Grußblock: schwaerzen | behalten
  codes: schwaerzen            # QR-, Data-Matrix- und Strichcodes samt lesbarer Nummer: schwaerzen | behalten
  aerzte: schwaerzen           # Namen von Ärztinnen und Ärzten (mit Titel oder Rolle): schwaerzen | behalten
  ersetzen: platzhalter         # platzhalter ([PERSON_4]) | ersatznamen (erfundene Namen, verstecken übersehene echte)
  seltene_erkrankungen: sehr_selten  # sehr_selten (<= 9 pro Million, Einzelfälle) | selten (<= 9 pro 100.000) | aus
  pruefung: voll               # voll: Ergebnis wird per OCR gegengeprüft und nachgeschwärzt | aus
  prozesse: 0                  # 0 = alle Kerne bis auf einen
"""

VORLAGE_BEGRIFFE = """\
# Begriffe, die immer geschwärzt werden (eine Zeile pro Begriff). Tippfehler und OCR-Fehler werden mitgefunden.
# Optional mit Kategorie davor, die bestimmt den Platzhalter:
#   Person: Dr. Erika Beispiel
#   Organisation: Praxis am Markt
#   Ort: Musterstadt
"""

VORLAGE_AUSNAHMEN = """\
# Wörter, die nie automatisch geschwärzt werden (z. B. falsch erkannte Fachbegriffe).
# Profil und begriffe.txt haben Vorrang.
"""


@dataclass
class Person:
    rolle: str
    name: str
    weitere_namen: list[str] = field(default_factory=list)
    geburtsdatum: str = ""
    adressen: list[str] = field(default_factory=list)
    telefon: list[str] = field(default_factory=list)
    email: list[str] = field(default_factory=list)
    kennnummern: list[str] = field(default_factory=list)


@dataclass
class Settings:
    workspace: Path
    persons: list[Person]
    options: dict
    user_terms: list[Term]
    exceptions: frozenset[str]

    def opt(self, key, default=None):
        v = self.options.get(key, default)
        mode = MODUS.get(self.options.get("modus") or "normal", {})
        if key in mode:  # der Modus gewinnt auch gegen Turbo (aggressiv gibt nie frei)
            return mode[key]
        if self.options.get("turbo") and key in TURBO:
            over = TURBO[key]
            return {**(v or {}), **over} if isinstance(over, dict) else over
        return default if v in (None, "") else v

    @property
    def eingang(self) -> Path:
        return self.workspace / EINGANG

    @property
    def ausgang(self) -> Path:
        return self.workspace / AUSGANG

    @property
    def intern(self) -> Path:
        return self.workspace / INTERN


# Turbo überlagert diese Einstellungen, solange er an ist, ohne sie zu ändern: alle Kerne, nur ein KI-Modell,
# Sprachmodell nur zum Gegenlesen (Sekunden statt Vollprüfung jeder Seite).
TURBO = {"prozesse": 0, "ki_zweitmodell": "", "sprachmodell": {"aktiv": False}, "gegenlesen": True}

# Modus: wie bereitwillig KI-Funde geschwärzt werden. Feste Regeln und eigene Begriffe gelten immer.
MODUS = {
    "zurueckhaltend": {"ki_vorschlag_schwelle": 0.5, "ki_schwelle": 0.7, "deid_schwelle": 0.3},
    "normal": {},
    "aggressiv": {"ki_vorschlag_schwelle": 0.15, "ki_schwelle": 0.35, "deid_schwelle": 0.003, "gegenlesen": False},
}

EXPERIMENTE = ("angriff", "seitenbild", "konsens", "entwurf", "unsicherheit", "fein_auslagern")

DEFAULTS = {
    "ocr": "auto", "ocr_sprache": "deu+eng", "ocr_dpi": 300, "ausgabe_dpi": 200, "tesseract_pfad": "",
    "ki_erkennung": True, "ki_modell": "urchade/gliner_multi_pii-v1", "ki_schwelle": 0.5,
    "ki_zweitmodell": "LukasKunhardt/german-clinical-deid-base",
    "ki_vorschlag_schwelle": 0.3,
    "sprachmodell": {"aktiv": False, "quelle": "tacita", "stufe": "auto", "auslagern": False, "adresse": "http://127.0.0.1:11434",
                     "modell": "qwen3:8b"}, "datumsangaben": "behalten",
    "organisationen": "schwaerzen", "unterschriften": "schwaerzen", "codes": "schwaerzen", "aerzte": "schwaerzen", "seltene_erkrankungen": "sehr_selten", "ersetzen": "platzhalter", "pruefung": "voll", "prozesse": 0,
    "gegenlesen": True, "turbo": False, "ki_gpu": True,
    "experimentell": {"aktiv": False, **{n: False for n in EXPERIMENTE}},
    # Was überhaupt geschwärzt wird. Eigene Begriffe (begriffe.txt) gelten immer.
    "schwaerzen": {"personen": True, "adressen": True, "kontakt": True, "nummern": True},
    "geburtsdatum": "ganz",  # ganz | tag (Monat und Jahr bleiben) | tag_monat (Jahr bleibt) | aus
    "telefon": "ganz",  # ganz | vorwahl (Vorwahl bleibt sichtbar)
    "modus": "normal", "deid_schwelle": 0.01,
}


def init_workspace(ws: Path) -> Path:
    ws.mkdir(parents=True, exist_ok=True)
    for d in (EINGANG, AUSGANG, INTERN):
        (ws / d).mkdir(exist_ok=True)
    files = {"einstellungen.yaml": VORLAGE_EINSTELLUNGEN, "begriffe.txt": VORLAGE_BEGRIFFE,
             "ausnahmen.txt": VORLAGE_AUSNAHMEN}
    for name, text in files.items():
        if not (ws / name).exists():
            (ws / name).write_bytes(text.encode("utf-8"))
    return ws


_LLM_IDS = [m["id"] for m in _LLM]


def _choice(*values):
    def check(v):
        if v not in values:
            raise ValueError(f"erlaubt: {', '.join(values)}")
        return v
    return check


def _bool(v):
    if not isinstance(v, bool):
        raise ValueError("erlaubt: true oder false")
    return v


def _int(lo, hi):
    def check(v):
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise ValueError(f"erlaubt: ganze Zahl von {lo} bis {hi}")
        return v
    return check


def _text(v):
    if not isinstance(v, str) or "\n" in v or len(v) > 200:
        raise ValueError("erlaubt: eine Textzeile")
    return v.strip()


def _local_url(v):
    from urllib.parse import urlparse

    from .netguard import is_local
    v = _text(v)
    if not is_local(urlparse(v).hostname or ""):
        raise ValueError("nur Adressen auf diesem Rechner oder im Heimnetz")
    return v


def _model_id(v):
    v = _text(v)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", v):
        raise ValueError("erwartet einen Modellnamen wie anbieter/modell")
    return v


# Was die App ändern darf. Personen und Begriffe haben eigene Wege.
OPTIONEN = {
    "ocr": _choice("auto", "immer"),
    "ki_erkennung": _bool,
    "ki_modell": _model_id,
    "ki_zweitmodell": lambda v: "" if v in ("", None) else _model_id(v),
    "ersetzen": _choice("platzhalter", "ersatznamen"),
    "datumsangaben": _choice("behalten", "schwaerzen"),
    "organisationen": _choice("schwaerzen", "behalten"),
    "unterschriften": _choice("schwaerzen", "behalten"),
    "codes": _choice("schwaerzen", "behalten"),
    "aerzte": _choice("schwaerzen", "behalten"),
    "seltene_erkrankungen": _choice("sehr_selten", "selten", "aus"),
    "pruefung": _choice("voll", "aus"),
    "gegenlesen": _bool,
    "turbo": _bool,
    "ki_gpu": _bool,
    "schwaerzen.personen": _bool,
    "schwaerzen.adressen": _bool,
    "schwaerzen.kontakt": _bool,
    "schwaerzen.nummern": _bool,
    "geburtsdatum": _choice("ganz", "tag", "tag_monat", "aus"),
    "telefon": _choice("ganz", "vorwahl"),
    "modus": _choice("zurueckhaltend", "normal", "aggressiv"),
    "prozesse": _int(0, 128),
    "sprachmodell.aktiv": _bool,
    "sprachmodell.quelle": _choice("tacita", "extern"),
    "sprachmodell.stufe": _choice("auto", *_LLM_IDS),
    "sprachmodell.auslagern": _bool,
    "experimentell.aktiv": _bool,
    **{f"experimentell.{n}": _bool for n in EXPERIMENTE},
    "sprachmodell.adresse": _local_url,
    "sprachmodell.modell": _text,
}


def _yaml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    return v if re.fullmatch(r"[\w.:/+-]+", v) else json.dumps(v, ensure_ascii=False)


def set_option(ws: Path, key: str, value) -> None:
    """Ändert genau eine Zeile in einstellungen.yaml, Kommentare und Personen bleiben unangetastet."""
    if key not in OPTIONEN:
        raise ValueError(f"Unbekannte Einstellung: {key}")
    try:
        value = OPTIONEN[key](value)
    except ValueError as e:
        raise ValueError(f"{key}: {e}") from None
    path = ws / "einstellungen.yaml"
    original = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    lines = original.splitlines()
    parts = key.split(".")
    indent, start, end = "", 0, len(lines)
    for depth, part in enumerate(["optionen", *parts[:-1]]):
        pat = re.compile(rf"^{indent}{re.escape(part)}:\s*(#.*)?$")
        found = next((i for i in range(start, end) if pat.match(lines[i])), None)
        child = indent + "  "
        if found is None:
            lines[end:end] = [f"{indent}{part}:"]
            found = end
            end += 1
        start = found + 1
        end = next((i for i in range(start, len(lines)) if lines[i].strip() and not lines[i].startswith(child)
                    and not lines[i].lstrip().startswith("#")), len(lines))
        indent = child
    pat = re.compile(rf"^({indent}{re.escape(parts[-1])}:\s*)([^#]*?)(\s*#.*)?$")
    new = _yaml_value(value)
    for i in range(start, end):
        m = pat.match(lines[i])
        if m:
            lines[i] = f"{m.group(1)}{new}{m.group(3) or ''}"
            break
    else:
        lines[end:end] = [f"{indent}{parts[-1]}: {new}"]
    text = "\n".join(lines) + "\n"
    yaml.safe_load(text)  # bricht ab, bevor eine kaputte Datei geschrieben wird
    path.write_text(text, encoding="utf-8")


def experiment(s: "Settings", name: str) -> bool:
    """Eine experimentelle Funktion wirkt nur mit Hauptschalter und eigenem Schalter."""
    e = s.opt("experimentell") or {}
    return bool(e.get("aktiv")) and bool(e.get(name))


def llm_wahl(s: "Settings") -> dict:
    """Was die Modellwahl außer der Hardware beeinflusst: Auslagern und feines Auslagern (experimentell)."""
    return {"auslagern": bool((s.opt("sprachmodell") or {}).get("auslagern")), "fein": experiment(s, "fein_auslagern")}


def options_flat(s: "Settings") -> dict:
    out = {}
    for key in OPTIONEN:
        if "." in key:
            head, tail = key.split(".", 1)
            out[key] = (s.opt(head) or {}).get(tail, DEFAULTS.get(head, {}).get(tail))
        else:
            out[key] = s.opt(key)
    return out


def append_line(path: Path, line: str) -> bool:
    """Hängt eine Zeile an begriffe.txt/ausnahmen.txt an, wenn sie (normalisiert) noch fehlt."""
    line = line.strip()
    if not line:
        return False
    existing = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    if plain(line) in {plain(x) for x in existing.splitlines() if not x.startswith("#")}:
        return False
    with path.open("a", encoding="utf-8") as f:
        f.write(("" if existing.endswith("\n") or not existing else "\n") + line + "\n")
    return True


def remove_line(path: Path, text: str, term: bool = False) -> bool:
    if not path.exists():
        return False
    key = plain(text)
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    keep = [ln for ln in lines if ln.startswith("#") or not ln.strip()
            or plain(parse_term_line(ln.strip()).text if term else ln) != key]
    path.write_text("\n".join(keep) + "\n", encoding="utf-8")
    return len(keep) != len(lines)


def _lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [ln.strip() for ln in path.read_text(encoding="utf-8-sig").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def parse_term_line(line: str) -> Term:
    head, sep, rest = line.partition(":")
    cat = head.strip().upper().replace("E-MAIL", "EMAIL").replace("KENNNUMMER", "KENNUMMER")
    if sep and cat in KATEGORIEN and rest.strip():
        return Term(rest.strip(), cat, "begriff", entity=f"begriff:{plain(rest)}")
    return Term(line, "BEGRIFF", "begriff", entity=f"begriff:{plain(line)}")


def builtin_exceptions() -> list[str]:
    text = resources.files("tacita").joinpath("data/medizin_ausnahmen.txt").read_text(encoding="utf-8")
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def load_settings(ws: Path) -> Settings:
    raw = yaml.safe_load((ws / "einstellungen.yaml").read_text(encoding="utf-8-sig")) or {}
    persons = []
    for p in raw.get("personen") or []:
        if not p or not p.get("name") or p.get("name") == "Vorname Nachname":
            continue
        persons.append(Person(
            rolle=re.sub(r"\W+", "_", str(p.get("rolle") or "PERSON").strip().upper()),
            name=str(p["name"]).strip(),
            weitere_namen=[str(x) for x in p.get("weitere_namen") or []],
            geburtsdatum=str(p.get("geburtsdatum") or "").strip(),
            adressen=[str(x) for x in p.get("adressen") or []],
            telefon=[str(x) for x in p.get("telefon") or []],
            email=[str(x) for x in p.get("email") or []],
            kennnummern=[str(x) for x in p.get("kennnummern") or []],
        ))
    options = dict(DEFAULTS)
    options.update(raw.get("optionen") or {})
    user_terms = [parse_term_line(ln) for ln in _lines(ws / "begriffe.txt")]
    exceptions = frozenset(plain(x) for x in _lines(ws / "ausnahmen.txt") + builtin_exceptions())
    return Settings(ws, persons, options, user_terms, exceptions)


_MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
           "November", "Dezember"]


def date_variants(value: str) -> list[str]:
    m = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{2,4})\s*", value) or None
    if not m:
        iso = re.fullmatch(r"\s*(\d{4})-(\d{2})-(\d{2})\s*", value)
        if not iso:
            return [value]
        y, mo, d = iso.groups()
    else:
        d, mo, y = m.groups()
    d, mo = int(d), int(mo)
    yyyy = y if len(y) == 4 else ("19" + y if int(y) > 30 else "20" + y)
    yy = yyyy[2:]
    out = {f"{d:02d}.{mo:02d}.{yyyy}", f"{d}.{mo}.{yyyy}", f"{d:02d}.{mo:02d}.{yy}", f"{d}.{mo}.{yy}",
           f"{yyyy}-{mo:02d}-{d:02d}", f"{d:02d}/{mo:02d}/{yyyy}", f"{d}. {_MONATE[mo - 1]} {yyyy}",
           f"{d:02d}. {_MONATE[mo - 1]} {yyyy}", f"{d}. {_MONATE[mo - 1][:3]}. {yyyy}"}
    return sorted(out)


def _name_variants(name: str) -> list[str]:
    parts = name.split()
    if len(parts) < 2:
        return [name]
    first, last = " ".join(parts[:-1]), parts[-1]
    initials = "-".join(p[0] + "." for p in parts[0].split("-"))
    out = [name, f"{last}, {first}", f"{initials} {last}", f"{parts[0][0]}. {last}", last]
    if len(plain(first)) >= 4:
        out.append(first)
    return out


def profile_terms(settings: Settings) -> list[Term]:
    terms: list[Term] = []
    for p in settings.persons:
        ent = f"profil:{p.rolle}"
        for n in [p.name, *p.weitere_namen]:
            for v in _name_variants(n):
                terms.append(Term(v, "PERSON", "profil", ent, p.rolle))
        if p.geburtsdatum:
            for v in date_variants(p.geburtsdatum):
                terms.append(Term(v, "GEBURTSDATUM", "profil", f"{ent}:geb", f"{p.rolle}_GEBURTSDATUM"))
        for a in p.adressen:
            for i, part in enumerate(x.strip() for x in a.split(",")):
                if not part:
                    continue
                terms.append(Term(part, "ADRESSE", "profil", f"{ent}:adr", f"{p.rolle}_ADRESSE"))
                street = re.sub(r"\s*\d+\s*[a-zA-Z]?$", "", part)
                if street != part and len(plain(street)) >= 5:
                    terms.append(Term(street, "ADRESSE", "profil", f"{ent}:adr", f"{p.rolle}_ADRESSE"))
                plz = re.match(r"(\d{5})\b", part)
                if plz:
                    terms.append(Term(plz.group(1), "ADRESSE", "profil", f"{ent}:adr", f"{p.rolle}_ADRESSE"))
        for t in p.telefon:
            terms.append(Term(t, "TELEFON", "profil", f"{ent}:tel", f"{p.rolle}_TELEFON"))
            digits = re.sub(r"\D", "", t)
            if digits.startswith("0") and not digits.startswith("00"):
                terms.append(Term("49" + digits[1:], "TELEFON", "profil", f"{ent}:tel", f"{p.rolle}_TELEFON"))
        for e in p.email:
            terms.append(Term(e, "EMAIL", "profil", f"{ent}:mail", f"{p.rolle}_EMAIL"))
        for k in p.kennnummern:
            terms.append(Term(k, "KENNUMMER", "profil", f"{ent}:id", f"{p.rolle}_KENNUMMER"))
    return terms

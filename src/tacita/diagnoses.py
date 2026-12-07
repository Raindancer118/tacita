"""Diagnosebegriffe aus der Alpha-ID-SE des BfArM (alphabetisches Verzeichnis zur ICD-10-GM, rund 89.000 gültige
Einträge, seltene Erkrankungen mit Orpha-Kennnummer).

Gängige Diagnosen verraten niemanden und bleiben stehen, auch wenn ein KI-Modell sie für einen Namen hält.
Begriffe mit Orpha-Kennnummer ergänzen die Erkennung seltener Erkrankungen (rare.py).

Die Datei wird unverändert mitgeliefert (Änderungsverbot, § 62 UrhG), Quellenangabe nach § 63 UrhG:
Die Erstellung erfolgt unter Verwendung der maschinenlesbaren Fassung des Bundesinstituts für Arzneimittel und
Medizinprodukte (BfArM). Für die in der Alpha-ID-SE enthaltenen Orpha-Kennnummern ist der Inhaber der
Nutzungsrechte das INSERM US14 (Institut national de la santé et de la recherche médicale), 96, rue Didot,
75014 Paris, Frankreich."""
from __future__ import annotations

import io
import re
import zipfile
from functools import lru_cache
from importlib import resources

from .textnorm import fold

DATEI = "data/alphaidse2027.zip"

# Einwort-Diagnosen wie "Krebs", "Brand" oder "Hunger" sind auch Nachnamen. Als Person gemeldet zählen sie nur,
# wenn das Wort selbst eindeutig medizinisch gebildet ist.
_MEDIZINISCHE_ENDUNG = re.compile(
    r"(?:itis|ose|osis|om|oma|ämie|emie|algie|pathie|plegie|trophie|tonie|urie|ie|ia|syndrom|krankheit|"
    r"erkrankung|insuffizienz|stenose|sklerose|karzinom|infarkt|fraktur|ödem|zele|ektasie|asthma|diabetes)$",
    re.I)


@lru_cache(maxsize=1)
def _rows() -> tuple[tuple[str, str], ...]:
    """(Orpha-Kennnummer oder "", Text) aller gültigen Einträge."""
    raw = resources.files("tacita").joinpath(DATEI).read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = next(n for n in z.namelist() if n.endswith(".txt") and "liesmich" not in n)
        text = z.read(name).decode("utf-8")
    out = []
    for line in text.splitlines():
        f = line.split("|")
        if len(f) == 8 and f[0] == "1" and f[7].strip():
            out.append((f[6].strip(), f[7].strip()))
    return tuple(out)


@lru_cache(maxsize=1)
def _common() -> frozenset[str]:
    from .tabellen import laden
    return laden("diagnosen", _build_common)


def _build_common() -> frozenset[str]:
    rare = {fold(t, False) for code, t in _rows() if code}
    return frozenset(k for code, t in _rows() if not code and (k := fold(t, False)) not in rare)


def orpha_terms() -> list[tuple[str, str]]:
    """(Orpha-Kennnummer, Text) für alle Begriffe, die das BfArM einer seltenen Erkrankung zuordnet."""
    return [(code, t) for code, t in _rows() if code]


def common_diagnosis(text: str, category: str) -> bool:
    """Ist der ganze Fund eine gängige Diagnose (ohne Orpha-Kennnummer)? Nur ganze Begriffe zählen, nie einzelne
    Wörter daraus, sonst blieben Patienten mit Namen wie Parkinson oder Wegener stehen."""
    cleaned = re.sub(r"^[^\wÄÖÜäöü]+|[^\wÄÖÜäöü]+$", "", text.strip())
    if not cleaned or fold(cleaned, False) not in _common():
        return False
    if len(cleaned.split()) == 1 and category == "PERSON":
        return bool(_MEDIZINISCHE_ENDUNG.search(cleaned)) and len(cleaned) >= 6
    return True


# Ortsnamen, die zufällig als eigenes Wort im Verzeichnis stehen (das Essen, Marburg-Virus mit Leerzeichen,
# Rocky-Mountain-Fleckfieber). Sie dürfen nie als medizinisches Wort gelten.
_ORTSNAMEN = frozenset({"essen", "marburg", "rocky", "colorado", "koeln", "berlin", "lyme", "norwalk"})


@lru_cache(maxsize=1)
def vocabulary() -> frozenset[str]:
    """Alle Wörter (ab 4 Zeichen) aus den Diagnosetexten, an Leerzeichen geteilt: Körperteile, Befunde,
    Lagebezeichnungen. Bindestrich-Wörter bleiben ganz, sonst kämen Ortsnamen aus Eponymen hinein."""
    from .tabellen import laden
    return laden("vokabular", _build_vocabulary)


def _build_vocabulary() -> frozenset[str]:
    out = set()
    for _code, text in _rows():
        for t in text.split():
            t = t.strip(".,;:()[]\"'")
            if len(t) >= 4:
                out.add(fold(t, False))
    return frozenset(out - _ORTSNAMEN)


def medical_word(word: str) -> bool:
    return fold(word.strip(".,;:()[]\"'"), False) in vocabulary()

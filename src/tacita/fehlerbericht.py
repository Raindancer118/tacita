"""Bereinigte Fehlerberichte für den Fehlerdienst fraw.

Die Engine hat eine Netzsperre und sendet selbst nichts: Sie hängt den Bericht an ihr Fehlerereignis, die App schickt
ihn (wenn erlaubt) an fraw. Im Bericht stehen nur Fehlerart, Programmschritt, eine Meldung ohne Pfade, Zitate oder
Adressen und der Stapel als Datei:Zeile Funktion. Dateinamen tragen oft Patientennamen, deshalb fallen sie weg.
"""
from __future__ import annotations

import re
import traceback
from pathlib import PurePath

from .document import UnreadablePage, fehlertext

_QUOTED = re.compile(r"»[^«]*«|«[^»]*»|„[^“”]*[“”]|'[^']*'|\"[^\"]*\"")
# Pfade dürfen Leerzeichen enthalten (»C:\Users\Hans Müller\…«), deshalb bis zum Zeilenende oder einem Trenner.
# Lieber zu viel entfernen als einen Namen durchlassen. »1/2« ist kein Pfad.
_PATH = re.compile(r"(?:\b[A-Za-z]:[\\/]|\\\\|(?<![\w.])/(?=[\w~.]))[^\n,;\"'»«()\[\]]*?(?=$|[\n,;\"'»«()\[\]]|:\s)",
                   re.M)
_MAIL = re.compile(r"\S+@\S+")
_FILE = re.compile(r"\b[\w.-]+\.(?:pdf|png|jpe?g|tiff?|bmp|gif|webp|txt|yaml|json)\b", re.I)


def sauber(text: str) -> str:
    for pattern in (_QUOTED, _MAIL, _PATH, _FILE):
        text = pattern.sub("…", text)
    return text[:2000]


def _frame(f: traceback.FrameSummary) -> str:
    parts = PurePath(f.filename.replace("\\", "/")).parts
    # Nur ab dem Paket (tacita/…, pymupdf/…), nie Benutzer- oder Installationspfade
    for anchor in ("site-packages", "src"):
        if anchor in parts:
            parts = parts[parts.index(anchor) + 1:]
            break
    else:
        parts = parts[-1:]
    return f"{'/'.join(parts)}:{f.lineno} {f.name}"[:300]


def bericht(e: BaseException, stage: str, component: str = "engine") -> dict:
    kind = type(e).__name__
    frames = traceback.extract_tb(e.__traceback__) if e.__traceback__ else []
    return {"component": component, "stage": stage, "kind": kind,
            "fingerprint": f"{component}.{stage}.{kind}"[:200],
            # Uniqua-Schweregrade: eine unlesbare Seite ist erklärbar, alles Unerwartete ein Defekt in Tacita
            "severity": "WARNUNG" if isinstance(e, UnreadablePage) else "SCHWER",
            "message": sauber(fehlertext(e)),
            "trace": [_frame(f) for f in frames][-64:]}

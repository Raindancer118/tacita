"""Berechnete Tabellen (seltene Erkrankungen, Diagnosen) als Datei im Benutzerordner. Jeder Worker-Prozess baute
sie sonst bei jedem Start neu, etwa 3 s Rechenzeit je Prozess. Der Schlüssel im Dateinamen hängt an Code und Daten,
aus denen die Tabellen entstehen: nach einem Update passt keine alte Datei mehr.

Pickle, weil die Tabellen Python-Objekte sind. Der Ordner liegt neben den Sprachmodellen im lokalen Benutzerprofil,
nie im Tacita-Ordner, der in einer Cloud liegen könnte."""
from __future__ import annotations

import hashlib
import os
import pickle
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from typing import Callable, TypeVar

T = TypeVar("T")

_CODE = ("rare.py", "diagnoses.py", "textnorm.py", "config.py", "tabellen.py")


def ordner() -> Path:
    if env := os.environ.get("TACITA_TABELLEN"):
        return Path(env)
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Tacita" / "tabellen"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "tacita" / "tabellen"


def quellen() -> list[Path]:
    pkg = Path(__file__).parent
    return [pkg / n for n in _CODE] + sorted(p for p in (pkg / "data").iterdir() if p.is_file())


@lru_cache(maxsize=1)
def schluessel() -> str:
    h = hashlib.sha256()
    for p in quellen():
        h.update(p.name.encode())
        h.update(p.read_bytes())
    for dist in ("wordfreq",):  # häufige Wörter fließen in die Tabelle seltener Erkrankungen ein
        try:
            h.update(f"{dist}={metadata.version(dist)}".encode())
        except metadata.PackageNotFoundError:
            pass
    return h.hexdigest()[:16]


def laden(name: str, bauen: Callable[[], T]) -> T:
    """Die Tabelle name aus der Datei, sonst bauen und ablegen. Ohne beschreibbaren Ordner wird nur gebaut."""
    key = schluessel()
    path = ordner() / f"{name}-{key}.pickle"
    try:
        return pickle.loads(path.read_bytes())
    except FileNotFoundError:
        pass
    except Exception:  # noqa: BLE001 - halb geschrieben oder beschädigt: neu bauen
        pass
    obj = bauen()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.part")
        tmp.write_bytes(pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL))
        os.replace(tmp, path)  # mehrere Worker bauen gleichzeitig: jeder schreibt ganz oder gar nicht
        for old in path.parent.glob(f"{name}-*.pickle"):
            if old != path:
                old.unlink(missing_ok=True)
    except OSError:
        pass
    return obj

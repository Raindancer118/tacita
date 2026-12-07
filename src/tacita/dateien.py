"""Zwischendateien schreiben und lesen, ohne dass ein Absturz oder Windows sie kaputt hinterlässt."""
import json
import os
import time
from pathlib import Path


def write_atomic(path: Path, data: str | bytes) -> None:
    """Erst in eine eigene Nachbardatei, dann umbenennen: wer liest, sieht nie eine halbe Datei.
    Unter Windows halten Virenscanner und Indexdienst frische Dateien kurz fest, daher einige Versuche."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")  # eigener Name je Prozess, Worker laufen parallel
    if isinstance(data, str):
        tmp.write_text(data, encoding="utf-8")
    else:
        tmp.write_bytes(data)
    try:
        for attempt in range(8):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.05 * 2 ** attempt)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path: Path, data) -> None:
    write_atomic(path, json.dumps(data, ensure_ascii=False))


def read_json(path: Path):
    """None, wenn die Datei fehlt oder kaputt ist. Ein Zwischenstand wird dann einfach neu berechnet."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

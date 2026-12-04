"""Was die Engine gerade tut, für die Zeile am Spinner in der App.

Jeder Arbeitsschritt meldet mit melde(), woran er arbeitet. In Worker-Prozessen geht das über eine Queue an den
Hauptprozess, dort fasst Sammler die letzte Meldung je Prozess zusammen und sendet sie als Ereignis "activity".
Gemeldet wird nur, was tatsächlich gerade läuft: ein hängender Schritt bleibt stehen, die App zeigt dazu die Uhr.
"""
from __future__ import annotations

import contextlib
import os
import queue
import threading
import time
from typing import Callable

_sink: Callable[[tuple[int, str]], None] | None = None
_dokument = ""
_aktuell = ""


def verbinde(sink: Callable[[tuple[int, str]], None] | None) -> None:
    """Ziel der Meldungen in diesem Prozess setzen (Queue.put im Worker, Sammler.put im Hauptprozess)."""
    global _sink
    _sink = sink


def dokument(name: str) -> None:
    """Dokument, an dem dieser Prozess gerade arbeitet. Folgende Meldungen nennen es mit."""
    global _dokument
    _dokument = name


def melde(text: str) -> None:
    global _aktuell
    _aktuell = text
    if _sink is None:
        return
    full = f"{text} · {_dokument}" if text and _dokument else text
    try:
        _sink((os.getpid(), full))
    except Exception:  # Anzeige darf die Arbeit nie stören
        pass


@contextlib.contextmanager
def schritt(text: str):
    """Teilschritt melden und danach wieder die vorige Meldung zeigen, die dann wieder stimmt."""
    vorher = _aktuell
    melde(text)
    try:
        yield
    finally:
        melde(vorher)


def fertig() -> None:
    """Dieser Prozess ist mit seinem Dokument durch."""
    dokument("")
    melde("")


class Sammler:
    """Sammelt die Meldungen aller Prozesse und sendet höchstens alle `takt` Sekunden ein Ereignis."""

    def __init__(self, emit: Callable[[dict], None], takt: float = 0.25):
        self._emit = emit
        self._takt = takt
        self._lock = threading.Lock()
        self._aktiv: dict[int, tuple[float, str]] = {}
        self._gesendet: str | None = None
        self._zuletzt = 0.0
        self.queue = None  # wird von pipeline._map für Worker-Prozesse gesetzt
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def put(self, item: tuple[int, str]) -> None:
        pid, text = item
        with self._lock:
            if text:
                self._aktiv[pid] = (time.monotonic(), text)
            else:
                self._aktiv.pop(pid, None)
        self._senden()

    def _text(self) -> str:
        with self._lock:
            if not self._aktiv:
                return ""
            neueste = max(self._aktiv.values())[1]
            weitere = len(self._aktiv) - 1
        if weitere:
            neueste += f" (dazu {weitere} {'weiteres Dokument' if weitere == 1 else 'weitere Dokumente'} parallel)"
        return neueste

    def _senden(self, sofort: bool = False) -> None:
        jetzt = time.monotonic()
        if not sofort and jetzt - self._zuletzt < self._takt:
            return
        text = self._text()
        if text != self._gesendet:
            self._gesendet = text
            self._zuletzt = jetzt
            self._emit({"event": "activity", "text": text})

    def lies(self, q) -> None:
        """Queue der Worker-Prozesse im Hintergrund leeren."""
        self.queue = q

        def loop():
            while not self._stop.is_set():
                try:
                    self.put(q.get(timeout=0.1))
                except queue.Empty:
                    self._senden()  # Gedrosseltes nachreichen
                except (EOFError, OSError):
                    return
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def vergiss_worker(self) -> None:
        """Nach einem Pool: Meldungen beendeter Worker-Prozesse verwerfen."""
        me = os.getpid()
        with self._lock:
            self._aktiv = {k: v for k, v in self._aktiv.items() if k == me}
        self._senden(sofort=True)

    def schluss(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(1)
        with self._lock:
            self._aktiv.clear()
        self._senden(sofort=True)

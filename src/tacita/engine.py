"""Engine für den Rust-Client: JSON-Zeilen über stdin (Befehle) und stdout (Ereignisse). Kein Netzwerk.

    python -m tacita.engine <arbeitsordner>

Befehle: start, stop, state, inbox(limit), thumbs(docs), doc_detail(doc), set_manual(doc, frei, hinzu, geprueft, apply), add_term(text, category), remove_term(text), add_exception(text),
remove_exception(text), answer(text, category, decision=schwaerzen|behalten), set_option(key, value), hardware, apply_profile(name), download_model(model), install_llm(model), install_ki_gpu, remove_ki_gpu,
remove_llm(model), quit
Ereignisse: ready, phase, progress, detail, focus, inbox, thumbs, doc_detail, manual_saved, manual_applied, preview, doc_done, done, stopped, state, hardware, download, error
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from . import __version__
from .detect import fachwoerter
from .config import (append_line, init_workspace, llm_wahl, load_settings, options_flat, parse_term_line, remove_line,
                     set_option)
from . import llm_runtime
from .hardware import KI_MODELLE, KI_STUFEN, ZWEITMODELL, detect, installed_models, suggest
from .report import read_suggestions
from .textnorm import plain


def after_llm_install(ws: Path, stufe: str) -> None:
    """Wer ein Sprachmodell herunterlädt, will damit arbeiten: genau dieses einstellen und einschalten. Ist es das,
    was »Automatisch wählen« ohnehin nimmt, bleibt es automatisch."""
    from .config import load_settings
    settings = load_settings(ws)
    current = (settings.opt("sprachmodell") or {}).get("stufe") or "auto"
    set_option(ws, "sprachmodell.quelle", "tacita")
    if not (current == "auto" and llm_runtime.aufgeloest("auto", **llm_wahl(settings)) == stufe):
        set_option(ws, "sprachmodell.stufe", stufe)
    set_option(ws, "sprachmodell.aktiv", True)


def zusatz(settings, hw) -> dict:
    """Was die experimentellen Funktionen für das gewählte Sprachmodell nachladen müssten."""
    wahl = llm_wahl(settings)
    modell = llm_runtime.aufgeloest((settings.opt("sprachmodell") or {}).get("stufe"), hw, **wahl)

    def datei(key):
        if not key:
            return None
        if key in llm_runtime.ZUSATZ:
            return {"key": key, "gb": round(llm_runtime.ZUSATZ[key]["size"] / 1e9, 1),
                    "da": llm_runtime.zusatz_da(key)}
        return {"key": key, "gb": round(llm_runtime._BY_ID[key]["size"] / 1e9, 1), "da": llm_runtime.installiert(key)}
    zweites = llm_runtime.zweites_modell(hw, modell, **wahl)
    m2 = llm_runtime._BY_ID.get(zweites)
    return {"modell": modell, "sehen": datei(llm_runtime.SEHEN_FUER.get(modell)),
            "entwurf": datei(llm_runtime.ENTWURF_FUER.get(modell)),
            "zweites": m2 and {"id": m2["id"], "name": m2["name"], "gb": round(m2["size"] / 1e9, 1),
                               "installiert": llm_runtime.installiert(m2["id"])}}


def _size_mb(model_id: str) -> int:
    return next((m["size_mb"] for m in KI_MODELLE + [ZWEITMODELL] if m["id"] == model_id), 0)


def ki_stufen(installed: set[str]) -> list[dict]:
    """KI-Stufen mit dem, was davon fehlt, und dessen Größe: die App schreibt das auf den Knopf."""
    out = []
    for st in KI_STUFEN:
        fehlt = [m for m in st["modelle"] if m not in installed]
        out.append({**st, "installed": not fehlt, "fehlt": fehlt, "fehlt_mb": sum(_size_mb(m) for m in fehlt),
                    "size_mb": sum(_size_mb(m) for m in st["modelle"])})
    return out


class Engine:
    def __init__(self, ws: Path, out):
        self.ws = ws
        self.out = out
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.worker: threading.Thread | None = None
        self.applying = 0  # eingereihte Speichervorgänge aus dem Editor
        self.apply_lock = threading.Lock()  # nacheinander rendern
        self.apply_done = threading.Condition()
        self.ending = False
        self.suggestion: dict | None = None
        self.inbox_limit = 48
        self.quitting = False

    def emit(self, ev: dict):
        if ev.get("event") in ("done", "stopped"):
            self.ending = True  # der Lauf-Thread ist gleich zu Ende
        with self.lock:
            self.out.write(json.dumps(ev, ensure_ascii=False) + "\n")
            self.out.flush()

    def vorwaermen(self):
        """Wer die App öffnet, will schwärzen: KI-Modelle schon jetzt laden, im Hintergrund."""
        if not self.running:  # ein laufender Lauf lädt selbst, danach wärmt _run nach
            threading.Thread(target=self._vorladen, daemon=True, name="vorwaermen").start()

    def _vorladen(self):
        if self.quitting:
            return
        try:
            from . import pipeline
            s = load_settings(self.ws)
            pipeline.vorladen(s)
            if pipeline.WARM_HALTEN:
                pipeline.pool_vorwaermen(s)
        except Exception:
            traceback.print_exc()  # nur ein Vorgriff: der Lauf lädt notfalls selbst und meldet Fehler

    @property
    def running(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def handle(self, cmd: dict):
        name = cmd.get("cmd")
        if name == "start":
            if self.running and self.ending:
                self.worker.join(5)  # ein Lauf, der gerade »done« gemeldet hat, endet in Millisekunden
            if self.running:
                return self.emit({"event": "error", "message": "Läuft bereits"})
            with self.apply_done:  # alle eingereihten Speichervorgänge aus dem Editor erst fertig werden lassen
                self.apply_done.wait_for(lambda: self.applying == 0, timeout=120)
            self.cancel.clear()
            self.ending = False
            self.worker = threading.Thread(target=self._run, daemon=True)
            self.worker.start()
        elif name == "stop":
            self.cancel.set()
        elif name == "state":
            self.emit(self.state())
        elif name == "add_term":
            text = str(cmd.get("text", "")).strip()
            cat = str(cmd.get("category") or "").strip()
            if text:
                line = f"{cat.capitalize()}: {text}" if cat else text
                parse_term_line(line)
                append_line(self.ws / "begriffe.txt", line)
            self.emit(self.state())
        elif name == "remove_term":
            remove_line(self.ws / "begriffe.txt", str(cmd.get("text", "")), term=True)
            self.emit(self.state())
        elif name == "add_exception":
            append_line(self.ws / "ausnahmen.txt", str(cmd.get("text", "")).strip())
            self.emit(self.state())
        elif name == "remove_exception":
            remove_line(self.ws / "ausnahmen.txt", str(cmd.get("text", "")))
            self.emit(self.state())
        elif name == "answer":
            text, cat = str(cmd.get("text", "")).strip(), str(cmd.get("category", "")).strip()
            if cmd.get("decision") == "schwaerzen":
                append_line(self.ws / "begriffe.txt", f"{cat.capitalize()}: {text}" if cat else text)
            elif cmd.get("decision") == "behalten":
                append_line(self.ws / "ausnahmen.txt", text)
            else:
                return self.emit({"event": "error", "message": "decision muss schwaerzen oder behalten sein"})
            self.emit(self.state())
        elif name == "set_option":
            set_option(self.ws, str(cmd.get("key", "")), cmd.get("value"))
            self.emit(self.state())
            self.vorwaermen()
            if str(cmd.get("key")).startswith(("sprachmodell.auslagern", "experimentell.")):  # Liste ändert sich
                threading.Thread(target=self._hardware, daemon=True).start()
        elif name == "hardware":
            threading.Thread(target=self._hardware, daemon=True).start()
        elif name == "apply_profile":
            profile = next((x for x in (self.suggestion or {}).get("profiles", []) if x["name"] == cmd.get("name")),
                           None)
            if profile is None:
                return self.emit({"event": "error", "message": "Profil unbekannt, zuerst Hardware erkennen"})
            for key, value in profile["options"].items():
                set_option(self.ws, key, value)
            self.emit(self.state())
        elif name == "download_model":
            model = str(cmd.get("model", ""))
            if model not in {m["id"] for m in KI_MODELLE} | {ZWEITMODELL["id"]}:
                return self.emit({"event": "error", "message": f"Unbekanntes Modell: {model}"})
            threading.Thread(target=self._download, args=(model,), daemon=True).start()
        elif name == "install_llm":
            stufe = str(cmd.get("model", ""))
            if stufe in llm_runtime.ZUSATZ:  # Zusatzdatei (Bild-Projektor, Entwurfsmodell): Wahl bleibt
                return threading.Thread(target=self._install_llm, args=(stufe,), kwargs={"waehlen": False},
                                        daemon=True).start()
            if stufe not in {m["id"] for m in llm_runtime.MODELLE}:
                return self.emit({"event": "error", "message": f"Unbekanntes Sprachmodell: {stufe}"})
            threading.Thread(target=self._install_llm, args=(stufe,), daemon=True).start()
        elif name in ("install_ki_gpu", "remove_ki_gpu"):
            threading.Thread(target=self._install_ki_gpu, args=(name == "remove_ki_gpu",), daemon=True).start()
        elif name == "remove_llm":
            llm_runtime.entfernen(str(cmd.get("model", "")))
            threading.Thread(target=self._hardware, daemon=True).start()
        elif name == "doc_detail":
            from .bearbeiten import detail
            rel = str(cmd.get("doc", ""))
            threading.Thread(target=lambda: self.emit(detail(load_settings(self.ws), rel)), daemon=True).start()
        elif name == "set_manual":
            from .bearbeiten import save
            if self.running:
                return self.emit({"event": "error", "message": "Während eines Laufs kann nicht bearbeitet werden"})
            rel = str(cmd.get("doc", ""))
            save(load_settings(self.ws), rel,
                 {"frei": cmd.get("frei", []), "hinzu": cmd.get("hinzu", []), "geprueft": bool(cmd.get("geprueft"))})
            self.emit({"event": "manual_saved", "doc": rel})
            if cmd.get("apply"):
                with self.apply_done:
                    self.applying += 1
                threading.Thread(target=self._apply, args=(rel,), daemon=True).start()
        elif name == "thumbs":
            docs = [str(d) for d in (cmd.get("docs") or [])][:200]
            threading.Thread(target=self._thumbs, args=(docs,), daemon=True).start()
        elif name == "inbox":
            limit = max(1, min(int(cmd.get("limit") or 48), 200))
            self.inbox_limit = limit
            threading.Thread(target=self._inbox, args=(limit,), daemon=True).start()
        elif name == "debug_print":
            print("Bibliothek schreibt ungefragt auf stdout")
        else:
            self.emit({"event": "error", "message": f"Unbekannter Befehl: {name}"})

    def _inbox(self, limit: int):
        from .live import inbox_thumbnails
        from .pipeline import SUPPORTED
        s = load_settings(self.ws)
        try:
            self.emit(inbox_thumbnails(s.eingang, s.intern / "miniaturen", set(SUPPORTED), limit))
        except Exception as e:
            self.emit({"event": "error", "message": f"Miniaturen: {e}"})

    def inbox_signature(self) -> list | None:
        try:
            eingang = load_settings(self.ws).eingang
            return sorted((str(p), st.st_size, st.st_mtime_ns) for p in eingang.rglob("*")
                          if p.is_file() and (st := p.stat())) if eingang.exists() else []
        except OSError:
            return None  # Datei wurde gerade verschoben, nächster Durchgang

    def watch_inbox(self, last: list | None, interval: float = 1.5, stop: threading.Event | None = None):
        """Beobachtet den Eingang. Ändert sich etwas (neu, gelöscht, geändert), bekommt die App sofort neuen
        Stand und neue Miniaturen. Während eines Laufs wird gewartet, der Lauf liest den Eingang ohnehin.
        last ist der Stand beim Start, vor »ready« aufgenommen, damit keine frühe Änderung verloren geht."""
        stop = stop or threading.Event()
        while not stop.wait(interval):
            sig = self.inbox_signature()
            if sig is None or self.running:
                continue
            if sig != last:
                self.emit(self.state())
                self._inbox(self.inbox_limit)
            last = sig

    def _hardware(self):
        settings = load_settings(self.ws)
        url = (settings.opt("sprachmodell") or {}).get("adresse", "http://127.0.0.1:11434")
        wahl = llm_wahl(settings)
        hw = detect(url)
        self.suggestion = suggest(hw)
        installed = installed_models()
        self.emit({"event": "hardware", **self.suggestion,
                   "ki_modelle": [{**m, "installed": m["id"] in installed} for m in KI_MODELLE],
                   "ki_stufen": ki_stufen(installed),
                   "sprachstufen": llm_runtime.stufen(hw, **wahl),
                   "sprach_empfehlung": llm_runtime.empfehlung(hw, **wahl),
                   "zusatz": zusatz(settings, hw),
                   "ki_gpu": self._ki_gpu(hw)})

    def _ki_gpu(self, hw) -> dict:
        from .beschleunigung import ki_device, status
        nvidia = any("nvidia" in g["name"].lower() for g in hw.gpus)
        info = status() if nvidia else {"paket": False, "karte": False}
        geraet = ki_device(load_settings(self.ws)) if info.get("karte") else "cpu"
        return {**info, "nvidia": nvidia, "geraet": geraet}

    def _install_ki_gpu(self, remove: bool):
        """CUDA-Fassung von torch nachinstallieren (oder zurück zur Prozessor-Fassung). Eigener Prozess."""
        self.emit({"event": "download", "model": "ki_gpu", "status": "läuft"})
        env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.Popen([sys.executable, "-m", "tacita.beschleunigung", "remove" if remove else "install"],
                                env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=flags)
        error = ""
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "was" in msg:
                self.emit({"event": "download", "model": "ki_gpu", "status": "läuft", "was": msg["was"]})
            error = msg.get("fehler", error)
        ok = proc.wait() == 0
        # torch ist im laufenden Prozess womöglich schon geladen: die App startet die Engine danach neu
        self.emit({"event": "download", "model": "ki_gpu", "status": "fertig" if ok else "fehler", "message": error})

    def laufzeit_pruefen(self) -> threading.Thread | None:
        """Nach einem Update mit neuer llama.cpp-Version: Modelle liegen da, die Laufzeit fehlt. Selbst nachholen,
        sonst gälte das Sprachmodell als nicht heruntergeladen und liefe einfach nicht mit."""
        if not llm_runtime.laufzeit_fehlt():
            return None
        model = next(m["id"] for m in llm_runtime.MODELLE if llm_runtime._modell_da(m["id"]))
        t = threading.Thread(target=self._install_llm, args=(model,), kwargs={"waehlen": False}, daemon=True)
        t.start()
        return t

    def _install_llm(self, stufe: str, waehlen: bool = True):
        """Eigener Prozess ohne Netzsperre, lädt nur Laufzeit und Modell (mit Prüfsumme)."""
        self.emit({"event": "download", "model": stufe, "status": "läuft"})
        env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.Popen([sys.executable, "-m", "tacita.llm_runtime", stufe], env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)
        error = ""
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "erledigt" in msg:
                self.emit({"event": "download", "model": stufe, "status": "läuft", "was": msg["was"],
                           "erledigt": msg["erledigt"], "gesamt": msg["gesamt"]})
            error = msg.get("fehler", error)
        ok = proc.wait() == 0
        if ok and waehlen:
            after_llm_install(self.ws, stufe)
            self.emit(self.state())
        self.emit({"event": "download", "model": stufe, "status": "fertig" if ok else "fehler", "message": error})
        self._hardware()

    def _download(self, model: str):
        """Einziger Weg ins Internet: eigener Prozess ohne Netzsperre, lädt nur das Modell."""
        self.emit({"event": "download", "model": model, "status": "läuft"})
        env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run([sys.executable, "-m", "tacita.cli", "modell-laden", "--modell", model],
                              env=env, capture_output=True, text=True, creationflags=flags)
        ok = proc.returncode == 0
        self.emit({"event": "download", "model": model, "status": "fertig" if ok else "fehler",
                   "message": "" if ok else (proc.stderr or proc.stdout)[-500:]})
        if ok:
            self._hardware()

    def _apply(self, rel: str):
        """Speichern im Editor: nur dieses Dokument neu schwärzen. Geht das nicht, startet ein voller Lauf."""
        from .pipeline import apply_manual
        full_run = False
        try:
            with self.apply_lock:  # nacheinander, »Fertig, weiter« kann schneller klicken als gerendert wird
                res = apply_manual(self.ws, rel, self.emit)
            if res is None:
                full_run = True
            else:
                self.emit({"event": "manual_applied", "doc": rel, "status": res.status, "reasons": res.reasons,
                           "out": res.out_relpath})
                self.emit(self.state())
        except Exception as e:
            traceback.print_exc()
            from .document import fehlertext
            self.emit({"event": "error", "message": f"Speichern: {fehlertext(e)}"})
        finally:
            with self.apply_done:
                self.applying -= 1
                self.apply_done.notify_all()
        if full_run:  # erst nach dem Abmelden, sonst wartet der Lauf auf dieses Speichern selbst
            self.handle({"cmd": "start"})

    def _thumbs(self, docs: list[str]):
        from .live import doc_thumbnails
        try:
            self.emit(doc_thumbnails(load_settings(self.ws), docs))
        except Exception as e:
            self.emit({"event": "error", "message": f"Miniaturen: {e}"})

    def _run(self):
        from .pipeline import Cancelled, run
        try:
            run(self.ws, on_event=self.emit, cancel=self.cancel)
        except Cancelled:
            self.emit({"event": "stopped"})
        except Exception as e:
            traceback.print_exc()
            from .document import fehlertext
            from .fehlerbericht import bericht
            self.emit({"event": "error", "message": fehlertext(e), "bericht": bericht(e, "lauf")})
        finally:
            self._vorladen()  # der Lauf hat die Modelle verbraucht (Grafikspeicher fürs Sprachmodell)

    def state(self) -> dict:
        s = load_settings(self.ws)
        answered = {plain(t.text) for t in s.user_terms} | set(s.exceptions)
        suggestions = []
        for r in read_suggestions(self.ws):
            suggestions.append({"text": r["text"], "category": r["kategorie"], "status": r["status"],
                                "docs": int(r["dokumente"] or 0), "confidence": float(r["sicherheit"] or 0),
                                "doc": r.get("dokument", ""), "context": r.get("kontext", ""),
                                "answered": plain(r["text"]) in answered})
        installed = installed_models()
        wanted = [s.opt("ki_modell"), s.opt("ki_zweitmodell")] if s.opt("ki_erkennung") else []
        missing = [m for m in wanted if m and m not in installed]
        documents = []
        report = self.ws / "bericht.csv"
        if report.exists():
            with report.open(encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    documents.append({"doc": r["datei"], "out": r["ausgabe"], "status": r["status"],
                                      "reasons": [x for x in r["gruende"].split(" | ") if x],
                                      "hints": [x for x in r["hinweise"].split(" | ") if x]})
        user_exceptions = [ln.strip() for ln in (self.ws / "ausnahmen.txt").read_text(encoding="utf-8-sig")
                           .splitlines() if ln.strip() and not ln.startswith("#")] \
            if (self.ws / "ausnahmen.txt").exists() else []
        return {
            "event": "state", "workspace": str(self.ws), "running": self.running,
            "inbox": sum(1 for p in s.eingang.rglob("*") if p.is_file()) if s.eingang.exists() else 0,
            "persons": [p.rolle for p in s.persons],
            "terms": [{"text": t.text, "category": t.category} for t in s.user_terms],
            "exceptions": user_exceptions,
            "suggestions": suggestions,
            "questions": [q for q in suggestions if q["status"] == "vorschlag" and not q["answered"]],
            "documents": documents,
            "options": options_flat(s),
            "fachwoerter": fachwoerter(),
            # Für die Ersteinrichtung in der App: ist das eingestellte KI-Modell schon auf dem Rechner?
            "ki_ready": not missing,
            "ki_missing": missing,
            "ki_missing_mb": sum(_size_mb(m) for m in missing),
        }


def _detach_std_handles():
    """Windows: Arbeitsprozesse erben die Standard-Handles der Engine. Ist das die stdin-Pipe, auf der ein Thread
    blockierend liest, hängt der Kindprozess schon beim Start (Windows serialisiert synchrone Zugriffe auf
    dieselbe Pipe). Die Engine liest weiter über ihren Dateideskriptor, nur die Prozess-Handles zeigen woanders hin."""
    if os.name != "nt":
        return
    import ctypes
    import msvcrt
    kernel32 = ctypes.windll.kernel32
    nul = open(os.devnull, "rb")  # bleibt offen, solange die Engine läuft
    _detach_std_handles.keep = nul
    kernel32.SetStdHandle(-10, msvcrt.get_osfhandle(nul.fileno()))  # STD_INPUT_HANDLE
    kernel32.SetStdHandle(-11, msvcrt.get_osfhandle(sys.stderr.fileno()))  # STD_OUTPUT_HANDLE


def _split_lines(chunks):
    """Bytes-Stücke zu UTF-8-Zeilen. Die App schickt rohes UTF-8, egal welche Codepage Windows eingestellt hat."""
    buf = b""
    for chunk in chunks:
        buf += chunk
        *lines, buf = buf.split(b"\n")
        for line in lines:
            yield line.decode("utf-8", "replace") + "\n"
    if buf:
        yield buf.decode("utf-8", "replace")


def _peek_chunks(fd: int):
    """Windows: nur lesen, was schon in der Pipe liegt. Ein blockierendes ReadFile auf der stdin-Pipe sperrt das
    Pipe-Objekt, dann hängt in anderen Threads das Laden von DLLs, deren C-Laufzeit beim Start die
    Standard-Handles abfragt (numpy/OpenBLAS beim Laden des KI-Modells, in der Win11-VM endlos)."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    peek = ctypes.windll.kernel32.PeekNamedPipe
    peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                     ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    handle, avail = wintypes.HANDLE(msvcrt.get_osfhandle(fd)), wintypes.DWORD()
    while peek(handle, None, 0, None, ctypes.byref(avail), None):  # scheitert, wenn die App die Pipe schließt
        if avail.value:
            yield os.read(fd, avail.value)
        else:
            time.sleep(0.02)


def _stdin_lines():
    fd = sys.stdin.fileno()
    if os.name == "nt":
        import ctypes
        import msvcrt
        if ctypes.windll.kernel32.GetFileType(msvcrt.get_osfhandle(fd)) == 3:  # FILE_TYPE_PIPE
            yield from _split_lines(_peek_chunks(fd))
            return
    yield from _split_lines(iter(lambda: os.read(fd, 65536), b""))


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    ws = Path(argv[0] if argv else os.environ.get("TACITA_ORDNER", ".")).resolve()
    # Das Protokoll bekommt einen eigenen Kanal. Alles, was Bibliotheken auf stdout schreiben, geht nach stderr.
    proto = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr
    _detach_std_handles()
    if os.environ.get("TACITA_HANG_DUMP"):
        import faulthandler  # Diagnose: alle Thread-Stacks regelmäßig nach stderr
        faulthandler.dump_traceback_later(int(os.environ["TACITA_HANG_DUMP"]), repeat=True, file=sys.stderr)
    if not (ws / "einstellungen.yaml").exists():
        init_workspace(ws)
    engine = Engine(ws, proto)
    threading.Thread(target=engine.watch_inbox, args=(engine.inbox_signature(),), daemon=True).start()
    from .document import SUPPORTED
    engine.emit({"event": "ready", "version": __version__, "workspace": str(ws), "formats": sorted(SUPPORTED)})
    from . import pipeline
    pipeline.WARM_HALTEN = True  # Worker-Prozesse leben, solange die App offen ist
    engine.vorwaermen()
    engine.laufzeit_pruefen()
    for line in _stdin_lines():
        if not line.strip():
            continue
        try:
            cmd = json.loads(line)
        except json.JSONDecodeError:
            engine.emit({"event": "error", "message": "Ungültiges JSON"})
            continue
        if cmd.get("cmd") == "quit":
            engine.quitting = True
            engine.cancel.set()
            break
        try:
            engine.handle(cmd)
        except Exception as e:
            from .document import fehlertext
            from .fehlerbericht import bericht
            engine.emit({"event": "error", "message": fehlertext(e), "bericht": bericht(e, f"befehl.{cmd.get('cmd')}")})
    # Ende der Verbindung (App geschlossen oder abgestürzt) heißt immer: aufhören. Sonst rechnen Lauf und
    # Sprachmodell-Server ohne Zuschauer weiter.
    engine.quitting = True
    engine.cancel.set()
    if engine.worker is not None:
        engine.worker.join(timeout=20)
    pipeline.pool_schliessen()
    llm_runtime.stop_all()


if __name__ == "__main__":
    main()

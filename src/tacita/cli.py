"""Kommandozeile. Ohne Ordnerangabe gilt der aktuelle Ordner bzw. TACITA_ORDNER."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .config import append_line, init_workspace, load_settings, parse_term_line


def _ws(arg: str | None) -> Path:
    return Path(arg or os.environ.get("TACITA_ORDNER") or ".").resolve()


def _require(ws: Path) -> Path:
    if not (ws / "einstellungen.yaml").exists():
        sys.exit(f"{ws} ist kein Tacita-Arbeitsordner. Zuerst: tacita einrichten \"{ws}\"")
    return ws


def cmd_einrichten(a):
    ws = init_workspace(_ws(a.ordner))
    print(f"Arbeitsordner angelegt: {ws}\n"
          f"1. Daten der Personen in {ws / 'einstellungen.yaml'} eintragen\n"
          f"2. Dokumente nach {ws / 'Eingang'} kopieren (Unterordner erlaubt)\n"
          f"3. tacita start \"{ws}\"")


def cmd_start(a):
    from .ner import NerUnavailable
    from .ocr import OcrMissing
    from .pipeline import run
    ws = _require(_ws(a.ordner))
    try:
        result = run(ws, progress=print)
    except (NerUnavailable, OcrMissing) as e:
        print(f"Abgebrochen: {e}")
        return 2
    review = [d for d in result.documents if d.status != "OK"]
    open_suggestions = sum(1 for s in result.suggestions if s.status == "vorschlag")
    if open_suggestions:
        print(f"{open_suggestions} offene Vorschläge: tacita vorschlaege \"{ws}\"")
    return 1 if any(d.status == "FEHLER" for d in review) else 0


def cmd_vorschlaege(a):
    from .report import read_suggestions
    ws = _require(_ws(a.ordner))
    rows = read_suggestions(ws)
    if not rows:
        print("Noch keine Vorschläge. Zuerst: tacita start")
        return 0
    if a.schwaerzen or a.nie:
        by_nr = {r["nr"]: r for r in rows}
        for nr in _numbers(a.schwaerzen):
            r = by_nr[nr]
            append_line(ws / "begriffe.txt", f"{r['kategorie'].capitalize()}: {r['text']}")
        for nr in _numbers(a.nie):
            append_line(ws / "ausnahmen.txt", by_nr[nr]["text"])
        print("Übernommen. Mit 'tacita start' anwenden (geht schnell, OCR ist zwischengespeichert).")
        return 0
    shown = [r for r in rows if a.alle or r["status"] == "vorschlag"]
    if not shown:
        print("Keine offenen Vorschläge. Mit --alle siehst du auch, was automatisch geschwärzt wurde.")
        return 0
    print(f"{'Nr':>4}  {'Status':<11} {'Kategorie':<13} {'Dok.':>4}  Text")
    for r in shown:
        print(f"{r['nr']:>4}  {r['status']:<11} {r['kategorie']:<13} {r['dokumente']:>4}  {r['text']}")
    if not sys.stdin.isatty():
        return 0
    print("\nJe Vorschlag: [s] schwärzen, [n] nie schwärzen, [Enter] überspringen, [q] beenden")
    changed = False
    for r in shown:
        ans = input(f"{r['text']} ({r['kategorie']}, {r['dokumente']} Dok.) > ").strip().lower()
        if ans == "q":
            break
        if ans == "s":
            changed |= append_line(ws / "begriffe.txt", f"{r['kategorie'].capitalize()}: {r['text']}")
        elif ans == "n":
            changed |= append_line(ws / "ausnahmen.txt", r["text"])
    if changed:
        print("Gespeichert. Mit 'tacita start' anwenden.")
    return 0


def _numbers(spec: str | None) -> list[str]:
    return [x.strip() for x in (spec or "").split(",") if x.strip()]


def cmd_begriff(a):
    ws = _require(_ws(a.ordner))
    line = f"{a.kategorie.capitalize()}: {a.text}" if a.kategorie else a.text
    parse_term_line(line)
    print("Hinzugefügt." if append_line(ws / "begriffe.txt", line) else "Stand schon in der Liste.")


def cmd_ausnahme(a):
    ws = _require(_ws(a.ordner))
    print("Hinzugefügt." if append_line(ws / "ausnahmen.txt", a.text) else "Stand schon in der Liste.")


def cmd_modell_laden(a):
    from .ner import download
    ws = _ws(a.ordner)
    name = a.modell or (load_settings(ws).opt("ki_modell") if (ws / "einstellungen.yaml").exists() else
                        "urchade/gliner_multi_pii-v1")
    print(f"Lade KI-Modell {name} (einmalig, danach läuft alles offline) ...")
    download(name)
    print("Fertig.")


def cmd_check(a):
    from .ocr import OcrMissing, _tesseract_umgebung, tesseract_binary
    import subprocess
    ok = True
    try:
        binary = tesseract_binary()
        cwd, env = _tesseract_umgebung(binary)
        langs = subprocess.run([binary, "--list-langs"], capture_output=True, text=True, cwd=cwd, env=env).stdout.split()
        has_deu = "deu" in langs
        print(f"Tesseract: {binary} ({'Deutsch vorhanden' if has_deu else 'Sprachpaket Deutsch FEHLT'})")
        ok &= has_deu
    except OcrMissing as e:
        print(e)
        ok = False
    try:
        from .ner import NerModel
        ws = _ws(a.ordner)
        name = load_settings(ws).opt("ki_modell") if (ws / "einstellungen.yaml").exists() else \
            "urchade/gliner_multi_pii-v1"
        NerModel(name)
        print(f"KI-Modell: {name} bereit")
    except Exception as e:
        print(f"KI-Modell: {e}")
        ok = False
    return 0 if ok else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="tacita", description="Schwärzt medizinische Dokumente lokal für die "
                                "Nutzung in KI-Systemen. Nichts verlässt den Rechner.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("einrichten", help="Arbeitsordner anlegen")
    s.add_argument("ordner", nargs="?")
    s.set_defaults(fn=cmd_einrichten)

    s = sub.add_parser("start", help="Alle Dokumente im Eingang schwärzen")
    s.add_argument("ordner", nargs="?")
    s.set_defaults(fn=cmd_start)

    s = sub.add_parser("vorschlaege", help="Vorschläge ansehen und übernehmen oder ablehnen")
    s.add_argument("ordner", nargs="?")
    s.add_argument("--alle", action="store_true", help="auch automatisch geschwärzte zeigen")
    s.add_argument("--schwaerzen", help="Nummern, die künftig geschwärzt werden, z. B. 3,7")
    s.add_argument("--nie", help="Nummern, die nie geschwärzt werden sollen")
    s.set_defaults(fn=cmd_vorschlaege)

    s = sub.add_parser("begriff", help="Begriff, der immer geschwärzt wird")
    s.add_argument("text")
    s.add_argument("--kategorie", help="Person, Organisation, Adresse, Ort, Kennummer ...")
    s.add_argument("--ordner")
    s.set_defaults(fn=cmd_begriff)

    s = sub.add_parser("ausnahme", help="Wort, das nie automatisch geschwärzt wird")
    s.add_argument("text")
    s.add_argument("--ordner")
    s.set_defaults(fn=cmd_ausnahme)

    s = sub.add_parser("modell-laden", help="KI-Modell einmalig herunterladen (braucht Internet)")
    s.add_argument("ordner", nargs="?")
    s.add_argument("--modell", help="Name auf Hugging Face, sonst das eingestellte Modell")
    s.set_defaults(fn=cmd_modell_laden)

    s = sub.add_parser("engine", help="Schnittstelle für die Tacita-App (JSON über stdin/stdout)")
    s.add_argument("ordner", nargs="?")
    s.set_defaults(fn=lambda a: __import__("tacita.engine", fromlist=["main"]).main([str(_ws(a.ordner))]))

    s = sub.add_parser("check", help="Prüfen, ob OCR und KI-Modell bereit sind")
    s.add_argument("ordner", nargs="?")
    s.set_defaults(fn=cmd_check)

    a = p.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())

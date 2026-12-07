"""Synthetische Testdokumente. Alle Namen und Nummern sind erfunden."""
from __future__ import annotations

import os
import textwrap
from pathlib import Path

import pymupdf
import pytest

ARZTBRIEF = """\
Klinikum Weserland · Kardiologie · Brückenstraße 12 · 28195 Bremen

Herrn
Hans-Jürgen Behrendt
Lindenallee 7
26131 Oldenburg

Arztbrief
Patient: Behrendt, Hans-Jürgen, geb. 14.06.1957
Versichertennummer: K482910375
Aufnahme am 03.04.2026, Entlassung am 09.04.2026

Diagnosen: Koronare Herzkrankheit, Diabetes mellitus Typ 2, Morbus Parkinson
Verlauf: Herr Behrendt wurde mit Brustschmerzen aufgenommen.
Die Ehefrau Ilse Behrendt war bei der Visite anwesend.
Labor: Hb 13,2 g/dl, LDL 145 mg/dl.

Mit freundlichen Grüßen
Dr. med. Brigitte Hoffmann, Oberärztin
Tel.: 0421 / 555 12-34  E-Mail: b.hoffmann@klinikum-weserland.de
"""

# Absichtlich mit Schreibfehlern im Namen und in der Adresse
RECHNUNG = """\
Praxis Dr. Sven Albrecht · Innere Medizin · Am Markt 3 · 26122 Oldenburg

Rechnung Nr. 2026/4711
Herrn Hans-Jürgen Behrent
Lindenalee 7, 26131 Oldenburg

Behandlung vom 12.05.2026
GOÄ 1 Beratung 10,72 EUR
GOÄ 5 Untersuchung 10,72 EUR
Summe 21,44 EUR
Diagnose: Hypertonie. Der Befundbericht von Hoffmann liegt vor.
Überweisung aus dem Kreiskrankenhaus Amerland.
Bitte überweisen Sie auf IBAN DE89 3704 0044 0532 0130 00
"""

EINSTELLUNGEN = """\
personen:
  - rolle: PATIENT
    name: Hans-Jürgen Behrendt
    geburtsdatum: 14.06.1957
    adressen: ["Lindenallee 7, 26131 Oldenburg"]
    kennnummern: [K482910375]
  - rolle: EHEFRAU
    name: Ilse Behrendt
optionen:
  ki_erkennung: false
  prozesse: 2
"""

GEHEIM = [
    "Behrendt", "Behrent", "Hans-Jürgen", "Lindenallee", "Lindenalee", "26131", "14.06.1957",
    "K482910375", "Hoffmann", "Brigitte", "Albrecht", "0421", "DE89", "3704", "b.hoffmann",
    "Amerland", "Ammerland", "4711", "Weserland", "Brückenstraße", "28195", "Ilse",
]
BLEIBT = ["Diabetes", "mellitus", "Parkinson", "Koronare", "Herzkrankheit", "Hypertonie", "21,44",
          "13,2", "Oberärztin", "03.04.2026", "Beratung"]


def _text_page(doc: pymupdf.Document, text: str, render_mode: int = 0, only_lines: int | None = None):
    page = doc.new_page(width=595, height=842)
    y = 60
    for i, line in enumerate(text.splitlines()):
        for part in textwrap.wrap(line, 80) or [""]:
            if only_lines is None or i < only_lines:
                page.insert_text((50, y), part, fontsize=11, fontname="helv", render_mode=render_mode)
            y += 16
    return page


def make_digital(path: Path, text: str) -> Path:
    doc = pymupdf.open()
    _text_page(doc, text)
    doc.set_metadata({"author": "Dr. Brigitte Hoffmann", "title": "Arztbrief Behrendt"})
    doc.save(path)
    return path


def _scan_pixmap(text: str, rotate: int = 0) -> pymupdf.Pixmap:
    src = pymupdf.open()
    page = _text_page(src, text)
    return page.get_pixmap(matrix=pymupdf.Matrix(200 / 72, 200 / 72).prerotate(rotate))


def make_scan(path: Path, text: str, partial_ocr_lines: int | None = None, rotate: int = 0) -> Path:
    pix = _scan_pixmap(text, rotate)
    doc = pymupdf.open()
    w, h = pix.width * 72 / 200, pix.height * 72 / 200
    page = doc.new_page(width=w, height=h)
    page.insert_image(page.rect, pixmap=pix)
    if partial_ocr_lines:
        # unvollständige, unsichtbare OCR-Textebene wie bei schlechten Scannern
        y = 60
        for i, line in enumerate(text.splitlines()[:partial_ocr_lines]):
            page.insert_text((50, y), line, fontsize=11, fontname="helv", render_mode=3)
            y += 16
    doc.save(path)
    return path


def make_photo(path: Path, text: str) -> Path:
    _scan_pixmap(text).save(path, jpg_quality=80)
    return path


@pytest.fixture(scope="session", autouse=True)
def _tabellen(tmp_path_factory):
    """Berechnete Tabellen der Tests nicht in den echten Benutzerordner schreiben, aber über alle Tests teilen."""
    os.environ["TACITA_TABELLEN"] = str(tmp_path_factory.mktemp("tabellen"))


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    from tacita.config import init_workspace

    ws = tmp_path / "arbeit"
    init_workspace(ws)
    (ws / "einstellungen.yaml").write_text(EINSTELLUNGEN, encoding="utf-8")
    (ws / "begriffe.txt").write_text("# eigene Begriffe\nOrganisation: Kreiskrankenhaus Ammerland\n", encoding="utf-8")
    return ws


@pytest.fixture(autouse=True)
def _ohne_grafikkarte(monkeypatch):
    """»auto« beim Sprachmodell hängt an der Grafikkarte. Tests rechnen mit einem Rechner ohne, egal wo sie laufen."""
    from tacita import llm_runtime
    from tacita.hardware import Hardware
    monkeypatch.setattr(llm_runtime, "_HW", Hardware(cpu_name="test", cores_logical=4, cores_physical=2, ram_gb=16.0))

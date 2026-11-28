# Tarnkappe

Schwärzt Arztbriefe, Befunde und Rechnungen (PDF, Scans, Fotos) automatisch, damit sie in KI-Systeme dürfen. Läuft komplett lokal: eine Netzsperre blockiert jede Verbindung außerhalb von Rechner und Heimnetz.

Ergebnis je Dokument im Ordner `Ausgang`:
- `name.pdf`: Seiten als Bild mit eingebrannten schwarzen Balken, ohne Textebene, Metadaten oder versteckte Inhalte
- `name.txt`: Text mit Platzhaltern wie `[PATIENT]`, `[PERSON_4]`, `[SELTENE_ERKRANKUNG_1]`, im ganzen Bestand einheitlich

## Installation

Windows: `powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1` (installiert Tesseract mit Deutsch, Python über uv, das KI-Modell und legt `Dokumente\Tarnkappe` an).
Linux: Tesseract mit Deutsch über die Paketverwaltung, dann `scripts/install-linux.sh`.

## Benutzung

1. `einstellungen.yaml`: Name, Geburtsdatum, Adresse, Versichertennummer usw. der betroffenen Personen eintragen.
2. Dokumente nach `Eingang` kopieren (Unterordner erlaubt), dann `tarnkappe start` bzw. unter Windows `1 Schwaerzen starten.bat`.
3. `bericht.html` zeigt, welche Dokumente ein Mensch ansehen sollte (schlecht lesbar, Handschrift, Reste nach der Gegenprüfung).
4. `tarnkappe vorschlaege`: unsichere Funde übernehmen oder ablehnen. Eigene Begriffe: `begriffe.txt` oder `tarnkappe begriff "Text"`. Nie schwärzen: `ausnahmen.txt`.

Ein zweiter Lauf geht schnell: OCR und KI sind zwischengespeichert, neu geschrieben werden nur Dokumente, deren Schwärzung sich ändert.

## Wie erkannt wird

- Profil: bekannte Daten mit Tipp- und OCR-Fehlern, zerrissenen und verklebten Wörtern
- Regeln (Deutsch, Englisch): IBAN, Telefon, E-Mail, Adressen, Geburtsdaten, Kennnummern, Anreden, Titel, Kliniknamen
- Lokale KI (GLiNER) und optional ein lokales Sprachmodell (Ollama u. ä.) als zweite Meinung
- Lernen: sicher erkannte Namen werden in allen Dokumenten gesucht
- Seltene Erkrankungen (Orphanet, ≤ 9 pro Million oder Einzelfälle) gelten als Identifikationsmerkmal
- Gegenprüfung: das fertige Bild wird erneut per OCR gelesen, Reste werden nachgeschwärzt

Messung an MultiGraSCCo (63 synthetische Arztbriefe je Sprache, ohne Profil): Deutsch 93 %, Englisch 90 % der Personendaten erkannt, 96–98 % der übrigen Wörter bleiben erhalten (`benchmarks/grascco.py`). Mit Profil liegen die eigenen Daten deutlich höher. Eine Garantie für vollständige Anonymisierung gibt es nicht.

## Quellen und Lizenzen

- Seltene Erkrankungen: Orphanet/Orphadata, CC BY 4.0 (`scripts/orphanet_build.py` baut `data/seltene_erkrankungen.tsv`)
- Testdaten: MultiGraSCCo, Modersohn et al., CC BY 4.0, https://zenodo.org/records/18847836
- KI-Modell: urchade/gliner_multi_pii-v1 (Apache 2.0)

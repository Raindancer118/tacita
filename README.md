# Tacita

Schwärzt Arztbriefe, Befunde und Rechnungen (PDF, Scans, Fotos) automatisch, damit sie in KI-Systeme dürfen. Läuft komplett lokal: eine Netzsperre blockiert jede Verbindung außerhalb von Rechner und Heimnetz.

Ergebnis je Dokument im Ordner `Ausgang`:
- `name.pdf`: Seiten als Bild mit eingebrannten schwarzen Balken, ohne Textebene, Metadaten oder versteckte Inhalte
- `name.txt`: Text mit Platzhaltern wie `[PATIENT]`, `[PERSON_4]`, `[SELTENE_ERKRANKUNG_1]`, im ganzen Bestand einheitlich

## Installation

Windows: `Tacita-Setup-<version>.exe` aus den GitHub-Releases ausführen. Das Setup bringt alles mit (App, Python-Laufzeit, Engine, Texterkennung mit Deutsch), braucht keine Adminrechte und legt einen Startmenü-Eintrag an. Beim ersten Start lädt die App einmalig das KI-Modell (etwa 1,2 GB). Arbeitsordner ist `Dokumente\Tacita`, die Deinstallation lässt ihn unangetastet. Das Setup ist noch nicht signiert, Windows fragt deshalb beim ersten Start einmal nach.
Linux: Tesseract mit Deutsch über die Paketverwaltung, dann `scripts/install-linux.sh`, die App mit `cargo build --release` in `app/`.

## Benutzung

Die App (`Tacita.exe`) zeigt jedes Dokument live beim Schwärzen, sammelt Rückfragen zu unsicheren Stellen, verwaltet eigene Begriffe und listet Dokumente, die ein Mensch ansehen sollte. In den Einstellungen (Zahnrad unten links):
- was geschwärzt wird (Datumsangaben, Kliniken, seltene Erkrankungen)
- KI-Erkennung und eingebautes Sprachmodell je als Regler zwischen schnell und gründlich, Sprachmodell per Klick installierbar (Qwen3/Gemma 4, läuft auf der Grafikkarte)
- KI auf der Grafikkarte (NVIDIA, per Klick nachinstalliert), wenn neben dem Sprachmodell genug Grafikspeicher frei ist
- Gegenlesen: das Sprachmodell prüft zweifelhafte KI-Funde im Satz, Freigaben landen unter Rückfragen
- Leistungsprofile aus der Hardware-Erkennung: Maximale Leistung, Ausgewogen, Energiesparend
- Nie schwärzen: eigene Fachwörter, dazu mitgeliefert Fachrichtungen, Funktionen und rund 89.000 Diagnosen (Alpha-ID-SE)

Turbo (oben neben „Schwärzen starten“) nutzt alle Kerne, nur ein KI-Modell und das Sprachmodell nur zum Gegenlesen. Die eigenen Einstellungen bleiben erhalten.

Ohne App geht alles auch auf der Kommandozeile: Dokumente nach `Eingang`, dann `tacita start`. Bericht in `bericht.html`, Vorschläge mit `tacita vorschlaege`, eigene Begriffe in `begriffe.txt`, Ausnahmen in `ausnahmen.txt`.

Ein zweiter Lauf geht schnell: OCR und KI sind zwischengespeichert, neu geschrieben werden nur Dokumente, deren Schwärzung sich ändert.

## Wie erkannt wird

- Profil: bekannte Daten mit Tipp- und OCR-Fehlern, zerrissenen und verklebten Wörtern
- Regeln (Deutsch, Englisch): IBAN, Telefon, E-Mail, Adressen, Geburtsdaten, Kennnummern, Anreden, Titel, Kliniknamen
- Lokale KI (GLiNER, dazu ein deutsches Klinik-Modell) und optional ein lokales Sprachmodell als zweite Meinung, parallel auf CPU und Grafikkarte
- Fachbegriffe, Diagnosen, Körperteile und Funktionen werden nicht geschwärzt, auch wenn ein Modell sie für Namen hält
- Lernen: sicher erkannte Namen werden in allen Dokumenten gesucht
- Seltene Erkrankungen (Orphanet, ≤ 9 pro Million oder Einzelfälle) gelten als Identifikationsmerkmal
- Gegenprüfung: das fertige Bild wird erneut per OCR gelesen, Reste werden nachgeschwärzt

Messung an MultiGraSCCo (63 synthetische Arztbriefe je Sprache, `benchmarks/grascco.py`): Deutsch 99,5 % der Personendaten erkannt und 95 % der Briefe komplett fehlerfrei, Englisch 98,6 % und 87 %. 96–98 % der übrigen Wörter bleiben erhalten. Die Regeln wurden an genau diesen Briefen verbessert, auf fremden Dokumenten liegen die Werte niedriger. Eine Garantie für vollständige Anonymisierung gibt es nicht.

## Quellen und Lizenzen

- Seltene Erkrankungen: Orphanet/Orphadata, CC BY 4.0 (`scripts/orphanet_build.py` baut `data/seltene_erkrankungen.tsv`)
- Diagnosebegriffe: Alpha-ID-SE Version 2027 des BfArM, unverändert mitgeliefert (`src/tacita/data/alphaidse2027.zip`, Downloadbedingungen liegen im Archiv bei). Die Erstellung erfolgt unter Verwendung der maschinenlesbaren Fassung des Bundesinstituts für Arzneimittel und Medizinprodukte (BfArM). Für die in der Alpha-ID-SE enthaltenen Orpha-Kennnummern ist der Inhaber der Nutzungsrechte das INSERM US14 (Institut national de la santé et de la recherche médicale), 96, rue Didot, 75014 Paris, Frankreich.
- Testdaten: MultiGraSCCo, Modersohn et al., CC BY 4.0, https://zenodo.org/records/18847836
- KI-Modell: urchade/gliner_multi_pii-v1 (Apache 2.0)
- Schrift: Plus Jakarta Sans (OFL 1.1), als „Tacita Sans“ mit festen Tabellenziffern (`scripts/font_tabular.py`)
- Symbole: Lucide (ISC)

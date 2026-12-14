# Roadmap

## MCP-Server

KI-Modelle (Claude Desktop, lokale Agenten) sollen über MCP Schwärzungen anstoßen können, ohne die Originale je zu sehen. Der Server läuft lokal neben der Engine und gibt nur Metadaten heraus.

- Werkzeuge: Lauf starten (ganzer Eingang oder einzelne Dateien per Kennung), Fortschritt abfragen, Lauf anhalten.
- Ergebnis nur als Zahlen und Zustände: Dokumente fertig, PRÜFEN, Fehler, Seiten, Anzahl Funde je Art. Keine Dateinamen im Klartext, keine Bilder, kein Originaltext.
- Geschwärzte .txt nur auf ausdrücklichen Schalter in Tacita, und nur für Dokumente ohne offene Rückfrage.
- Dateien kommen über Tacita selbst in den Eingang (Ordner, Drag & Drop), nie über MCP.

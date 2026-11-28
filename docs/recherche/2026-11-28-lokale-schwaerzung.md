---
titel: Medizinische Dokumente lokal schwärzen
format: kompakt
dokument: Marktrecherche
frage: Gibt es ein lokales Tool, das 6000 deutsche Arztbriefe, Befunde und Rechnungen automatisch und KI-fest schwärzt, oder bauen wir es?
datum: 28.11.2026
autor: Tom Stieh
methode: Websuche am 28.11.2026, 8 Suchen, 2 README-Abrufe über die GitHub-API, Reddit-Suche (Tiefensuche teils mit Timeout)
---

# Kurzurteil
## Bausteine gibt es, das Batch-Problem löst keiner.
> Es gibt zwei ernsthafte lokale Open-Source-Tools für deutsche Dokumente, beide sind aber auf „jede Datei prüfen“ ausgelegt. Für 6000 Dokumente ohne Einzelprüfung fehlt allen ein bekanntes Personenprofil, Lernen über den ganzen Bestand und eine Risiko-Triage. Selbst bauen, mit bewährten Bausteinen (PyMuPDF, Tesseract, GLiNER, optional lokales LLM). {mittel}

<div class="kpis">
  <div><b>98–99 %</b><span>der PII-Zeichen entfernt ein lokales Llama-3 70B in deutschen Arztbriefen, der Rest bleibt stehen</span></div>
  <div><b>0,93</b><span>F1 meldet ein deutsches GLiNER-PII-Modell, Herstellerangabe</span></div>
  <div><b>0</b><span>gefundene Tools mit Personenprofil und Triage für große Bestände</span></div>
</div>

# Was es schon gibt {weiter}
| Tool | Stärke | Lücke für uns |
|---|---|---|
| [KatherLab/deidentifier](https://github.com/KatherLab/deidentifier) (AGPL) | deutsche Klinikbriefe, Regeln + lokales LLM, Leak-Prüfung PASS/REVIEW/FAIL | Web-App per Docker, eine Datei nach der anderen, Ausgabe „muss von Menschen geprüft werden“ |
| [T3chSynergy/pii-redact](https://github.com/T3chSynergy/pii-redact) (AGPL) | Windows-EXE, deutsch, echte PDF-Schwärzung, Ordner-Modus, OCR | Ordner-Modus heißt „jede Datei bestätigen“, Rest nur als „ungeprüft“ exportierbar, kein LLM in der Erkennung |
| [V1s7a/redact-pdf](https://github.com/V1s7a/redact-pdf), [iambiniyam/redact](https://github.com/iambiniyam/redact) | gescannte Arztakten, PDFs und Fotos | englisch ausgerichtet |
| [anymize](https://omr.com/de/reviews/product/anymize) | Platzhalter vor der KI | Cloud, scheidet aus |

# Wie gut ist KI-Erkennung lokal? {weiter}
- Das LLM-Anonymizer-Paper (TU Dresden) entfernt mit Llama-3 70B **98,05 %** der identifizierenden Zeichen in 100 Arztbriefen ([medRxiv](https://medrxiv.org/content/10.1101/2024.06.11.24308355v1.full-text)), spätere Zahl 99,2 %. Ein 70B-Modell läuft auf einem normalen Windows-PC nicht flüssig. {sicher}
- Presidio mit spaCy ist auf Deutsch schwach, besonders bei Organisationen ([Durner](https://ndurner.github.io/ner)). Annotierte deutsche Klinikdaten zum Testen gibt es praktisch nicht ([Thieme](https://thieme-connect.de/products/ejournals/html/10.1055/a-2424-1989?lang=en)). {mittel}
- GLiNER-Modelle laufen auf CPU: [urchade/gliner_multi_pii-v1](https://huggingface.co/urchade/gliner_multi_pii-v1) (Deutsch dabei), [naeyn/nobody-pii-de](https://huggingface.co/naeyn/nobody-pii-de) meldet F1 0,93 auf Deutsch. Herstellerzahlen, ungeprüft. {unsicher}

# Was Nutzer bemängeln {weiter}
- Unbekannte Namen und OCR-Fehler rutschen durch, Quasi-Identifikatoren (Datum + Ort + seltene Diagnose) bleiben stehen ([Fern](https://learnwithfern.substack.com/p/redacting-sensitive-data-before-using)).
- Schwarze Kästen ohne Entfernen des Textes darunter sind der Klassiker, PDF muss echt geschwärzt und nachgeprüft werden ([Nutrient](https://www.nutrient.io/blog/pdf-redaction-verification/)).
- Lokale Anonymisierung vor dem Upload fehlt in ChatGPT & Co. ([OpenAI-Forum](https://community.openai.com/t/local-anonymization-mode-for-confidential-documents-before-upload/1383200)).

# Was das für das Projekt heißt {weiter}
## Das Profil ist der Hebel, KI ist das Netz darunter.
- **Bekanntes Profil:** Name, Geburtsdatum, Adresse, Versichertennummer des Vaters sind vorab bekannt. Exakte und unscharfe Suche (OCR-Fehler, Umlaute) erwischt sie fast vollständig, ohne KI. {einschätzung}
- **Lernen über den Bestand:** Was in einem Dokument sicher erkannt wird (Arzt, Klinik), wird in allen 6000 geschwärzt.
- **Triage statt Einzelprüfung:** Nur Dokumente mit Risiko-Signal (schlechte OCR, Leak-Fund, unsichere Treffer) landen in der Prüfliste.
- **Gleiche Platzhalter im ganzen Bestand:** `[PERSON_4]` ist überall derselbe Arzt, die KI sieht Zusammenhänge.

# Offen {weiter}
- Erkennungsrate auf echten Dokumenten des Vaters, erst nach einem Probelauf messbar.
- Hardware des Vater-PCs (RAM, GPU) für ein lokales LLM.
- Handschrift, Stempel und Unterschriften erkennt OCR schlecht, dafür braucht es eine Bildregel oder Prüfung.

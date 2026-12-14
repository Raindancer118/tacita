# Neu in Tacita

Diese Datei zeigt die App nach einem Update an, und sie steht auf der Release-Seite. Je Version ein Abschnitt
`## X.Y.Z`, darunter Punkte mit `- `. Kurz und für Anwender geschrieben, nicht für Entwickler.

## 0.15.1

- Liegt Tacita in einem Ordner mit Umlaut, etwa unter einem Windows-Benutzer wie „Jürgen“, brach das Schwärzen mit „Tesseract-Fehler: Illegal byte sequence“ ab. Jetzt läuft es auch dort.
- „KI auf der Grafikkarte“ ließ sich nicht herunterladen („See PEP 668“). Behoben.

## 0.15.0

- Das Sprachmodell liest jetzt jede Seite vollständig mit und nennt alles, was einen Menschen erkennbar macht: Namen, Einrichtungen, Orte, Adressen, Versicherten- und Fallnummern, Telefon, E-Mail, IBAN. Was es nennt, wird zusätzlich zu Regeln und KI geschwärzt. Gibt es eine unbrauchbare Antwort, fragt Tacita bis zu zweimal nach, während die nächsten Seiten schon weiterlaufen. Klappt es dann noch nicht, landet das Dokument in „Zu prüfen“.
- Mehr und stärkere Sprachmodelle, je eine Zeile mit Größe, Tempo auf diesem Rechner und einer Begründung, was es gut kann. Neu sind unter anderem Qwen3.8 27B (bestes offenes Modell für Deutsch), Mistral Small 3.2 24B, Qwen3.5 9B und 35B sowie Qwen4 35B. Der Regler „Schnell oder gründlich“ ist weg.
- „Automatisch wählen“ ist der neue Standard: Tacita erkennt Grafikkarte, Grafikspeicher und dessen Tempo und nimmt das beste Modell, das darauf flüssig läuft. Etwa Qwen3.5 9B auf einer RTX 5060, Mistral Small 3.2 auf einer RTX 5080 und Qwen3.8 27B auf einer RTX 4090 oder 5090.
- Bei den KI-Modellen wählen Sie direkt zwischen einem und zwei Modellen, voreingestellt sind zwei.
- Während eines Laufs steht oben, wie viele Sekunden eine Seite im Schnitt braucht und gegen wie viel Uhr Tacita fertig ist.
- Auf Grafikkarten mit genug Speicher rechnet das Sprachmodell zwei Seiten gleichzeitig.
- Neuer Schalter „Große Modelle mit Arbeitsspeicher“: Große MoE-Modelle legen einen Teil in den Arbeitsspeicher. So laufen auch auf Karten mit 8 oder 12 GB deutlich klügere Modelle, etwa Qwen3.5 35B auf einer RTX 3060 Ti, dafür langsamer.
- Neu unter Einstellungen, „Experimentell“: Nach dem Hauptschalter lässt sich jede Funktion einzeln einschalten. Ein Angriff auf die fertige Schwärzung, bei dem das Sprachmodell die Person wiederzuerkennen versucht. Das Seitenbild, mit dem das Modell auch Handschrift, Stempel und Fotos sieht. Ein zweites Sprachmodell einer anderen Familie, dessen abweichende Funde gelb markiert werden. Ein Entwurfsmodell für mehr Tempo. Gelbe Markierung, wo das Modell gezögert hat. Und feineres Auslagern für große Modelle. Alle kosten Zeit und sind noch nicht lange erprobt.
- Wurde ein Download genau am Ende unterbrochen, scheiterte jeder weitere Versuch. Jetzt nimmt Tacita die schon vollständige Datei.

## 0.14.1

- Stürzt ein Hintergrundprozess von Tacita ab, startet der nächste Lauf trotzdem sauber. Wer in den Einstellungen schnell zwischen KI-Modellen wechselt, lädt nur noch das zuletzt gewählte.

## 0.14.0

- Tacita macht sich schon beim Öffnen bereit: KI-Modell und Lesehelfer laden im Hintergrund, während Sie Dateien einlegen. „Schwärzen starten“ legt dann sofort los, bei einem einzelnen neuen Dokument in wenigen Sekunden statt etwa einer Viertelminute. Auch das Öffnen selbst ist schneller: Tacita rechnet seine Krankheits- und Diagnoselisten nur noch nach einem Update einmal neu. Solange Tacita offen ist, belegt es dafür etwas mehr Arbeitsspeicher.
- Auch die Ordner im Ausgang und unter Windows das Erstellungsdatum der Dateien verraten nicht mehr, wann geschwärzt wurde. Alles trägt den 01.01.2000.

## 0.13.0

- Bildschirmfotos einfügen: Mit Strg+V landet ein Bild aus der Zwischenablage als „Bildschirmfoto.png“ im Eingang, etwa nach Windows+Umschalt+S. Der Knopf „Einfügen“ oben auf jeder Seite nimmt auch Dateien, die im Explorer kopiert wurden.
- Während Tacita schwärzt, zeigt jede Seite oben, was gerade passiert, wie viele Dokumente geschafft sind und wie lange es noch dauert. Die Linie unter der Kopfzeile füllt sich dabei als Fortschrittsbalken.

## 0.12.0

- Dateien und ganze Ordner lassen sich aufs Tacita-Fenster ziehen. Sie landen als Kopie im Eingang, die Originale bleiben, wo sie sind.
- Der Knopf „Eingang öffnen“ oben auf jeder Seite öffnet den Eingangsordner.
- iPhone-Fotos (HEIC) und Word-Dateien (DOCX) werden jetzt gelesen und geschwärzt.
- QR-Codes und Strichcodes werden geschwärzt, samt der lesbaren Nummer darunter. Sie tragen auf Etiketten, Medikationsplänen und Überweisungen oft Name und Versichertennummer. Abschaltbar unter Einstellungen, „Was geschwärzt wird“, und im Editor einzeln freizugeben.
- Namen von Ärztinnen und Ärzten lassen sich stehen lassen: Einstellungen, „Was geschwärzt wird“, „Ärztinnen und Ärzte“. Erkannt werden sie an Titel oder Rolle, etwa „Dr. Hoffmann“ oder „Oberärztin Weber“. Patienten und Angehörige bleiben immer geschwärzt, auch mit Doktortitel.
- Wichtig: Schief eingelegte Scans und Handyfotos werden jetzt vor dem Lesen gerade gestellt. Bisher konnte eine etwa 8° schiefe Seite falsch gedreht werden. Dann blieben Namen sichtbar, obwohl das Dokument als „OK“ galt. Tacita liest deshalb beim ersten Lauf nach dem Update alle Scans neu, das dauert länger als sonst.
- Dateien, die Tacita nicht lesen kann, stehen am Ende in der Zusammenfassung.
- Knöpfe und Seitenleiste haben Symbole, damit man schneller sieht, was ein Klick tut.
- Wer den Schalter „Unterschriften“ umlegt, bekommt bereits geschwärzte Dokumente jetzt neu. Vorher blieben sie wie sie waren.

## 0.11.1

- Die Live-Seite zieht die Balken wieder mit dem Textmarker, wie vor 0.11.0.

## 0.11.0

- Liegt der Tacita-Ordner in OneDrive, Dropbox, Google Drive oder iCloud, weist Tacita darauf hin. Originale und Zwischenstände würden sonst unbemerkt in die Cloud hochgeladen.
- Seiten mit nur einer kurzen Zeile, etwa einem Namen oder einer Unterschrift, wurden als leer übersprungen. Sie werden jetzt gelesen und geschwärzt. Beim ersten Lauf nach dem Update liest Tacita deshalb alle Dokumente einmal neu.
- Geschwärzte Ergebnisse bleiben erhalten, wenn Sie die Originale aus dem Eingang wegräumen.
- Wird eine Datei während eines Laufs überschrieben, meldet Tacita das, statt die Balken der alten Fassung zu setzen.
- Kann die KI ein einzelnes Dokument nicht lesen, läuft der Rest weiter. Das Dokument landet in „Zu prüfen“ und wird beim nächsten Lauf erneut versucht.
- Nach einem Absturz oder Stromausfall startet der nächste Lauf wieder, statt an halb geschriebenen Zwischendateien zu scheitern.
- Fehlerberichte enthalten keine Teile von Ordnernamen mit Leerzeichen mehr, etwa den Nachnamen im Windows-Benutzerordner.

## 0.10.0

- Dokumente auf einen Blick: Die neue Seite „Dokumente“ zeigt alle Ergebnisse als Vorschaubilder, die unsicheren zuerst. Ein Klick öffnet jedes Dokument zum Nachbearbeiten, auch die, bei denen Tacita sicher war. Die Suche findet Dateien nach Namen, auch bei Tausenden Dokumenten bleibt alles flüssig.
- Prüfen Dokument für Dokument: „Prüfen starten“ öffnet das erste, „Fertig, weiter“ (Strg+Enter) speichert und öffnet sofort das nächste. Von Ihnen geprüfte Dokumente verschwinden aus „Zu prüfen“.
- Speichern geht jetzt in Sekunden: Es schreibt nur dieses eine Dokument neu, ohne neuen Lauf und ohne KI. Die Sicherheitsprüfung des Ergebnisses läuft weiterhin.
- Neuer Editor: Mit dem Rechteck ziehen Sie beliebige Bereiche schwarz, mit dem Textmarker überstreichen Sie Wörter, mit dem Radierer entfernen Sie Balken oder geben Funde frei. Eigene Balken lassen sich verschieben, in der Größe ändern und mit den Pfeiltasten genau setzen. Alles lässt sich rückgängig machen (Strg+Z).
- Zoomen mit Strg+Mausrad oder Trackpad, die Seite bewegen mit der Leertaste. „Ergebnis“ zeigt die fertige Ansicht.
- Suchen und schwärzen: Ein Name im Suchfeld findet alle Stellen im Dokument, auch mit Tipp- und Lesefehlern, und schwärzt sie mit einem Klick, auf Wunsch in allen Dokumenten.
- Unsichere Funde der KI sind gelb umrandet, mit U springen Sie von einem zum nächsten. Ganze Fundarten wie Adressen lassen sich auf einmal freigeben.
- Die Seitenbilder des Editors sind schärfer und werden beim nächsten Lauf gelöscht, weil sie das ungeschwärzte Original zeigen.

## 0.9.1

- Ein heruntergeladenes Sprachmodell wird jetzt auch benutzt. Nach dem Herunterladen ist es eingestellt und eingeschaltet, und der Regler zeigt immer das Modell, mit dem Tacita arbeitet.
- Die geschwärzten PDFs und Texte enthalten keinerlei Metadaten mehr: kein Programmname, kein Farbprofil, und als Dateidatum steht der 01.01.2000 statt des Bearbeitungszeitpunkts.

## 0.9.0

- Unterschriften werden geschwärzt: Handschrift und Stempel unter dem Gruß oder neben einem Namen bekommen einen Balken. Läuft eine Unterschrift über den gedruckten Namen, wird der mitgeschwärzt. Abschaltbar unter Einstellungen, „Was geschwärzt wird“, und im Editor einzeln freizugeben.
- Ist ein Sprachmodell eingeschaltet, aber nicht heruntergeladen, bricht Tacita nicht mehr ab. Es schwärzt ohne Sprachmodell und sagt das am Ende. Damit klappt auch „Speichern und neu schwärzen“ im Editor wieder.

## 0.8.1

- Noch schneller: Die KI rechnet jetzt schon, während Dokumente gelesen werden, und ist beim Start sofort bereit. Zusammen mit 0.8.0 schafft Tacita einen Stapel Scans in weniger als der Hälfte der Zeit von Version 0.7, bei gleicher Erkennung.
- Laufen Lesen und KI gleichzeitig, zeigt die Live-Seite für beide eine eigene Fortschrittszeile.

## 0.8.0

- Tacita ist schneller: Scans werden etwa ein Viertel schneller gelesen, bei gleicher Erkennung. Dabei bleibt sogar etwas mehr normaler Text stehen.
- Fehlerberichte: Bei einem Fehler meldet Tacita Fehlerart, Programmschritt und Version an den Fehlerdienst fraw. Unter der Fehlermeldung steht dann ein Code mit Vorfallsnummer, den Sie bei Rückfragen nennen können. Abschaltbar unter Einstellungen, „Über“.
- Knöpfe sagen, was ein Klick tut, etwa „Gemma 4 26B herunterladen (14,4 GB)“, und nennen die echte Größe dessen, was fehlt.
- Mit einer AMD- oder Intel-Grafikkarte erkennt Tacita jetzt deren Speicher und schlägt ein passendes Sprachmodell vor.
- Erklärtexte sind kürzer, „Klinik-Modell“ heißt jetzt „Klinik-Sprachmodell“.
- Gelesene Seiten werden einmal neu analysiert, der erste Lauf nach dem Update dauert deshalb länger.

## 0.7.1

- Neues Logo: Der Name Tacita steht ausgespart in einem Schwärzungsbalken. Auch das Programmsymbol ist neu.
- Beschriftungen in Knöpfen sitzen jetzt mittig, die Dateinamen auf der Startseite stehen in einer Linie.
- Die Prüfliste verweist auf „Bearbeiten“, wo sich fehlende Stellen direkt schwärzen lassen.

## 0.7.0

- Scans mit Schatten, Rauschen oder wenig Kontrast werden jetzt gelesen. Vorher blieben Namen darauf oft unerkannt.
- PDFs mit sehr großen Scans (JPEG 2000, wie viele Scanner sie für Archive schreiben) brechen nicht mehr mit „Overly large image“ ab.
- Neben dem Spinner steht jetzt immer, woran Tacita gerade arbeitet, mit einer Uhr seit Beginn des Schritts.
- Nach einem Update zeigt Tacita einmal, was neu ist. Unter Einstellungen, „Über“, lässt sich das mit „Was ist neu“ wieder öffnen.
- Fehlermeldungen sind verständlicher, und einige überflüssige Erklärtexte sind weg.
- Gelesene Seiten werden einmal neu analysiert, der erste Lauf nach dem Update dauert deshalb länger.

## 0.6.1

- In den Einstellungen unter „Über“ gibt es den Knopf „Nach Updates suchen“. Er sucht sofort, auch wenn die automatische Aktualisierung aus ist.

## 0.6.0

- Sehr große Scans und Fotos werden jetzt verarbeitet, statt mit „Overly large image“ abzubrechen.
- Quer oder kopfüber eingescannte Seiten kommen automatisch aufrecht heraus.
- Wichtig: Auf gedrehten Seiten fehlten bisher die schwarzen Balken im PDF. Bitte gedrehte Dokumente, die mit einer älteren Version geschwärzt wurden, noch einmal schwärzen lassen.

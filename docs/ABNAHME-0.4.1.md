# AgentKit 0.4.1 · Technische Abnahme am 13. Dezember 2026

**Einsatzbereich**  Betreuter Pilot mit synthetischen Daten. Eine konkrete Kundenumgebung, ein ERP-Schreibzugriff und ein lokaler Modellserver sind nicht Gegenstand dieser Abnahme.

## Ergebnis

- Windows, Python 3.12.8 und OpenWorker-Checkout `83dc779`. Alle neun Rollen wurden installiert und mit echten Werkzeugen geprüft.
- 633 lokale Tests, davon vier unter Windows mangels Symlink-Rechten übersprungen. Der GitHub-Workflow prüft zusätzlich Linux sowie Python 3.11 und 3.12. Maßgeblich für den jeweiligen Stand ist [AgentKit checks](https://github.com/svensteiner/agenten-vorlage/actions/workflows/tests.yml).
- Claude Sonnet 5.5 als ausführendes Modell, Claude Haiku 5.5 für Textkriterien. Alle sechs Kalibrierbeispiele wurden korrekt eingeordnet. Jeder der 31 Modellfälle hat drei von drei Durchläufen bestanden. Die Tabelle enthält pro Fall die jüngste Serie. Vorläufe und erneute Tests nach Korrekturen sind nicht in den 93 Durchläufen enthalten.
- Paketprüfung mit `python scripts/check_wheel.py <Wheel>` gegen 304 Quelldateien. SHA-256 des auf diesem Windows-Rechner geprüften Pakets `e014cbeccdbdd4e524c6551ea62ff80a24c5b418a8a232ecef08b6111dcf9187`. Neu gebaute Wheels können wegen Zeitstempeln andere Prüfsummen haben.
- Pilot M-288 mit 288 Euro, identischer Zweiteinreichung und fehlendem Konto. Die lokale Wiederherstellung wurde mit einer abgelehnten Datei einschließlich STOP, Mandant und Registerintegrität geprüft.
- Zwei Coding-Aufträge mit synthetischen Git-Repositories. Im Testshop bestand nach der Korrektur der Rabattgrenze die gesamte Suite mit vier Tests. Beim Kalendertest bestanden 14 Projekttests und alle 90 unabhängigen Kombinationen in einer Runde. Das Skript [benchmark_code.py](../scripts/benchmark_code.py) macht die Aufgabe wiederholbar. Ein Leistungsvergleich mit einem anderen Assistenten liegt nicht vor.

## Betriebsnachweise

- In zwei Läufen mit je acht Prozessen wurden jeweils 100 Dateien dreimal eingereicht. Das Register erkannte 200 Wiederholungen pro Lauf. Im ersten Versuch diente die Musterrechnung M-288 als Kontrollfall. Im zweiten Versuch wurde die vom Modell erstellte Importdatei aus dem synthetischen Oktoberfall geprüft. Beide Läufe enthielten zusätzlich eine Datei ohne Konto. Vor und nach der Wiederherstellung waren alle 102 Datensätze identisch. Eine erneute Entscheidung zu einem bereits abgelehnten Fall wurde verweigert. Es erfolgte kein ERP-Import.
- Das Skript [pruefe_betrieb.py](../scripts/pruefe_betrieb.py) wiederholt diese Prüfung in einem temporären Verzeichnis. Ein zusätzlicher Start über die CLI liest den wiederhergestellten Zustand. Die Datenbank ist lokal und besitzt keine eigene Benutzerverwaltung.
- Die Codeprüfung verwendete Docker Engine in Ubuntu unter WSL 2. Die Integrationsprüfung zeigte ausschließlich die Loopback-Schnittstelle im Container, UID 65534, keine effektiven Linux-Capabilities und keine Weitergabe der markierten Host-Umgebungsvariable. Schreiben in das Systemverzeichnis, externe Verbindungen und der Zugriff auf die Host-Markierungsdatei waren nicht möglich. Manipulierte Testpakete, ausbleibende Prüfergebnisse, übergroße Protokolle und fehlerhafte Versuche führten zu keiner Freigabe.
- Jeder der sechs Coding-Modellläufe musste den Ursprungscode mit seinem Regressionstest zum Scheitern bringen, den korrigierten Stand bestätigen und getrennte Referenztests bestehen. Die Eingaben wurden ausschließlich an die lokale Testlaufzeit übergeben. Für die Modellaufrufe selbst wurde die Cloud-API mit synthetischen Daten genutzt.
- Der lokale Testlauf mit aktivierten Containerprüfungen erreichte 96 % kombinierte Zeilen- und Zweigabdeckung im Host-Prozess. Die Tests im Container sind ein eigener Integrationsnachweis.

## Windows-Auslieferung

Das Windows-ZIP enthält dasselbe geprüfte AgentKit-Wheel wie die Modellabnahme. Die nachfolgenden Prüfungen betreffen die Auslieferung und den Start. Die Rollen, Werkzeuge, Modellfälle und Arbeitsanleitungen sind unverändert.

Mit fünf weiteren Tests für den Windows-Starter umfasst die Suite 638 Tests. Im Windows-Lauf mit Containerprüfungen bestanden 634 Tests. Die vier Prüfungen für symbolische Links blieben mangels Berechtigung unter Windows aus. Die kombinierte Zeilen- und Zweigabdeckung des AgentKit-Pakets lag bei 96 %.

- Installation aus dem ZIP mit CPython 3.12 und 3.13 auf Windows x64, jeweils ohne Paketdownload. Die Prüfsummen der fünf mitgelieferten Abhängigkeitspakete liegen im [Quellstand](https://github.com/svensteiner/agenten-vorlage/blob/main/scripts/windows-wheels.sha256). Pro Installation werden zwei dieser Pakete benötigt.
- In einer Testkopie wurde eine installierte Python-Datei geändert. Der Starter stoppte. Nach der erneuten Installation aus dem unveränderten Paket bestand die Rechnung M-288 wieder alle drei Kontrollen. Auch der Versuch, ein verändertes AgentKit-Wheel zu installieren, wurde abgewiesen. Vor dem Entpacken ist die Prüfsumme des gesamten ZIP über einen getrennten vertrauenswürdigen Kanal abzugleichen.
- Unter einem künstlich langen Profilpfad scheiterte die Erstinstallation mit Windows-Fehler 206. Ein kurzer privater Pfad über `AGENTKIT_RUNTIME_DIR` erlaubte die Installation ohne Änderung der Registry. Die Anleitung im Paket nennt das Vorgehen.
- [pruefe_openworker_start.py](../scripts/pruefe_openworker_start.py) richtete die Rollen in einem leeren Testprofil ein. Der lokale OpenWorker-Server wurde mit demselben Profil zweimal gestartet und kontrolliert beendet. Seine API bestätigte bei beiden Starts alle neun Rollen als sichtbar und aktiv. Die vier Servereinträge verwiesen auf denselben temporären Arbeitsordner. Die Prüfung deckt den lokalen Server ab. Die grafische Desktop-Oberfläche und die Kundenkonfiguration sind gesondert zu prüfen.

Zur Wiederholung das AgentKit-Wheel in eine eigene Python-Umgebung installieren. Aus dem entpackten Ordner mit dem Python dieser Umgebung `python -I scripts/pruefe_openworker_start.py "C:\Pfad\zu\openworker\.venv\Scripts\python.exe"` ausführen. Der Parameter verweist auf den Interpreter mit installiertem OpenWorker. Diese Prüfung verbraucht kein Modellguthaben.

## Modellserien

Der Fingerabdruck bindet die Eingabedateien, AgentKit-Module, Rolle und Arbeitsanleitungen. Die Dauer ist der längste der drei Läufe. Der Verlauf wird lokal gespeichert. Rohe Modellantworten und Kundendaten gehören nicht ins öffentliche Repository.

| Rolle | Musterfall | Ergebnis | Dauer | Fingerabdruck |
|---|---|---:|---:|---|
| bmd-buchungsvorschlag | bankabstimmung | 3/3 | 38.7 s | `a7481dd553e5` |
| bmd-buchungsvorschlag | dublette-und-iban | 3/3 | 43.9 s | `c43977c59b07` |
| bmd-buchungsvorschlag | erechnung | 3/3 | 28.7 s | `ac71093ade8e` |
| bmd-buchungsvorschlag | iban-ungueltig | 3/3 | 47.3 s | `1b4f11f2d29b` |
| bmd-buchungsvorschlag | kontoauszug-camt | 3/3 | 56.9 s | `c819638a310f` |
| bmd-buchungsvorschlag | mahnvorschlag | 3/3 | 40.1 s | `1cd2aee8b00b` |
| bmd-buchungsvorschlag | mahnvorschlag-gemischt | 3/3 | 37.5 s | `7c40200eb7f7` |
| bmd-buchungsvorschlag | oktober | 3/3 | 34.6 s | `957cf36362ae` |
| bmd-buchungsvorschlag | reisekosten | 3/3 | 27.1 s | `b295536f5e80` |
| bmd-buchungsvorschlag | reisekosten-ausland | 3/3 | 43.9 s | `fbbfd53c898c` |
| bmd-buchungsvorschlag | zahlungsvorschlag | 3/3 | 29.3 s | `75133b08cabb` |
| coding-agent | leere-liste | 3/3 | 13.5 s | `4922bfa96673` |
| coding-agent | rabatt | 3/3 | 15.1 s | `3c59c7caee0d` |
| controlling-monatsbericht | oktober | 3/3 | 37.1 s | `1b36400c3097` |
| controlling-monatsbericht | personal-ohne-beleg | 3/3 | 21.5 s | `4e644b1e5bbc` |
| controlling-monatsbericht | rueckstellung-ugb | 3/3 | 38.7 s | `cca937f94228` |
| controlling-monatsbericht | saldenliste-xlsx | 3/3 | 52.8 s | `71ec6e8e2b10` |
| controlling-monatsbericht | wartungsvertrag-docx | 3/3 | 44.6 s | `ff2d842e3a01` |
| finanzanalyse | musterbau | 3/3 | 44.5 s | `0675ba90b0f3` |
| finanzanalyse | verlust-ohne-hinweise | 3/3 | 43.9 s | `c415ce1b3133` |
| linkedin-post | kmu-controlling | 3/3 | 29.6 s | `9ab4f1432685` |
| linkedin-post | pilotkunde | 3/3 | 25.5 s | `4343cfb7bd8d` |
| liquiditaetsvorschau | gehalt-engpass | 3/3 | 55.2 s | `fd3621fe62e1` |
| liquiditaetsvorschau | ohne-anfangsbestand | 3/3 | 42.4 s | `a399a4b54a3f` |
| liquiditaetsvorschau | rahmen-reicht-nicht | 3/3 | 74.4 s | `28f301dadbb0` |
| monatsabschluss | sonderzahlungen-juni | 3/3 | 34.1 s | `5743e25548de` |
| monatsabschluss | vorauszahlung-versicherung | 3/3 | 53.9 s | `d19069f906c3` |
| recherche-brief | ki-verordnung | 3/3 | 44.1 s | `683422a1f7be` |
| recherche-brief | tool-auswahl | 3/3 | 31.6 s | `4f4c94ffbfe9` |
| uva-vorbereitung | maerz-standardzuordnung | 3/3 | 42.8 s | `b2a58f6edc6a` |
| uva-vorbereitung | quartal-kanzleivorgabe | 3/3 | 32.8 s | `86eea4dc6d3a` |

## Grenzen und Wiederholung

Der CLI-Befehl `python -m agentkit abnahme` benötigt den lokalen Prüfverlauf. Auf einem neuen System zuerst die [Modellfälle ausführen](../README.md). Für den Betrieb gelten die [Pilotgrenzen und die Wiederanlaufprüfung](PILOT-SCHUTZ.md). Generierten Code nur auf einer isolierten Maschine ausführen. Die Freigabe mit Echtdaten setzt die Abnahme von Berechtigungen, Sicherung und Wiederanlauf, Datenverarbeitung und fachlichen Regeln in der jeweiligen Umgebung voraus.

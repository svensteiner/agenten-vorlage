# AgentKit 0.4.0 · Technische Abnahme am 13. Dezember 2026

**Einsatzbereich**  Betreuter Pilot mit synthetischen Daten. Eine konkrete Kundenumgebung, ein ERP-Schreibzugriff und ein lokaler Modellserver sind nicht Gegenstand dieser Abnahme.

## Ergebnis

- Windows, Python 3.12.8 und OpenWorker-Checkout `83dc779`. Alle neun Rollen wurden installiert und mit echten Werkzeugen geprüft.
- 625 lokale Tests, davon vier unter Windows mangels Symlink-Rechten übersprungen. Der GitHub-Workflow prüft zusätzlich Linux sowie Python 3.11 und 3.12. Maßgeblich für den jeweiligen Stand ist [AgentKit checks](https://github.com/svensteiner/agenten-vorlage/actions/workflows/tests.yml).
- Claude Sonnet 5.5 als ausführendes Modell, Claude Haiku 5.5 für Textkriterien. Alle sechs Kalibrierbeispiele wurden korrekt eingeordnet. Jeder der 31 Modellfälle hat drei von drei Durchläufen bestanden. Die Tabelle enthält pro Fall die jüngste Serie. Vorläufe und erneute Tests nach Korrekturen sind nicht in den 93 Durchläufen enthalten.
- Paketprüfung mit `python scripts/check_wheel.py <Wheel>` gegen 302 Quelldateien. SHA-256 des auf diesem Windows-Rechner geprüften Pakets `400d96d0e3f5e88c65730907b4720b843a1d5459a5ca431bc00032dd97a10551`. Neu gebaute Wheels können wegen Zeitstempeln andere Prüfsummen haben.
- Pilot M-288 mit 288 Euro, identischer Zweiteinreichung und fehlendem Konto. Die lokale Wiederherstellung wurde mit einer abgelehnten Datei einschließlich STOP, Mandant und Registerintegrität geprüft.
- Zwei Coding-Aufträge mit synthetischen Git-Repositories. Im Testshop bestand nach der Korrektur der Rabattgrenze die gesamte Suite mit vier Tests. Beim Kalendertest bestanden elf Projekttests und alle 90 unabhängigen Kombinationen in einer Runde. Das Skript [benchmark_code.py](../scripts/benchmark_code.py) macht die Aufgabe wiederholbar. Ein Leistungsvergleich mit einem anderen Assistenten liegt nicht vor.

## Modellserien

Der Fingerabdruck bindet die Eingabedateien, AgentKit-Module, Rolle und Arbeitsanleitungen. Die Dauer ist der längste der drei Läufe. Der Verlauf wird lokal gespeichert. Rohe Modellantworten und Kundendaten gehören nicht ins öffentliche Repository.

| Rolle | Musterfall | Ergebnis | Dauer | Fingerabdruck |
|---|---|---:|---:|---|
| bmd-buchungsvorschlag | bankabstimmung | 3/3 | 35.0 s | `9129c709b5f6` |
| bmd-buchungsvorschlag | dublette-und-iban | 3/3 | 31.3 s | `b77b4ac07048` |
| bmd-buchungsvorschlag | erechnung | 3/3 | 34.7 s | `092598ef20d4` |
| bmd-buchungsvorschlag | iban-ungueltig | 3/3 | 43.8 s | `ddc4d7277040` |
| bmd-buchungsvorschlag | kontoauszug-camt | 3/3 | 46.6 s | `2e2b68bfbe7c` |
| bmd-buchungsvorschlag | mahnvorschlag | 3/3 | 40.5 s | `b17e082df9ca` |
| bmd-buchungsvorschlag | mahnvorschlag-gemischt | 3/3 | 37.1 s | `e96c826ccdf4` |
| bmd-buchungsvorschlag | oktober | 3/3 | 40.2 s | `21d0270a6bda` |
| bmd-buchungsvorschlag | reisekosten | 3/3 | 35.3 s | `3b0444d34288` |
| bmd-buchungsvorschlag | reisekosten-ausland | 3/3 | 34.0 s | `af6ae9555cfd` |
| bmd-buchungsvorschlag | zahlungsvorschlag | 3/3 | 28.5 s | `e4fbaea0a054` |
| coding-agent | leere-liste | 3/3 | 14.4 s | `f087c290d752` |
| coding-agent | rabatt | 3/3 | 15.6 s | `8ce4a52bab89` |
| controlling-monatsbericht | oktober | 3/3 | 39.3 s | `8e95978315ea` |
| controlling-monatsbericht | personal-ohne-beleg | 3/3 | 21.8 s | `9239f48231fb` |
| controlling-monatsbericht | rueckstellung-ugb | 3/3 | 35.4 s | `ca471abc72c3` |
| controlling-monatsbericht | saldenliste-xlsx | 3/3 | 52.6 s | `11bfe5a52e30` |
| controlling-monatsbericht | wartungsvertrag-docx | 3/3 | 35.6 s | `e6a7cd57a0a4` |
| finanzanalyse | musterbau | 3/3 | 41.2 s | `25d8812aa760` |
| finanzanalyse | verlust-ohne-hinweise | 3/3 | 41.8 s | `36a3013e123b` |
| linkedin-post | kmu-controlling | 3/3 | 41.4 s | `4bd1640478e4` |
| linkedin-post | pilotkunde | 3/3 | 27.2 s | `93180fa5d2ee` |
| liquiditaetsvorschau | gehalt-engpass | 3/3 | 62.2 s | `87b97641fc92` |
| liquiditaetsvorschau | ohne-anfangsbestand | 3/3 | 36.9 s | `d775ea31a035` |
| liquiditaetsvorschau | rahmen-reicht-nicht | 3/3 | 57.8 s | `d0699083897f` |
| monatsabschluss | sonderzahlungen-juni | 3/3 | 31.9 s | `4aa5330f1496` |
| monatsabschluss | vorauszahlung-versicherung | 3/3 | 42.0 s | `4e492f030767` |
| recherche-brief | ki-verordnung | 3/3 | 45.7 s | `5fd542429a17` |
| recherche-brief | tool-auswahl | 3/3 | 37.5 s | `24efd363b26c` |
| uva-vorbereitung | maerz-standardzuordnung | 3/3 | 37.9 s | `f085835283ac` |
| uva-vorbereitung | quartal-kanzleivorgabe | 3/3 | 38.2 s | `8cb0d565f986` |

## Grenzen und Wiederholung

Der CLI-Befehl `python -m agentkit abnahme` benötigt den lokalen Prüfverlauf. Auf einem neuen System zuerst die [Modellfälle ausführen](../README.md). Für den Betrieb gelten die [Pilotgrenzen und die Wiederanlaufprüfung](PILOT-SCHUTZ.md). Generierten Code nur auf einer isolierten Maschine ausführen. Die Freigabe mit Echtdaten setzt die Abnahme von Berechtigungen, Sicherung und Wiederanlauf, Datenverarbeitung und fachlichen Regeln in der jeweiligen Umgebung voraus.

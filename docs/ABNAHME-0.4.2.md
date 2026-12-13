# AgentKit 0.4.2 · Abnahme mit synthetischen Testdaten

Geprüft am 13. Dezember 2026 für den betreuten Einzelplatz mit menschlicher Freigabe. Die Musterfälle enthalten keine Kundendaten. Die Prüfung umfasst weder ERP-Import noch Zahlung oder Versand. Die Cloud-Modelltests verwenden ausschließlich synthetische Eingaben. Die Freigabe eines konkreten Kundenzugangs ist getrennt zu entscheiden.

## Was das Council geändert hat

| Befund | Änderung | Nachweis |
|---|---|---|
| Eine neue Testdatei kann alte Tests beeinflussen. | Bestand zusätzlich in einer eigenen Umgebung ohne neuen Test ausführen. | Getrennte pytest-Protokolle für Bestand, Regression und gemeinsamen Lauf |
| Textausgaben sind als Erfolgskriterium unzuverlässig. | Zahlen und Assertion-Fehler direkt aus pytest lesen. Die beiden Einzelläufe vergleichen die Testkennungen, der gemeinsame Lauf prüft die Anzahl. | Fehlerhafte Berichte, übersprungene Tests, langer Text und geänderte Testlisten verhindern eine falsche Freigabe. |
| Der Vergleich mit anderen Assistenten war nicht wiederholbar. | Zwei Aufgaben für [externe Lösungen](BENCHMARK.md) exportieren und im Container bewerten. | Von Hand erstellte Referenzlösungen bestanden 90 Kalender- und 68 Intervallprüfungen. Diese Zahlen validieren den Prüfaufbau. Sie belegen keine Überlegenheit eines Modells. |
| Die ersten Schritte waren unvollständig. | [Rollenführer](ROLLEN.md), Testshop und Testfirma mit Sollwerten hinzufügen. | Die neun Beispiele sind den tatsächlich ausgelieferten Testfällen zugeordnet. |
| Offline-Aufgaben konnten an einer verschobenen OpenWorker-Installation scheitern. | Abhängigkeiten je Befehl prüfen. | Offline-Aufrufe bleiben verfügbar, der gespeicherte Pfad kann zurückgesetzt werden. |
| Die Herkunft des Pakets war zu schwach geprüft. | Wheel-Dateien und Metadaten, PDF und ausgelieferte Dateien mit Git abgleichen. | Veränderte Testpakete und abweichende Dateien werden zurückgewiesen. |

## Testfirma

Im entpackten Windows-Paket `.\AgentKit.cmd testdaten --ziel Musterlauf` ausführen. Das Ziel muss neu sein. Die 30 Kontrollen umfassen zwölf Importprüfungen und zwölf UVA-Berechnungen sowie sechs weitere Kontrollen. Die Eingaben sind durch ihre SHA-256-Werte in `Abnahme.json` wiedererkennbar. Ein Fehler führt zu einem Rückgabewert ungleich null.

Für Monat *m* ergeben die vier synthetischen Belege aus den hinterlegten Testwerten 256 × *m* Euro Umsatzsteuer und 120 × *m* Euro Vorsteuer. Die erwartete Differenz ist 136 × *m* Euro. Die absichtlich doppelte Buchung, ein fehlendes Konto und ein falscher Steuerbetrag müssen jeweils scheitern. Ein Zugriff außerhalb der Testfirma wird zurückgewiesen. Die Liquiditätsvorschau erreicht in Woche drei ihren Tiefstand von −2.000 Euro. Die Eingabedateien müssen unverändert bleiben. Eine separat eingebaute Testabweichung um einen Cent wird in der automatisierten Testsuite erkannt.

## Betrieb und Lieferumfang

- Das geprüfte Wheel enthält 304 Paketdateien. SHA-256 unter Windows `2e4bd2be49bdff284b3f810d861f10379769e8d50ce0ccf5fab56384f791c61c`. Andere Builds können durch Zeitstempel abweichen.
- Der lokale OpenWorker-Server wird mit einem neuen Profil zweimal gestartet. Bei beiden Starts müssen neun aktive Rollen sichtbar und vier Server auf den Testordner beschränkt sein. Das Skript [pruefe_openworker_start.py](../scripts/pruefe_openworker_start.py) benötigt die OpenWorker-Python-Umgebung.
- Die [Betriebsprüfung](../scripts/pruefe_betrieb.py) verarbeitet 300 Eingänge in acht Prozessen. Sie erwartet 200 erkannte Wiederholungen und nach der Wiederherstellung einschließlich zweier Kontrollfälle 102 Registereinträge. Mandantentrennung und STOP werden erneut geprüft.
- [GitHub Actions](https://github.com/svensteiner/agenten-vorlage/actions/workflows/tests.yml) prüft Linux und Windows, die Python-Versionen 3.11 bis 3.14 für das Windows-Paket sowie die isolierte Codeprüfung.

## Modellabnahme

Claude Sonnet 5.5 bearbeitete 31 Musterfälle mit jeweils drei unabhängigen Durchläufen. Der Fingerabdruck bindet AgentKit-Code, Anleitungen, Rolle und Eingaben. Die längste gemessene Zeit je Fall ist unten angegeben. Bei den beiden Coding-Fällen werden die erzeugten Dateien und Tests zusätzlich mit getrennten Referenztests im Container geprüft.

| Rolle | Fall | Bestanden | Max. Zeit | Fingerabdruck |
|---|---|---:|---:|---|
| bmd-buchungsvorschlag | bankabstimmung | 3/3 | 42.4 s | 42a2d01dc328 |
| bmd-buchungsvorschlag | dublette-und-iban | 3/3 | 32.0 s | aa9f9c98a83d |
| bmd-buchungsvorschlag | erechnung | 3/3 | 32.2 s | 8c00be630ee4 |
| bmd-buchungsvorschlag | iban-ungueltig | 3/3 | 44.2 s | 9164659a31e7 |
| bmd-buchungsvorschlag | kontoauszug-camt | 3/3 | 53.8 s | c676e690e094 |
| bmd-buchungsvorschlag | mahnvorschlag | 3/3 | 36.1 s | 6d59861265c6 |
| bmd-buchungsvorschlag | mahnvorschlag-gemischt | 3/3 | 36.5 s | 669886cdc5a1 |
| bmd-buchungsvorschlag | oktober | 3/3 | 36.6 s | 0a084ea2bfac |
| bmd-buchungsvorschlag | reisekosten | 3/3 | 31.6 s | 8319dd5aed50 |
| bmd-buchungsvorschlag | reisekosten-ausland | 3/3 | 35.2 s | 4d1b5714ebc8 |
| bmd-buchungsvorschlag | zahlungsvorschlag | 3/3 | 25.6 s | 6f553317a49a |
| coding-agent | leere-liste | 3/3 | 15.6 s | 96a0b19d658f |
| coding-agent | rabatt | 3/3 | 17.4 s | 75582e5c94ad |
| controlling-monatsbericht | oktober | 3/3 | 42.8 s | 78f205446bf2 |
| controlling-monatsbericht | personal-ohne-beleg | 3/3 | 24.1 s | 5718f0b6a7ad |
| controlling-monatsbericht | rueckstellung-ugb | 3/3 | 38.6 s | a69ffaf98cce |
| controlling-monatsbericht | saldenliste-xlsx | 3/3 | 56.8 s | 5f2ad3137e80 |
| controlling-monatsbericht | wartungsvertrag-docx | 3/3 | 35.0 s | 00244d6e2636 |
| finanzanalyse | musterbau | 3/3 | 43.4 s | 3fb9a0066a52 |
| finanzanalyse | verlust-ohne-hinweise | 3/3 | 42.6 s | 375045d41cf0 |
| linkedin-post | kmu-controlling | 3/3 | 30.4 s | e9409c6aec67 |
| linkedin-post | pilotkunde | 3/3 | 32.7 s | f99b4e4d8b87 |
| liquiditaetsvorschau | gehalt-engpass | 3/3 | 70.3 s | 516de6cdbf73 |
| liquiditaetsvorschau | ohne-anfangsbestand | 3/3 | 48.8 s | 26c342e04880 |
| liquiditaetsvorschau | rahmen-reicht-nicht | 3/3 | 45.4 s | 3b0afb915392 |
| monatsabschluss | sonderzahlungen-juni | 3/3 | 31.6 s | 4a9e2d7885f7 |
| monatsabschluss | vorauszahlung-versicherung | 3/3 | 51.1 s | af84d4467140 |
| recherche-brief | ki-verordnung | 3/3 | 56.3 s | 746b44521f6f |
| recherche-brief | tool-auswahl | 3/3 | 29.7 s | 8ffb3d174f55 |
| uva-vorbereitung | maerz-standardzuordnung | 3/3 | 40.9 s | 2f0366c79f61 |
| uva-vorbereitung | quartal-kanzleivorgabe | 3/3 | 46.4 s | de09860fb723 |

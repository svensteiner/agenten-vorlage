# AgentKit 0.5.0 · Technische Abnahme

**13. Dezember 2026** · Windows x64, Python 3.12, OpenWorker und lokale Container unter WSL 2. Alle Geschäftsdaten sind synthetisch. Geprüft wurde der betreute Einsatz mit menschlicher Entscheidung. Das [Windows-Paket](../README.md) enthält elf Rollen und fünf Werkzeugserver mit insgesamt 18 Funktionen. Das geprüfte Wheel enthält 331 Paketdateien, SHA-256 `e22a91a57b3201d10de8a8ed8a6414d7e49664c2324d753ec35534075b19def6`. Lokale Neubauten können andere Zeitstempel haben.

## Zwei neue Prüfabläufe

| Fall | Kontrollpunkt |
|---|---|
| Eingangsrechnung | 500 Euro netto, 100 Euro Steuer und 600 Euro Gesamtbetrag. Die UID-Prüfziffer ersetzt keine Registerauskunft. |
| Bankwechsel | Abweichende IBAN führt zu einem internen Stopp. Der Bericht verlangt eine unabhängige Klärung. |
| Auftrag | 2.500 Euro Bestand plus 1.800 Euro Anfrage überschreiten den Rahmen von 4.000 Euro um 300 Euro. 900 Euro sind strittig. |
| Ausgangsrechnung | 1.100 Euro Bestand plus 600 Euro Anfrage lassen 2.300 Euro Spielraum. Offene Registerauskünfte verhindern eine Entwarnung. |

Die [Einrichtung](RISIKO.md) beschreibt Übergabe, Stichtag, Rückgabecodes und Grenzen. Authentifizierung, Fehlermeldungen, Namensabweichungen, bestätigte UID, unvollständige Registerantworten und Treffer wurden mit simulierten Antworten geprüft. Es gab keine echten Firmenabfragen. Für den Einsatz der Live-Dienste sind eine berechtigte FinanzOnline-Umgebung und ein separat vereinbarter IWG-Zugang mit Prüfung der tatsächlichen Antworten erforderlich. Keine automatische Zahlungs- oder Vertragsfreigabe. Die Leistung ist weder eine Bonitätsgarantie noch eine vollständige steuerliche Prüfung.

## Prüfverfahren

Im Windows-Lauf bestanden 698 von 702 Tests. Vier Tests für symbolische Links erforderten auf diesem Rechner zusätzliche Rechte und wurden übersprungen. Die kombinierte Zeilen- und Zweigabdeckung des Pakets betrug 96 %. Aus dem installierten Wheel bestanden 30 von 30 Testfirmen-Kontrollen. Die beiden OpenWorker-Starts bestätigten jeweils elf Rollen und fünf Werkzeugserver. Die Betriebsprüfung erkannte 200 Wiederholungen und stellte 102 Registereinträge einschließlich der Kontrollfälle wieder her.

- Der erste isolierte Start des neuen Servers scheiterte am nicht eingebundenen PDF-Paket. Die Abhängigkeit wird jetzt wie beim Dokumentenserver mitgegeben. Das Skript mit dem echten OpenWorker prüft die Werkzeugaufrufe der Rollen unabhängig von Modellantworten.
- Bei geändertem Empfänger- oder Lieferantennamen unterbleibt die externe Abfrage. Lokal gesperrte Rechnungen werden nicht abgefragt. Für Rechnungsdatei und zusätzliche Eingangsdaten werden getrennte Hashwerte ausgegeben.
- Die Testfirma wird aus zwölf Monatsdatensätzen aufgebaut. Die 30 Soll-Ist-Kontrollen umfassen drei fehlerhafte Belege, die Ordnergrenze, Liquiditätsengpass und unveränderte Eingabedateien. `.\AgentKit.cmd testdaten --ziel NeuerOrdner` speichert Eingaben und Bericht.
- Die [Betriebsprüfung](PILOT-SCHUTZ.md) simuliert 300 Einreichungen und eine Wiederherstellung. Es erfolgt kein Import. Die [Codeprüfung](CODING-AGENT.md) testet den Altstand, die Korrektur und die Bestandstests in getrennten Containern. Die [Vergleichsaufgaben](BENCHMARK.md) mit 90 und 68 Prüfungen wurden mit Referenzlösungen validiert. Ein direkter Leistungsvorsprung vor einem anderen Assistenten ist nicht belegt.
- Der vollständige [GitHub-Workflow](https://github.com/svensteiner/agenten-vorlage/actions/workflows/tests.yml) enthält auch Windows-Pakete für CPython 3.11 bis 3.14. Die Modellaufrufe sind separat und kostenpflichtig.

## Modellabnahme

Claude Haiku 5.5 hat die jüngsten 35 Serien mit jeweils drei erfolgreichen Durchläufen abgeschlossen. Die Tabelle zeigt den aktuellen Stand. Im gesamten Entwicklungsverlauf von 0.5.0 bestanden 202 von 225 Läufen. Darin enthalten sind Tests vor den Korrekturen und Wiederholungen. Die geschätzten Modellkosten für diese Entwicklungsläufe betragen 1.368 US-Dollar. Die getrennte Sonnet-Abnahme der Vorgängerversion 0.4.2 bestand 93 von 93 Läufen und kostete schätzungsweise 9,101 US-Dollar.

Zu den Vorbefunden zählten fehlende Belegpositionen, fehlende Zellbezüge, verkürzte Erläuterungen zur UVA und die missverständliche Formulierung einer verneinten Zahlungsfreigabe. Der letzte Stand wurde jeweils erneut geprüft. Drei Durchläufe pro Fall sind keine Garantie für künftige Antworten. Die Prüfung umfasst konkrete Ausgaben, Pflichtwerkzeuge, Ergebnisdateien und ausgewählte Textkriterien. Ein bestandener Durchlauf kann einzelne korrigierte Werkzeugfehler enthalten.

| Rolle | Musterfall | Ergebnis | Längster Lauf | Fingerabdruck |
|---|---|---:|---:|---|
| auftragspruefung | fakturierung | 3/3 | 17.7 s | 238f4ae59120 |
| auftragspruefung | rahmen | 3/3 | 17.3 s | f58cd5d3dc5a |
| bmd-buchungsvorschlag | bankabstimmung | 3/3 | 34.4 s | 87f554e1feef |
| bmd-buchungsvorschlag | dublette-und-iban | 3/3 | 37.6 s | 863ac8d96660 |
| bmd-buchungsvorschlag | erechnung | 3/3 | 36.7 s | 80dbc86a9a17 |
| bmd-buchungsvorschlag | iban-ungueltig | 3/3 | 55.5 s | 4bd04c5686a3 |
| bmd-buchungsvorschlag | kontoauszug-camt | 3/3 | 60.9 s | 7e651b0e1b68 |
| bmd-buchungsvorschlag | mahnvorschlag | 3/3 | 39.3 s | e5a4281cf7ee |
| bmd-buchungsvorschlag | mahnvorschlag-gemischt | 3/3 | 45.9 s | 944b3e9715ba |
| bmd-buchungsvorschlag | oktober | 3/3 | 42.9 s | 77608ae77a3e |
| bmd-buchungsvorschlag | reisekosten | 3/3 | 48.3 s | 4b5751bf547c |
| bmd-buchungsvorschlag | reisekosten-ausland | 3/3 | 49.7 s | c671a130cb6a |
| bmd-buchungsvorschlag | zahlungsvorschlag | 3/3 | 29.4 s | bf1220ea16cb |
| coding-agent | leere-liste | 3/3 | 14.3 s | 4ab1b4514158 |
| coding-agent | rabatt | 3/3 | 21.9 s | 226e91163cb2 |
| controlling-monatsbericht | oktober | 3/3 | 35.1 s | f6dbf92cb1bc |
| controlling-monatsbericht | personal-ohne-beleg | 3/3 | 32.2 s | 4e5113cada21 |
| controlling-monatsbericht | rueckstellung-ugb | 3/3 | 36.1 s | b8a368b525d0 |
| controlling-monatsbericht | saldenliste-xlsx | 3/3 | 82.5 s | acf0e2ecaf24 |
| controlling-monatsbericht | wartungsvertrag-docx | 3/3 | 27.2 s | 5935733892b6 |
| eingangsrechnung | bankwechsel | 3/3 | 19.3 s | e36be464d2eb |
| eingangsrechnung | standard | 3/3 | 18.4 s | ad8891d84c46 |
| finanzanalyse | musterbau | 3/3 | 55.9 s | c07eb02f2f26 |
| finanzanalyse | verlust-ohne-hinweise | 3/3 | 36.6 s | 943cbb552bbe |
| linkedin-post | kmu-controlling | 3/3 | 23.3 s | 8e9e94603254 |
| linkedin-post | pilotkunde | 3/3 | 21.7 s | 4a1ae33070a8 |
| liquiditaetsvorschau | gehalt-engpass | 3/3 | 59.9 s | 016587cdd778 |
| liquiditaetsvorschau | ohne-anfangsbestand | 3/3 | 73.7 s | 81bea2930f87 |
| liquiditaetsvorschau | rahmen-reicht-nicht | 3/3 | 70.7 s | 20e8ebb591f1 |
| monatsabschluss | sonderzahlungen-juni | 3/3 | 36.4 s | 601e75258ba9 |
| monatsabschluss | vorauszahlung-versicherung | 3/3 | 40.5 s | c1d8e8ac9a9e |
| recherche-brief | ki-verordnung | 3/3 | 36.7 s | 9923c1b5ec33 |
| recherche-brief | tool-auswahl | 3/3 | 39.5 s | 9a2c501b5976 |
| uva-vorbereitung | maerz-standardzuordnung | 3/3 | 42.7 s | 971036beae77 |
| uva-vorbereitung | quartal-kanzleivorgabe | 3/3 | 48.8 s | f1db8ca622ea |

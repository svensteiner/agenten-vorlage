# Abnahme AgentKit 0.6.0

## Betreuter Forderungsablauf

Die Windows-Aufgabe und die optionale OpenWorker-Rolle sind getrennt. Der tägliche Abgleich verarbeitet UTF-8-CSV lokal ohne API-Schlüssel. Die Modellabnahme nutzt ausschließlich synthetische Muster. In beiden Varianten bleiben Freigabe und Versand beim Menschen.

- Vier Musterposten ergeben 4.590,00 EUR offen und 2.750,00 EUR zum Nachfassen. Für die strittige Rechnung und die noch laufende Zusage entsteht kein Entwurf.
- Der Mehrtagestest vergleicht 1.800,00 EUR mit 1.000,00 EUR und einem anschließend fehlenden Beleg. Die Übersicht fordert zur Klärung auf. Eine Zahlung wird daraus nicht abgeleitet.
- Eigene Tests decken unter anderem Summen, Dubletten, STOP, veraltete Exporte, Konkurrenz, Wiederholung, beschädigte Listen und die lokale HTML-Ausgabe ab.
- Die Einrichtung einer echten Aufgabenplanung, Kontrolle der kundeneigenen Exportfelder, Berechtigungen und Bankabgleich bleiben Teil der Pilotabnahme. Die Testumgebung verwendet keine Kundenkonten und versendet keine Nachrichten.

## Modellabnahme

Claude Haiku 5.5 hat die jüngsten 37 Serien mit jeweils drei erfolgreichen Durchläufen abgeschlossen. Die Tabelle zeigt den aktuellen Stand. Im gesamten Entwicklungsverlauf von 0.6.0 bestanden 121 von 129 Läufen. Darin enthalten sind Tests vor den Korrekturen und Wiederholungen. Die geschätzten Modellkosten für diese Entwicklungsläufe betragen 0.841 US-Dollar.

In früheren Versuchen überschritt eine Prüfliste die Wortgrenze. Ein Buchungsvorschlag ließ Positionen aus, weil im synthetischen Material Angaben zu Lieferung, Adresse und Konto fehlten. Die Musterdaten und die Vorgabe zur Kürze wurden präzisiert. Die erwarteten Belege und Prüfkriterien blieben erhalten. Ein Beitrag scheiterte am Schreibstil, ein weiterer an einer uneindeutigen Modellbewertung. Die Anleitung schließt nun Kommentaraufrufe aus. Alle betroffenen Fälle liefen erneut. Die Serien belegen das beobachtete Verhalten unter Testbedingungen. Sie garantieren keine fehlerfreien Antworten auf fremde Eingaben.

| Rolle | Musterfall | Ergebnis | Längster Lauf | Fingerabdruck |
|---|---|---:|---:|---|
| auftragspruefung | fakturierung | 3/3 | 19.0 s | 14ed34753b79 |
| auftragspruefung | rahmen | 3/3 | 19.5 s | 7d46e3ad89ef |
| bmd-buchungsvorschlag | bankabstimmung | 3/3 | 36.1 s | 75c3b7c3de03 |
| bmd-buchungsvorschlag | dublette-und-iban | 3/3 | 42.5 s | 5a6cbdde66d3 |
| bmd-buchungsvorschlag | erechnung | 3/3 | 38.5 s | 468e1dc4f255 |
| bmd-buchungsvorschlag | iban-ungueltig | 3/3 | 46.4 s | b1bfc95cd92a |
| bmd-buchungsvorschlag | kontoauszug-camt | 3/3 | 61.5 s | a14fe65acc9b |
| bmd-buchungsvorschlag | mahnvorschlag | 3/3 | 48.7 s | 32413b6be668 |
| bmd-buchungsvorschlag | mahnvorschlag-gemischt | 3/3 | 43.2 s | 83c982ec9def |
| bmd-buchungsvorschlag | oktober | 3/3 | 42.7 s | 21c6121798bb |
| bmd-buchungsvorschlag | reisekosten | 3/3 | 35.0 s | d6a83f1680b4 |
| bmd-buchungsvorschlag | reisekosten-ausland | 3/3 | 50.0 s | e6dd0795fa99 |
| bmd-buchungsvorschlag | zahlungsvorschlag | 3/3 | 29.6 s | f7e24e784f22 |
| coding-agent | leere-liste | 3/3 | 19.1 s | d52805805cff |
| coding-agent | rabatt | 3/3 | 19.6 s | 2e901277367b |
| controlling-monatsbericht | oktober | 3/3 | 39.4 s | 661ea0393c57 |
| controlling-monatsbericht | personal-ohne-beleg | 3/3 | 25.5 s | d465d9ef40b8 |
| controlling-monatsbericht | rueckstellung-ugb | 3/3 | 34.8 s | 5b24057d67c1 |
| controlling-monatsbericht | saldenliste-xlsx | 3/3 | 69.4 s | edfa01d4f39c |
| controlling-monatsbericht | wartungsvertrag-docx | 3/3 | 33.6 s | 160984acced7 |
| eingangsrechnung | bankwechsel | 3/3 | 18.3 s | 9bb3470c01f0 |
| eingangsrechnung | standard | 3/3 | 15.9 s | a8f48bde3b45 |
| finanzanalyse | musterbau | 3/3 | 38.9 s | 6cccf60206f6 |
| finanzanalyse | verlust-ohne-hinweise | 3/3 | 38.1 s | 63e762385329 |
| forderungsagent | schutz | 3/3 | 19.1 s | 1e1c917903c8 |
| forderungsagent | tagesliste | 3/3 | 18.7 s | edbf675080d4 |
| linkedin-post | kmu-controlling | 3/3 | 31.2 s | d9972eb0b597 |
| linkedin-post | pilotkunde | 3/3 | 17.9 s | 9d47a5418f23 |
| liquiditaetsvorschau | gehalt-engpass | 3/3 | 75.0 s | d427a461f359 |
| liquiditaetsvorschau | ohne-anfangsbestand | 3/3 | 62.7 s | 0af91b2b38a5 |
| liquiditaetsvorschau | rahmen-reicht-nicht | 3/3 | 52.1 s | 6ae70cc169fe |
| monatsabschluss | sonderzahlungen-juni | 3/3 | 31.6 s | 92fb90f586fa |
| monatsabschluss | vorauszahlung-versicherung | 3/3 | 32.1 s | 052423923237 |
| recherche-brief | ki-verordnung | 3/3 | 41.2 s | 9fd08e8aae87 |
| recherche-brief | tool-auswahl | 3/3 | 40.4 s | 025f6b1df253 |
| uva-vorbereitung | maerz-standardzuordnung | 3/3 | 53.5 s | 4183eaf1080e |
| uva-vorbereitung | quartal-kanzleivorgabe | 3/3 | 40.9 s | dcf4c530e8f2 |

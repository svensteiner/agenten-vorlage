# Reisekosten

Abrechnung des Taggelds nach 24-Stunden-Regel. Jahr 2030. Inlands- und Auslandsreisen.

**Nichts ist ausgezahlt.** Die Beträge sind die steuerfreien Höchstbeträge; was tatsächlich ersetzt wird, legt der Arbeitgeber fest, und ein Mensch gibt die Auszahlung frei.

Rechtsgrundlage: ab 01.01.2025: Taggeld 30,00 je 24 h (ein Zwölftel je angefangene Stunde, nur über 3 h), Kürzung 15,00 je bezahltem Mittag- oder Abendessen, Nächtigungsgeld pauschal 17,00 ohne Beleg, Kilometergeld 0,50 je km plus 0,15 je Mitfahrer und km, steuerfrei bis 15000,00 Kilometergeld (30.000 km) je Person und Kalenderjahr (§ 26 Z 4 lit b und c EStG 1988 idF BGBl. I Nr. 144/2024; § 10 Abs. 3 und 4 RGV; LStR 2002 Rz 724; Kilometergeld LStR 2002 Rz 711 und Rz 1404; Jahresgrenze LStR 2002 Rz 711)

## Zusammenfassung

|  | Betrag |
|---|---|
| Reisen berechnet | 4 |
| Taggeld | 120,00 |
| Nächtigungsgeld pauschal | 17,00 |
| Kilometergeld | 352,90 |
| Summe steuerfrei | 489,90 |
| Offene Punkte | 2 |

## Anna Berger

| Beleg | Ziel | Land | Beginn | Ende | Dauer | Zwölftel | Kürzung Mahlzeiten | Taggeld | Nächte | km (Mitfahrer) | Kilometergeld | Steuerfrei | Hinweis |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| RK-2 | Linz | Inland | 04.03.2030 07:30 | 04.03.2030 16:10 | 8 h 40 min | 9 | 0,00 | 22,50 | – | 186 (1) | 120,90 | 143,40 |  |
| RK-3 | Graz | Inland | 11.03.2030 06:00 | 12.03.2030 18:20 | 36 h 20 min | 24 | 15,00 | 45,00 | 1 × pauschal = 17,00 | 400 (0) | 200,00 | 262,00 |  |
| RK-4 | St. Pölten | Inland | 18.03.2030 09:00 | 18.03.2030 11:45 | 2 h 45 min | 0 | 0,00 | 0,00 | – | 64 (0) | 32,00 | 32,00 | nicht länger als 3 Stunden: kein Taggeld (§ 26 Z 4 lit b EStG) |

Summe steuerfrei Anna Berger: Taggeld 67,50, Nächtigungsgeld 17,00, Kilometergeld 352,90, gesamt **437,40**

## Markus Huber

| Beleg | Ziel | Land | Beginn | Ende | Dauer | Zwölftel | Kürzung Mahlzeiten | Taggeld | Nächte | km (Mitfahrer) | Kilometergeld | Steuerfrei | Hinweis |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| RK-5 | Salzburg | Inland | 20.03.2030 08:00 | 21.03.2030 17:00 | 33 h 00 min | 21 | 0,00 | 52,50 | 1 laut Beleg | 0 (0) | 0,00 | 52,50 | 1 Nächtigung(en) laut Beleg: tatsächliche Kosten aus der Hotelrechnung, nicht pauschal |

Summe steuerfrei Markus Huber: Taggeld 52,50, Nächtigungsgeld 0,00, Kilometergeld 0,00, gesamt **52,50**

## Offene Punkte

| Zeile | Person | Ziel | Grund | Berechnet |
|---|---|---|---|---|
| reisen.csv Zeile 6 | Markus Huber | Wien | beginn: Uhrzeit fehlt ('25.03.2030'); ohne Uhrzeit wird das Taggeld nicht geschätzt | nein |
| reisen.csv Zeile 7 | Markus Huber | München | Auslandsziel DE: Uhrzeit des Grenzübertritts fehlt (Spalten grenze_hin und grenze_zurueck, bei Flügen Abflug und Ankunft in Österreich); Auslandsanteil nicht geschätzt | nein |

## Buchungsvorschlag

reisebuchungen.csv: 7 Zeilen, Summe 489,90, Prüfung wie bmd_import_pruefen bestanden. Gebucht sind nur steuerfreie Beträge; Nächtigungen laut Beleg kommen mit der Hotelrechnung.

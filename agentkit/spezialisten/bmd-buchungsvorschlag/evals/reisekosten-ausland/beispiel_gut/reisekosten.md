# Reisekosten

Abrechnung des Taggelds nach 24-Stunden-Regel. Jahr 2030. Inlands- und Auslandsreisen.

**Nichts ist ausgezahlt.** Die Beträge sind die steuerfreien Höchstbeträge; was tatsächlich ersetzt wird, legt der Arbeitgeber fest, und ein Mensch gibt die Auszahlung frei.

Rechtsgrundlage: ab 01.01.2025: Taggeld 30,00 je 24 h (ein Zwölftel je angefangene Stunde, nur über 3 h), Kürzung 15,00 je bezahltem Mittag- oder Abendessen, Nächtigungsgeld pauschal 17,00 ohne Beleg, Kilometergeld 0,50 je km plus 0,15 je Mitfahrer und km, steuerfrei bis 15000,00 Kilometergeld (30.000 km) je Person und Kalenderjahr (§ 26 Z 4 lit b und c EStG 1988 idF BGBl. I Nr. 144/2024; § 10 Abs. 3 und 4 RGV; LStR 2002 Rz 724; Kilometergeld LStR 2002 Rz 711 und Rz 1404; Jahresgrenze LStR 2002 Rz 711) | Ausland: Taggeld und Nächtigungsgeld des Ziellandes ab dem Grenzübertritt (bei Flügen Abflug und Ankunft in Österreich), nur bei mehr als 3 h im Ausland, zwei bezahlte Mahlzeiten je Abschnitt lassen ein Drittel (§ 26 Z 4 lit d und e EStG 1988; Auslandsreisesätze laut Verordnung BGBl. II Nr. 434/2001 § 1 idF BGBl. I Nr. 143/2024 (Tabelle auslandssaetze.csv); LStR 2002 Rz 725-729, 731, 1405-1405a)

## Zusammenfassung

|  | Betrag |
|---|---|
| Reisen berechnet | 4 |
| Taggeld | 165,32 |
| Nächtigungsgeld pauschal | 27,90 |
| Kilometergeld | 999,00 |
| Summe steuerfrei | 1192,22 |
| Offene Punkte | 4 |

## Jakob Moser

| Beleg | Ziel | Land | Beginn | Ende | Dauer | Zwölftel | Kürzung Mahlzeiten | Taggeld | Nächte | km (Mitfahrer) | Kilometergeld | Steuerfrei | Hinweis |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| RK-8 | Linz | Inland | 27.05.2030 07:00 | 27.05.2030 17:00 | 10 h 00 min | 10 | 0,00 | 25,00 | – | 260 (1) | 169,00 | 194,00 |  |

Summe steuerfrei Jakob Moser: Taggeld 25,00, Nächtigungsgeld 0,00, Kilometergeld 169,00, gesamt **194,00**

## Lena Gruber

| Beleg | Ziel | Land | Beginn | Ende | Dauer | Zwölftel | Kürzung Mahlzeiten | Taggeld | Nächte | km (Mitfahrer) | Kilometergeld | Steuerfrei | Hinweis |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| RK-2 | Frankfurt | DE | 06.05.2030 07:00 | 07.05.2030 18:10 | 35 h 10 min | 24 | 0,00 | 67,07 | 1 × pauschal = 27,90 | 1.420 (0) | 710,00 | 804,97 | Ausland DE 16/12 zu 35,30 = 47,07, Inland 8/12 zu 30,00 = 20,00 (LStR Rz 726) |
| RK-3 | Mailand | IT Rom und Mailand | 14.05.2030 05:00 | 15.05.2030 21:30 | 40 h 30 min | 24 | 27,07 | 53,25 | 1 laut Beleg | 0 (0) | 0,00 | 53,25 | Ausland IT Rom und Mailand 23/12 zu 40,60 = 77,82 abzüglich 27,07 für zwei bezahlte Mahlzeiten (LStR Rz 729), Inland 1/12 zu 30,00 = 2,50 (LStR Rz 726); 1 Nächtigung(en) laut Beleg: tatsächliche Kosten aus der Hotelrechnung, nicht pauschal; Mahlzeiten dem Auslandsanteil zugeordnet; wurde eine im Inlandsanteil bezahlt, dort 15,00 je Mahlzeit von Hand kürzen |
| RK-4 | Passau | DE (unter 3 h) | 21.05.2030 08:00 | 21.05.2030 16:00 | 8 h 00 min | 8 | 0,00 | 20,00 | – | 240 (0) | 120,00 | 140,00 | Auslandsanteil nicht länger als 3 Stunden: Inlandsreise (LStR Rz 726) |

Summe steuerfrei Lena Gruber: Taggeld 140,32, Nächtigungsgeld 27,90, Kilometergeld 830,00, gesamt **998,22**

## Offene Punkte

| Zeile | Person | Ziel | Grund | Berechnet |
|---|---|---|---|---|
| reisen.csv Zeile 5 | Jakob Moser | Prag | Auslandsziel CZ: Uhrzeit des Grenzübertritts fehlt (Spalten grenze_hin und grenze_zurueck, bei Flügen Abflug und Ankunft in Österreich); Auslandsanteil nicht geschätzt | nein |
| reisen.csv Zeile 7 | Jakob Moser | Oslo | Auslandsziel NO: Land nicht in der Tabelle der Auslandsreisesätze (auslandssaetze.csv); von Hand nach § 26 Z 4 lit d und e EStG und LStR Rz 1405a abrechnen | nein |
| reisen.csv Zeile 6 | Jakob Moser | Zürich | Auslandsziel CH: Grenzort? Für Schweiz gilt in Orten höchstens 15 km Luftlinie hinter der Bundesgrenze ein eigener Satz (§ 25 Abs. 3 RGV, LStR Rz 1405a); Spalte grenzort mit ja oder nein angeben | nein |
| reisen.csv Zeile 3 | Lena Gruber | Mailand | Mahlzeiten dem Auslandsanteil zugeordnet; wurde eine im Inlandsanteil bezahlt, dort 15,00 je Mahlzeit von Hand kürzen | ja |

## Buchungsvorschlag

reisebuchungen.csv: 8 Zeilen, Summe 1192,22, Prüfung wie bmd_import_pruefen bestanden. Gebucht sind nur steuerfreie Beträge; Nächtigungen laut Beleg kommen mit der Hotelrechnung.

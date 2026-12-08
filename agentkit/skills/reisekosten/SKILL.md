---
name: reisekosten
description: Rechnet Reisekosten von Dienstnehmern für Inlandsreisen exakt nach § 26 Z 4 EStG - Taggeld nach Stunden mit Kürzung für bezahlte Mahlzeiten, Nächtigungsgeld pauschal nur ohne Beleg, Kilometergeld mit Mitfahrerzuschlag und Jahresgrenze - und schreibt einen geprüften BMD-Buchungsvorschlag. Unklares wird Rückfrage, ausgezahlt wird nie.
---

# Reisekosten

Ziel: je Person die steuerfreien Höchstbeträge für Taggeld, Nächtigungsgeld und Kilometergeld,
exakt gerechnet, ein Buchungsvorschlag im BMD-Importformat und eine Liste der Rückfragen.
Gerechnet wird nur im Werkzeug `reisekosten_berechnen`.

## Eingaben

- Reisen als CSV (Strichpunkt), Kopfzeile `person;beginn;ende;ziel`, optional
  `km;mitfahrer;naechtigung_belegt;mahlzeiten_gestellt;land;belegnr`:
  - `beginn`, `ende`: Datum **mit Uhrzeit**, z. B. `04.03.2030 07:30`. Ohne Uhrzeit wird nicht
    gerechnet, sondern nachgefragt.
  - `km`: gefahrene Kilometer mit dem eigenen PKW (`182`, `182,5` oder `1.250`); `mitfahrer`: Anzahl der dienstlich notwendig
    mitgenommenen Personen.
  - `naechtigung_belegt`: leer = keine Nächtigung; `nein` = genächtigt ohne Beleg (Pauschale);
    `ja` = Hotelrechnung liegt vor (tatsächliche Kosten, nicht pauschal).
  - `mahlzeiten_gestellt`: Anzahl der vom Arbeitgeber bezahlten Mittag- und Abendessen (0 bis 2)
    je Taggeld-Abschnitt, bei mehreren Abschnitten getrennt mit `/`, z. B. `1/0`. Eine einzelne
    Zahl über 0 bei einer mehrtägigen Reise ist nicht eindeutig und wird Rückfrage.
  - `land`: bei Reisen ins Ausland das Land (z. B. `DE`). Steht es nicht da, gilt ein Ziel mit
    Ländername oder Ländercode (`München, DE`) als Ausland; sonst Inland.
  - `belegnr`: sonst vergibt das Werkzeug `RK-<Zeile>`.
- `jahr` (nur Reisen, die in diesem Jahr beginnen), `abrechnung` (`24h` Standard oder
  `kalendertag`, wenn Kollektivvertrag oder Arbeitgeber nach Kalendertagen abrechnen) und
  `konten` aus den Kanzleivorgaben:
  `taggeld=7360; naechtigung=7365; kilometergeld=7340; gegenkonto=3640; buchsymbol=SO; steuercode=0`.
  Konten, Buchungssymbol und Steuercode nie raten: fehlen sie, ohne `konten` aufrufen (dann gibt
  es keinen Buchungsvorschlag) und in die Prüfliste schreiben.

## Rechtsgrundlagen (RIS und BMF, geprüft am 08.12.2026)

- **§ 26 Z 4 lit b EStG 1988** (idF BGBl. I Nr. 144/2024, unverändert in der Fassung ab
  01.01.2027, BGBl. I Nr. 88/2026): Taggeld für Inlandsdienstreisen **bis zu 30 Euro pro Tag**;
  dauert die Reise **länger als drei Stunden**, kann für jede angefangene Stunde **ein Zwölftel**
  gerechnet werden; das volle Taggeld steht für **24 Stunden** zu; wird nach Kalendertagen
  abgerechnet, steht es für den Kalendertag zu. Bis 31.12.2024: 26,40 Euro (Fassung
  BGBl. I Nr. 108/2022).
- **LStR 2002 Rz 722–724** (BMF, Fassung 04.12.2024): grundsätzlich 24-Stunden-Regel
  (Beispiel Rz 723: Montag 14:00 bis Dienstag 15:00 = 12/12 + 1/12 = 32,50 Euro; nach
  Kalendertagen 10/12 und 12/12). Je **bezahltem Mittag- oder Abendessen** wird das Taggeld um
  **15 Euro** gekürzt (bis 2024: 13,20 Euro), **nicht unter null**. Das Werkzeug kürzt je
  Abschnitt und nie unter null. Zum Frühstück sagt Rz 724 nichts; es wird nicht gekürzt, ein
  bezahltes Frühstück nicht als Mahlzeit eingeben, sondern als Rückfrage notieren.
- **§ 26 Z 4 lit c EStG 1988**: ohne Nachweis höherer Kosten Nächtigungsgeld einschließlich
  Frühstück **bis zu 17 Euro** (bis 2024: 15 Euro). Mit Beleg werden die tatsächlichen Kosten
  ersetzt; die Hotelrechnung wird als eigener Beleg gebucht, nicht vom Werkzeug.
- **§ 26 Z 4 lit a EStG 1988** mit **§ 10 Abs. 3 und 4 RGV**: Kilometergeld höchstens in Höhe
  der Sätze der Bundesbediensteten: PKW **0,50 Euro je km** und **0,15 Euro je km für jede
  mitbeförderte Person** (ab 01.01.2025, BGBl. I Nr. 144/2024; unverändert ab 01.07.2025,
  BGBl. I Nr. 26/2025). 2023 und 2024: 0,42 Euro und 0,05 Euro (BGBl. I Nr. 205/2022).
- **Kilometergeldverordnung, BGBl. II Nr. 289/2024, § 5 Abs. 1**: höchstens für **30.000 km im
  Kalenderjahr** (laut oesterreich.gv.at/BMF auch die Grenze für den steuerfreien Ersatz durch
  den Arbeitgeber). Das Werkzeug zählt nur die Reisen in der Datei, je Person und Jahr in
  zeitlicher Reihenfolge; früher im Jahr gefahrene Kilometer kennt es nicht. Kilometer über der
  Grenze sind nicht steuerfrei, kommen nicht in den Buchungsvorschlag, sondern in die Prüfliste
  (Lohnverrechnung).
- **§ 3 Abs. 1 Z 16b EStG 1988**: Tages- und Nächtigungsgelder bei Außendienst, Fahrtätigkeit,
  Baustellen und Arbeitskräfteüberlassung sind nur steuerfrei, soweit eine lohngestaltende
  Vorschrift (§ 68 Abs. 5 Z 1 bis 6) sie vorsieht, und höchstens in Höhe des § 26 Z 4. Ob das
  zutrifft, entscheidet die Lohnverrechnung, nicht das Werkzeug.

Die Sätze stehen im Werkzeug als Tabelle mit Gültigkeitsbeginn (`SAETZE`, ab 01.01.2023 und ab
01.01.2025); maßgebend ist der Reisebeginn.

## Nicht unterstützt (immer Rückfrage, nie geschätzt)

- **Auslandsreisen**: die Auslandsreisesätze der Bundesbediensteten (§ 26 Z 4 lit d und e) liegen
  nicht als amtliche Tabelle bei.
- Reisen über eine **Satzänderung** (z. B. 31.12.2024 bis 01.01.2025) und Reisen vor 2023.
- **Motorrad und Fahrrad** (eigene Sätze seit 01.07.2025: 0,25 Euro je km, Fahrrad bis 3.000 km):
  nur PKW ist hinterlegt; solche Fahrten nicht als `km` eingeben.
- Ob überhaupt eine Dienstreise vorliegt (Mittelpunkt der Tätigkeit), Vorsteuer aus Reisekosten,
  Reisekosten des Unternehmers selbst und Kollektivvertragsregeln, die weniger vorsehen.
- Eine Reise, die sich mit einer früheren Reise derselben Person überschneidet (oft eine
  doppelte Zeile): das Taggeld wird nicht doppelt angesetzt, die spätere Zeile wird Rückfrage.
- Bei `kalendertag` ein Kalendertag mit höchstens 3 Stunden innerhalb einer mehrtägigen Reise: das
  Werkzeug setzt dafür nichts an und meldet es (Regel des Kollektivvertrags prüfen).

## Ablauf

1. `reisekosten_berechnen` mit dem vollständigen Pfad der Reisen-CSV, `jahr`, `abrechnung` und
   `konten` aufrufen. Das Werkzeug schreibt `reisekosten.md` und (mit Konten)
   `reisebuchungen.csv` in den Ordner der Reisen und prüft die Buchungen wie
   `bmd_import_pruefen`. Beträge nie selbst rechnen, runden oder ergänzen.
2. Jeden Eintrag unter `offene_punkte` mit Person, Ziel, Grund und wer es klären muss in die
   Prüfliste übernehmen (Dienstnehmer: Uhrzeit, Belege; Lohnverrechnung: Ausland, Jahresgrenze,
   Satzänderung). Nächtigungen laut Beleg: Hotelrechnung als eigenen Beleg buchen lassen.
3. Steht unter `buchungen` `passed` false, die Meldungen in die Prüfliste; die Datei nicht von
   Hand ändern.

## Ergebnis

Kurz berichten: Anzahl berechneter Reisen, Summe steuerfrei je Person und gesamt, Anzahl offener
Punkte, Pfad des Buchungsvorschlags und dass nichts ausgezahlt ist.

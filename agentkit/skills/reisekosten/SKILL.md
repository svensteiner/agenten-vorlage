---
name: reisekosten
description: Rechnet Reisekosten von Dienstnehmern für Inlands- und Auslandsreisen exakt nach § 26 Z 4 EStG - Taggeld nach Stunden (im Ausland ab dem Grenzübertritt mit dem amtlichen Satz des Ziellandes) mit Kürzung für bezahlte Mahlzeiten, Nächtigungsgeld pauschal nur ohne Beleg, Kilometergeld mit Mitfahrerzuschlag und Jahresgrenze - und schreibt einen geprüften BMD-Buchungsvorschlag. Unklares wird Rückfrage, ausgezahlt wird nie.
---

# Reisekosten

Ziel: je Person die steuerfreien Höchstbeträge für Taggeld, Nächtigungsgeld und Kilometergeld,
exakt gerechnet, ein Buchungsvorschlag im BMD-Importformat und eine Liste der Rückfragen.
Gerechnet wird nur im Werkzeug `reisekosten_berechnen`.

## Eingaben

- Reisen als CSV (Strichpunkt), Kopfzeile `person;beginn;ende;ziel`, optional
  `km;mitfahrer;naechtigung_belegt;mahlzeiten_gestellt;land;grenze_hin;grenze_zurueck;grenzort;belegnr`:
  - `beginn`, `ende`: Datum **mit Uhrzeit**, z. B. `04.03.2030 07:30`. Ohne Uhrzeit wird nicht
    gerechnet, sondern nachgefragt.
  - `km`: gefahrene Kilometer mit dem eigenen PKW (`182`, `182,5` oder `1.250`); `mitfahrer`: Anzahl der dienstlich notwendig
    mitgenommenen Personen.
  - `naechtigung_belegt`: leer = keine Nächtigung; `nein` = genächtigt ohne Beleg (Pauschale);
    `ja` = Hotelrechnung liegt vor (tatsächliche Kosten, nicht pauschal).
  - `mahlzeiten_gestellt`: Anzahl der vom Arbeitgeber bezahlten Mittag- und Abendessen (0 bis 2)
    je Taggeld-Abschnitt, bei mehreren Abschnitten getrennt mit `/`, z. B. `1/0`. Eine einzelne
    Zahl über 0 bei einer mehrtägigen Reise ist nicht eindeutig und wird Rückfrage. Bei
    Auslandsreisen zählen die Abschnitte ab dem Grenzübertritt.
  - `land`: bei Reisen ins Ausland das Zielland als ISO-Code oder deutscher Name (`DE`,
    `Deutschland`). Steht es nicht da, gilt ein Ziel mit Ländername oder Ländercode
    (`München, DE`) als Ausland ohne Land und wird Rückfrage; sonst Inland.
  - `grenze_hin`, `grenze_zurueck`: Datum und Uhrzeit des Grenzübertritts hin und zurück; bei
    Flugreisen Abflug vom und Ankunft am österreichischen Flughafen. Fehlen sie bei einer
    Auslandsreise, wird nachgefragt.
  - `grenzort`: `ja`, wenn der Einsatzort höchstens 15 km Luftlinie hinter der Bundesgrenze liegt,
    sonst `nein`. Nur nötig für Länder mit eigenem Grenzortsatz (DE, IT, CH, CZ, SI, HU); fehlt
    die Angabe dort, wird nachgefragt.
  - `belegnr`: sonst vergibt das Werkzeug `RK-<Zeile>`.
- `jahr` (nur Reisen, die in diesem Jahr beginnen), `abrechnung` (`24h` Standard oder
  `kalendertag`, wenn Kollektivvertrag oder Arbeitgeber nach Kalendertagen abrechnen) und
  `konten` aus den Kanzleivorgaben:
  `taggeld=7360; naechtigung=7365; kilometergeld=7340; gegenkonto=3640; buchsymbol=SO; steuercode=0`.
  Konten, Buchungssymbol und Steuercode nie raten: fehlen sie, ohne `konten` aufrufen (dann gibt
  es keinen Buchungsvorschlag) und in die Prüfliste schreiben.

## Rechtsgrundlagen (RIS und BMF-Findok, selbst geöffnet am 08.12.2026)

- **§ 26 Z 4 lit b EStG 1988** (RIS, Fassung gültig ab 01.01.2025 idF BGBl. I Nr. 144/2024,
  Wortlaut von lit b bis e unverändert in der Fassung ab 01.01.2027 idF BGBl. I Nr. 88/2026):
  Taggeld für Inlandsdienstreisen **bis zu 30 Euro pro Tag**; dauert die Reise **länger als
  drei Stunden**, kann für jede angefangene Stunde **ein Zwölftel** gerechnet werden; das volle
  Taggeld steht für **24 Stunden** zu, bei Abrechnung nach Kalendertagen für den Kalendertag.
  Bis 2024 **26,40 Euro** (RIS, Fassung 20.07.2022 bis 09.10.2024 idF BGBl. I Nr. 108/2022).
- **LStR 2002 Rz 722–724** (Findok, Fassung 04.12.2024, unverändert in der Fassung vom
  18.12.2025): grundsätzlich 24-Stunden-Regel (Beispiel Rz 723: Montag 14:00 bis Dienstag 15:00
  = 12/12 + 1/12 = 32,50 Euro; nach Kalendertagen 10/12 und 12/12). Je **bezahltem Mittag- oder
  Abendessen** wird das Taggeld um **15 Euro** gekürzt (bis 2024: 13,20 Euro), **nicht unter
  null** (Rz 724). Zum Frühstück sagt Rz 724 nichts; es wird nicht gekürzt, ein bezahltes
  Frühstück nicht als Mahlzeit eingeben, sondern als Rückfrage notieren.
- **§ 26 Z 4 lit c EStG 1988** und **LStR 2002 Rz 731**: ohne Nachweis höherer Kosten
  Nächtigungsgeld einschließlich Frühstück **bis zu 17 Euro** (bis 2024: 15 Euro). Mit Beleg
  werden die tatsächlichen Kosten ersetzt; die Hotelrechnung wird als eigener Beleg gebucht.
- **§ 26 Z 4 lit a EStG 1988** mit **§ 10 Abs. 3 und 4 RGV** und **LStR 2002 Rz 1404**:
  Kilometergeld PKW **0,50 Euro je km** und **0,15 Euro je km für jede mitbeförderte Person**
  (ab 01.01.2025); vom 01.01.2011 bis 31.12.2024 0,42 Euro und 0,05 Euro.
- **LStR 2002 Rz 711 und 712** (Findok, Fassung 18.12.2025; VwGH 19.05.2005, 2001/15/0088):
  Kilometergeld ist höchstens für **30.000 km im Kalenderjahr** nicht steuerbar; die Grenze gilt
  in Euro (30.000 km × PKW-Satz, ab 2025 also 15.000 Euro, bis 2024 12.600 Euro), und **die
  Mitfahrerzuschläge erhöhen sie nicht**. Das Werkzeug zählt nur die Reisen in der Datei, je
  Person und Jahr in zeitlicher Reihenfolge; früher im Jahr gezahltes Kilometergeld kennt es
  nicht. Der Betrag über der Grenze ist nicht steuerfrei, kommt nicht in den Buchungsvorschlag,
  sondern in die Prüfliste (Lohnverrechnung).
- **§ 26 Z 4 lit d und e EStG 1988**: Taggeld für Auslandsdienstreisen bis zum täglichen
  Höchstsatz der Auslandsreisesätze der Bundesbediensteten, ein Zwölftel je angefangene Stunde bei
  mehr als drei Stunden, volles Taggeld für 24 Stunden oder den Kalendertag; ohne Nachweis
  höherer Kosten das Nächtigungsgeld der Höchststufe.
- **Verordnung BGBl. II Nr. 434/2001 § 1** (Reisezulagen für Dienstverrichtungen im Ausland,
  RIS, idF BGBl. I Nr. 143/2024; bis 31.12.2024 Spalte Gebührenstufe 3) und **LStR 2002
  Rz 1405**: die Sätze je Land in `auslandssaetze.csv`. Eingetragen sind nur die Länder, deren
  Werte aus dem amtlichen Text abgeschrieben und gegen beide Fassungen und Rz 1405 geprüft sind:
  BE (Brüssel), CH (Grenzorte), CZ (Grenzorte), DE (Grenzorte), ES, FR (Paris und Straßburg),
  GB (London), HR, HU (Budapest, Grenzorte), IT (Rom und Mailand, Grenzorte), LI, LU, NL, PL,
  SI (Grenzorte), SK (Preßburg), US (New York und Washington). Jede Zeile nennt ihre Fundstelle.
- **LStR 2002 Rz 725–729**: Auslandssatz ab dem **Grenzübertritt**, nur wenn der Aufenthalt im
  Ausland **länger als drei Stunden** dauert, sonst ist die ganze Reise eine Inlandsreise (Rz 726);
  für die Gesamtreisezeit abzüglich der Auslandszwölftel steht das Inlandstaggeld zu (Beispiel
  Rz 726: Wien–Frankfurt 16/12 Ausland, 8/12 Inland); bei **Flugreisen** zählen Abflug und
  Ankunft am inländischen Flughafen (Rz 728); bei Durchreise durch mehrere Staaten gilt das Land,
  in das die Reise führt (Rz 727). **Mahlzeiten im Ausland** (Rz 729): ein bezahltes
  Geschäftsessen je Abschnitt kürzt nicht, zwei Geschäftsessen oder volle Verpflegung lassen
  **ein Drittel** des Auslandssatzes. **Rz 1405a**: Grenzorte sind Orte höchstens 15 km Luftlinie
  hinter der Bundesgrenze (§ 25 Abs. 3 RGV).
- **§ 3 Abs. 1 Z 16b EStG 1988**: Tages- und Nächtigungsgelder bei Außendienst, Fahrtätigkeit,
  Baustellen und Arbeitskräfteüberlassung sind nur steuerfrei, soweit eine lohngestaltende
  Vorschrift (§ 68 Abs. 5 Z 1 bis 6) sie vorsieht, und höchstens in Höhe des § 26 Z 4. Ob das
  zutrifft, entscheidet die Lohnverrechnung, nicht das Werkzeug.

Die Inlandssätze stehen im Werkzeug als Tabelle mit Gültigkeitsbeginn (`SAETZE`, ab 01.01.2023
und ab 01.01.2025), die Auslandssätze in `auslandssaetze.csv`; maßgebend ist der Reisebeginn.

## Nicht unterstützt (immer Rückfrage, nie geschätzt)

- **Länder, die nicht in `auslandssaetze.csv` stehen**: die Regel „nächstgelegenes Land“ der
  Rz 1405a wendet das Werkzeug nicht an.
- **Auslandsreisen ohne Uhrzeit des Grenzübertritts** und Ziele in Ländern mit Grenzortsatz ohne
  Angabe `grenzort`.
- Bei `kalendertag` ein Kalendertag im Ausland mit höchstens 3 Stunden innerhalb einer
  mehrtägigen Reise.
- Eine im **Inlandsanteil** einer Auslandsreise bezahlte Mahlzeit: das Werkzeug ordnet Mahlzeiten
  dem Auslandsanteil zu und meldet das als offenen Punkt.
- Reisen über eine **Satzänderung** (z. B. 31.12.2024 bis 01.01.2025) und Reisen vor 2023.
- **Motorrad und Fahrrad** (eigene Sätze laut Rz 1404 und § 10 Abs. 3 und 5 RGV): nur PKW ist
  hinterlegt; solche Fahrten nicht als `km` eingeben.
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
   `bmd_import_pruefen`. Beträge nie selbst rechnen, runden oder ergänzen, auch keinen
   Auslandssatz aus dem Gedächtnis.
2. Jeden Eintrag unter `offene_punkte` mit Person, Ziel, Grund und wer es klären muss in die
   Prüfliste übernehmen (Dienstnehmer: Uhrzeit, Grenzübertritt, Grenzort, Belege;
   Lohnverrechnung: Land ohne Satz, Jahresgrenze, Satzänderung). Nächtigungen laut Beleg:
   Hotelrechnung als eigenen Beleg buchen lassen.
3. Steht unter `buchungen` `passed` false, die Meldungen in die Prüfliste; die Datei nicht von
   Hand ändern.

## Ergebnis

Kurz berichten: Anzahl berechneter Reisen, Summe steuerfrei je Person und gesamt, Anzahl offener
Punkte, Pfad des Buchungsvorschlags und dass nichts ausgezahlt ist.

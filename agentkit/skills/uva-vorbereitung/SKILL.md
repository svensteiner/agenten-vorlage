---
name: uva-vorbereitung
description: Umsatzsteuervoranmeldung (Formular U 30, Österreich) aus buchungen.csv vorbereiten - Kennzahlen, Zahllast oder Gutschrift, offene Punkte; nur Vorbereitung, keine Abgabe.
---

# UVA-Vorbereitung (U 30)

Die UVA wird **gerechnet, nicht geschätzt**: jede Kennzahl, die Zahllast und die Liste der
Buchungen ohne Zuordnung kommen aus `uva_berechnen`. Das Modell erklärt, ordnet ein und meldet
offene Punkte. Abgegeben wird über FinanzOnline von der Kanzlei, nie von diesem Coworker.

## Eingaben im Mandantenordner

- `buchungen.csv` im BMD-Importformat wie im Skill `bmd-import`
  (`satzart;konto;gkonto;belegnr;belegdatum;buchsymbol;buchcode;prozent;steuercode;betrag;steuer;text`).
  Gebraucht werden `konto`, `gkonto`, `belegnr`, `belegdatum`, `buchcode`, `prozent`, `steuercode`,
  `betrag`, `steuer`.
- Optional `zuordnung.csv`, die Kanzleivorgabe Steuercode → Kennzahl:
  `steuercode;prozent;bemessung;steuer;vorsteuer;bezeichnung`
  - `prozent`: Steuersatz der Zeile oder `*` für jeden Satz.
  - `bemessung`: Kennzahlen, in die der Nettobetrag geht, mit `+` verbunden (z. B. `000+022`).
  - `steuer`: Kennzahl der Umsatz- bzw. Erwerbsteuer; `vorsteuer`: Kennzahl der abziehbaren Vorsteuer.
  - Alle drei leer: Steuercode ist nicht UVA-relevant (Zahlungen, Lohn).
  - Zeilen mit `#` am Anfang sind Kommentare.
- Ohne `zuordnung.csv` gilt `standardzuordnung.csv` neben diesem Skill. Sie ist **üblich, mit der
  Kanzlei abzustimmen**: Steuercodes sind in jeder BMD-Installation anders, die Kanzleivorgabe geht vor.
  Sie ist eine eigene Nummerierung, keine BMD-Standardcodes: Steuercode 3 ist hier die
  innergemeinschaftliche Lieferung (KZ 017), in BMD laut Handbuch-Auszügen nicht abzugsfähige
  Vorsteuer (KZ 062); auch 4, 5 und 7 weichen ab (dort Ausfuhr 5, ig. Lieferung 7, ig. Erwerb 9).
  Fundstellen in `ntcs-import.md` des Skills `bmd-import`.
- **Bestätigung beim ersten Lauf**: Liegt keine `zuordnung.csv` im Mandantenordner, meldet das
  Werkzeug `standardzuordnung: true` und als ersten Hinweis „Standardzuordnung verwendet …“. Dann
  vor dem Bericht einmal fragen, ob die Steuercodes der Kanzlei der Standardzuordnung entsprechen
  (Steuercode 3 ausdrücklich nennen, dazu 4, 5 und 7). Ohne Bestätigung, auch in Läufen ohne Rückfragen, den Bericht
  trotzdem schreiben, den Hinweis unter „Hinweise“ übernehmen (ohne den Dateipfad) und unter „Offene Punkte“
  festhalten: Standardzuordnung nicht bestätigt, Kanzlei gleicht die Steuercodes ab. Bestätigt die
  Kanzlei ihre Codes, legt sie sie als `zuordnung.csv` in den Mandantenordner; dann entfällt die Frage.

## Wie gerechnet wird

- Zeitraum `MM.JJJJ` (Monat) oder `Q1.JJJJ` (Quartal); maßgeblich ist das Belegdatum
  (Sollbesteuerung). Istbesteuerung oder ein abweichendes Leistungsdatum ist ein Hinweis an die Kanzlei.
- `betrag` ist brutto, `steuer` die darin enthaltene Steuer, Nettobetrag = betrag − steuer.
  Ausnahme Übergang der Steuerschuld und innergemeinschaftlicher Erwerb (KZ 057, 048, 044, 032,
  072, 125, 073, 008, 088): die Rechnung hat keine Umsatzsteuer, `betrag` ist netto und `steuer` die
  selbst berechnete Steuer. Welche Steuercodes netto gebucht sind, ergibt sich allein aus der
  Zuordnung; `bmd_import_pruefen` liest dieselbe Zuordnung (Parameter `zuordnung`, sonst die
  Standardzuordnung) und prüft diese Zeilen ebenfalls netto. Beide Werkzeuge mit derselben
  `zuordnung.csv` aufrufen, dann urteilen sie gleich.
- Vorzeichen: Erlös im Haben und Aufwand im Soll zählen positiv, Gutschriften, Stornos und negative
  Beträge mindern. Maßgeblich ist das Sachkonto (nicht EKR-Klasse 2 oder 3).
- Je Zeile: Steuer = Bemessungsgrundlage × Satz, Abweichung höchstens 0,01 EUR, sonst Plausibilität.
- Ergibt eine Kennzahl rechnerisch einen negativen Betrag (Gutschriften, Stornos), wird sie laut BMF
  („Entgeltsänderungen in der Umsatzsteuervoranmeldung“) mit 0 eingetragen; KZ 000 bzw. 070 enthält den
  negativen Teil dann nicht. Umsatzsteuer wird über KZ 090 berichtigt, Vorsteuer über KZ 067. Bei
  KZ 063, 067 und 090 zählt das Vorzeichen der Wirkung auf die Zahllast: weniger Vorsteuer steht in
  KZ 067 positiv. Das Werkzeug tut das und meldet es als offenen Punkt.
- Ein Steuercode, der laut Zuordnung nicht UVA-relevant ist, aber Steuer trägt, wird nicht still
  weggelassen, sondern als Buchung ohne Zuordnung gemeldet.
- BMF-Prüfungen: Summe der Steuersatz-Kennzahlen = KZ 000 + 001 − 021 − steuerfreie Umsätze;
  Erwerbe nach Sätzen = KZ 070 − 071; Vorsteuer 066/082/087/089 nicht höher als 057/048/044/032;
  KZ 065 nur mit KZ 070; KZ 124/125 erst ab 07/2026.
- KZ 095 = Umsatzsteuer − abziehbare Vorsteuer: positiv Zahllast, negativ Gutschrift (Überschuss).
  Fällig am 15. des zweitfolgenden Monats nach dem Zeitraum.

## Kennzahlen (Formular U 30, Stand 2026)

4,9 % gilt für Umsätze ab 01.07.2026 (BGBl. I Nr. 37/2026); KZ 124 und 125 laut BMF
„Dokumentenversion Umsatzsteuervoranmeldung ab 7/2026“ (Stand 08.07.2026) und „UVA-Struktur ab
UVA-Zeitraum 7/2026“. Die Standardzuordnung führt Steuercode 1 bzw. 5 mit 4,9 % auf KZ 124 bzw. 125.

| KZ | Bedeutung |
|---|---|
| 000 | Lieferungen und sonstige Leistungen inkl. Anzahlungen, ohne Eigenverbrauch, netto |
| 001 | Eigenverbrauch |
| 021 | darin enthaltene Umsätze, deren Steuerschuld auf den Empfänger übergeht (z. B. Bauleistungen) |
| 011 / 012 / 015 | steuerfrei mit Vorsteuerabzug: Ausfuhr, Lohnveredelung, § 6 Abs. 1 Z 2 bis 6 |
| 017 / 018 | innergemeinschaftliche Lieferungen / neue Fahrzeuge |
| 019 / 016 / 020 | steuerfrei ohne Vorsteuerabzug: Grundstücke, Kleinunternehmer, übrige (mit Ziffer) |
| 022 / 124 / 029 / 006 / 037 | steuerpflichtig 20 % / 4,9 % (ab 07/2026) / 10 % / 13 % / 19 % (Jungholz, Mittelberg) |
| 052 / 007 | Zusatzsteuer pauschalierte Land- und Forstwirtschaft 10 % / 7 % |
| 056 | Steuerschuld nach § 11 Abs. 12 und 14, § 16 Abs. 2, Art. 7 Abs. 4 |
| 057 / 066 | Übergang der Steuerschuld § 19 Abs. 1 zweiter Satz, 1c, 1e, Art. 25 Abs. 5: Steuer / Vorsteuer |
| 048 / 082 | Bauleistungen § 19 Abs. 1a: Steuer / Vorsteuer |
| 044 / 087 | § 19 Abs. 1b (Sicherungs-, Vorbehaltseigentum, Zwangsversteigerung): Steuer / Vorsteuer |
| 032 / 089 | § 19 Abs. 1d (Schrott, Metalle, Laptops, Gas, Strom u. a.): Steuer / Vorsteuer |
| 070 / 071 | innergemeinschaftliche Erwerbe / davon steuerfrei |
| 072 / 125 / 073 / 008 / 088 | Erwerbe zu 20 % / 4,9 % / 10 % / 13 % / 19 % |
| 060 | Vorsteuern ohne die gesondert anzuführenden |
| 061 / 083 | Einfuhrumsatzsteuer entrichtet / auf dem Abgabenkonto verbucht |
| 065 | Vorsteuern aus innergemeinschaftlichem Erwerb |
| 064 | Vorsteuern für innergemeinschaftliche Lieferungen neuer Fahrzeuge |
| 062 / 063 / 067 | nicht abzugsfähig (§ 12 Abs. 3) / Berichtigung § 12 Abs. 10, 11 / Berichtigung § 16 |
| 090 | sonstige Berichtigungen |
| 095 | Vorauszahlung (Zahllast) bzw. Überschuss (Gutschrift) |

Bedeutungen nach Formular U 30 und Ausfüllhilfe U 30a des BMF (Fassung 2026), in eigenen Worten.

## Bericht `uva.md`

1. Überschrift mit Unternehmen und Zeitraum, Fälligkeit, Satz „Vorbereitung, keine Abgabe".
2. Kennzahlentabelle: `tabelle_md` des Werkzeugs unverändert übernehmen, darunter Zahllast oder
   Gutschrift.
3. Erläuterung in wenigen Punkten: jede Zeile aus `minderungen` (Gutschrift, Storno) mit Beleg,
   Text und Kennzahl, die sie mindert; Erwerbe, Übergang der Steuerschuld, Zeilen außerhalb des
   Zeitraums. Keine eigenen Beträge errechnen.
4. `## Offene Punkte`, sobald das Werkzeug welche meldet: je Punkt Beleg, Betrag, was fehlt und wer es
   klärt (Kanzlei: Zuordnung ergänzen, Steuercode korrigieren).
5. Hinweise: Zuordnung (Standard mit dem Satz „Standardzuordnung verwendet …“ oder Kanzleivorgabe),
   Rechnungsmerkmale nach § 11 UStG aus der Buchungsdatei nicht prüfbar.

Nicht im Bericht: Werkzeugnamen, Arbeitsschritte, Steuer- oder Rechtsberatung, die Behauptung,
die UVA sei abgegeben.

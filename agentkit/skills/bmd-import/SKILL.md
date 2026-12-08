---
name: bmd-import
description: Buchungen als BMD-NTCS-Importdatei (Semikolon-CSV) schreiben, die die Prüfung bmd_import_pruefen ohne Fehler besteht.
---

# BMD-Importdatei

Kopfzeile (Reihenfolge so verwenden, außer die Kanzlei gibt ihre eigene Importdefinition vor):

`satzart;konto;gkonto;belegnr;belegdatum;buchsymbol;buchcode;prozent;steuercode;betrag;steuer;text`

Regeln je Zeile:
- `satzart` 0 für eine Finanzbuchung.
- `konto` ist das Konto, auf das sich `buchcode` und `betrag` beziehen; `gkonto` das Gegenkonto.
  Eingangsrechnung: konto = Aufwand oder Anlage, gkonto = Lieferant. Ausgangsrechnung:
  konto = Kunde, gkonto = Erlös. Bank: konto = Aufwand oder Ertrag, gkonto = Bankkonto.
- `buchcode` 1 = Soll, 2 = Haben.
- `betrag` brutto, positiv, Dezimalkomma ohne Tausenderpunkt: `1200,00`.
- `prozent` Steuersatz (in Österreich 0, 4,9, 10, 13, 20; 4,9 % erst für Umsätze ab 01.07.2026),
  mit Dezimalkomma; `steuer` = brutto x Satz / (100 + Satz), auf zwei Stellen gerundet.
  Ohne Steuer: prozent 0, steuer 0,00.
- Ausnahme Übergang der Steuerschuld (Reverse Charge, Bauleistungen) und innergemeinschaftlicher
  Erwerb: die Rechnung hat keine Umsatzsteuer, `betrag` ist **netto** und `steuer` = netto x Satz / 100.
  Welche Steuercodes das sind, steht in der Kanzleivorgabe `zuordnung.csv` (ohne sie in der
  Standardzuordnung des Skills `uva-vorbereitung`: Codes 5, 6 und 7). Dieselbe Datei als
  `zuordnung` an `bmd_import_pruefen` übergeben, dann prüft es diese Zeilen netto wie `uva_berechnen`.
- `steuercode` und `buchsymbol` nur aus der Kanzleivorgabe im Workspace, nie raten. Die
  Standardzuordnung ist keine BMD-Codeliste (Steuercode 3 ist dort die ig. Lieferung, in BMD laut
  Handbuch-Auszügen nicht abzugsfähige Vorsteuer; auch 4, 5 und 7 weichen ab). Meldet `bmd_import_pruefen`
  `standardzuordnung: true`, beim ersten Lauf für den Mandanten fragen, ob die Codes der Kanzlei
  passen; ohne Bestätigung den Satz aus `zuordnung` („Standardzuordnung verwendet …“) in die
  Prüfliste übernehmen.
- `belegdatum` TT.MM.JJJJ.
- `text` kurz und konkret (Lieferant + Leistung), höchstens 40 Zeichen (länger kürzt BMD), keine Semikolons.
- Ein Beleg mit mehreren Steuersätzen bekommt eine Zeile je Satz, gleiche Belegnummer.
- Keine Zeile doppelt; kein Beleg, der in der Prüfliste steht.

Datei als UTF-8 ohne Kommentarzeilen, eine Buchung pro Zeile. Geprüft wird sie im Lauf mit dem
Werkzeug `bmd_import_pruefen` und vor dem Import mit `agentkit bmd-pruefen buchungen.csv`
(mit Kanzleizuordnung `--zuordnung zuordnung.csv`) - beide führen dieselbe Prüfung aus (die
Kommandozeile ohne `--zuordnung` mit der Standardzuordnung).

Feldgrenzen, die Bedeutung der Steuercodes in NTCS und die Checkliste für den ersten Testimport
stehen in `ntcs-import.md` neben dieser Datei. Kommt eine Kanzlei zum ersten Mal, die Checkliste
in die Prüfliste übernehmen. Zwei verschiedene Belege nie mit derselben Belegnummer direkt
hintereinander auf demselben Konto: BMD fasst sie sonst zu einer Splittbuchung zusammen.

---
name: bmd-import
description: Buchungen als BMD-NTCS-Importdatei (Semikolon-CSV) schreiben, die die Importprüfung "agentkit bmd check" ohne Fehler besteht.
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
- `prozent` Steuersatz (in Österreich 0, 10, 13, 20); `steuer` = brutto x Satz / (100 + Satz),
  auf zwei Stellen gerundet. Ohne Steuer: prozent 0, steuer 0,00.
- `steuercode` und `buchsymbol` nur aus der Kanzleivorgabe im Workspace, nie raten.
- `belegdatum` TT.MM.JJJJ.
- `text` kurz und konkret (Lieferant + Leistung), höchstens 60 Zeichen, keine Semikolons.
- Ein Beleg mit mehreren Steuersätzen bekommt eine Zeile je Satz, gleiche Belegnummer.
- Keine Zeile doppelt; kein Beleg, der in der Prüfliste steht.

Datei als UTF-8 ohne Kommentarzeilen, eine Buchung pro Zeile. Geprüft wird sie im Lauf mit dem
Werkzeug `check_bmd_import` und vor dem Import mit `agentkit bmd check buchungen.csv` - beide
führen dieselbe Prüfung aus.

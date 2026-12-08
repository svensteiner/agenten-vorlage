# BMD NTCS: Feldgrenzen und erster Testimport

Referenz zum Skill bmd-import. Hält fest, was BMD beim Einlesen der Importdatei verlangt und was
die Kanzlei beim ersten Import prüfen muss. Keine Steuerberatung; BMD veröffentlicht keine aktuelle
Spezifikation, die Angaben folgen den unten genannten Quellen. Die Importdefinition der Kanzlei
geht immer vor.

## Feldgrenzen

| Feld | Grenze | Folge bei Verstoß |
|---|---|---|
| `belegnr` | höchstens 9 Ziffern | BMD lehnt die Zeile ab |
| `buchsymbol` | NTCS 1 bis 4 Zeichen, BMD 5.5 1 bis 2, nur `A-Z` und `0-9` | Zeile abgelehnt |
| `text` | 40 Zeichen (dvo-Handbuch BuErf) | BMD kürzt den Text |
| `betrag`, `steuer` | Dezimalkomma, zwei Nachkommastellen, kein Tausenderpunkt, höchstens 13 Stellen vor dem Komma | Formatfehler |
| `prozent` | ganze Zahl oder Dezimalkomma; der dvo-Import erlaubt nur zwei Ziffern, `4,9` dort vorher testen | Satz falsch oder abgelehnt |
| `belegdatum` | NTCS `TT.MM.JJJJ`, BMD 5.5 `JJJJMMTT` | Datum falsch gelesen |

In `text` keine Semikolons, Anführungszeichen, Tabulatoren oder Zeilenumbrüche. Umlaute, ß und €
nur, wenn der Zeichensatz der Datei mit der Importdefinition übereinstimmt (BMD liest häufig
Windows-1252; UTF-8 mit der Kanzlei abklären).

## Was BMD beim Einlesen zusammenfasst

- **Splittbuchung**: Folgen zwei Zeilen mit gleichem `konto`, gleicher `belegnr` und gleichem
  `belegdatum` direkt aufeinander, fasst BMD sie zu einer Buchung zusammen. Das ist für einen Beleg
  mit mehreren Steuersätzen gewollt, für zwei verschiedene Belege nie: dann verschiedene
  Belegnummern vergeben.
- **Belegnummernkontrolle**: NTCS prüft standardmäßig, dass eine Belegnummer je Buchungssymbol
  nur einmal vorkommt, auch über mehrere Importdateien desselben Wirtschaftsjahres.

## Steuercodes und Vorzeichen: mit der Kanzlei klären

- Die Steuercodes haben in NTCS und BMD 5.5 verschiedene Bedeutung. Laut „Das Buchenprogramm in
  NTCS“ (Anhang A) steht in NTCS Code 1 für Umsatzsteuer (KZ 022/029/006), 2 für Vorsteuer und
  3 für nicht abzugsfähige Vorsteuer nach § 12 Abs. 3 UStG (KZ 062); in BMD 5.5 ist 3 die
  Soll-Umsatzsteuer. Das dvo „Handbuch BuErf-Import Fibu“ (Stand 05.10.2021, Kapitel 9,
  https://dvo.at/PDF/ReleaseNotes/Handbuch_BuErf_Import_Fibu_(BMD_BuErf-Modul)_05102021.pdf) führt
  für das BMD-Format BuErf 3 als „Berichtigung der VSt (gemäß § 12 Abs. 3 iVm Abs. 4 und 5)“, also
  ebenfalls KZ 062, für Ausfuhr, ig. Lieferung und ig. Erwerb aber 5, 7 und 9, nicht die Codes der
  Standardzuordnung unten (4, 3 und 5). BMD selbst veröffentlicht keine Steuercode-Liste (die
  öffentlichen technischen Dokumentationen auf bmd.com enthalten keine), und jede Installation kann
  die Codes umstellen. Ein falsch gelesener Code verschiebt Erlöse in die falsche UVA-Kennzahl.
  Codes deshalb nur aus der Kanzleivorgabe, nie aus einer Standardliste übernehmen.
- **Standardzuordnung von agentkit**: `standardzuordnung.csv` des Skills uva-vorbereitung ist eine
  eigene Nummerierung, keine BMD-Standardcodes. Dort steht 3 für die innergemeinschaftliche
  Lieferung (KZ 017); in einer BMD-Installation mit den oben genannten Codes wäre 3 KZ 062. Weil
  sich keine Liste eindeutig belegen lässt, wird nichts angeglichen: `uva_berechnen` und
  `bmd_import_pruefen` melden ohne `zuordnung.csv` „Standardzuordnung verwendet“ mit diesem
  Unterschied (`standardzuordnung: true`), und die Steuercodes werden vor der ersten Weitergabe mit
  der Kanzlei abgeglichen. Bestätigt die Kanzlei ihre Codes, legt sie sie als `zuordnung.csv` in den
  Mandantenordner; ab dann gilt nur diese.
- Laut BMD-Beschreibung PR08 zählt für die Buchung das Vorzeichen von `betrag` (Haben mit
  führendem Minus); `buchcode` steuert dann nur S oder H im Journal. Diese Datei schreibt Beträge
  positiv und die Seite in `buchcode`. Ob die Importdefinition der Kanzlei die Seite aus
  `buchcode` übernimmt, zeigt erst der Testimport (Checkliste unten).
- `kost` heißt an Erlös- und Aufwandszeilen Kostenstelle, an Zahlungen liest BMD es als
  Belegnummer der bezahlten Rechnung.

## Vier Regeln für die Datei

- **Nie in Excel öffnen und speichern.** Excel ändert Zeichensatz, Trennzeichen, Datumsformat und
  führende Nullen. Zum Ansehen einen Texteditor nehmen.
- **Nie zweimal importieren.** BMD erkennt eine schon eingelesene Datei nicht; die Buchungen
  stünden doppelt im Mandanten. Für Nachträge eine neue Datei nur mit den neuen Buchungen.
- **Nie umbenennen oder nachträglich von Hand ändern**, ohne sie danach erneut mit
  `bmd_import_pruefen` zu prüfen.
- **Nie Beispiel- oder Testdaten in einen echten Mandanten** einlesen.

## Erster Testimport: Checkliste für die Kanzlei

Den ersten Import in einen Testmandanten oder in die Vorerfassung machen (NTCS mit Zusatzmodul
Vorerfassung: Buchungen stehen dort zuerst zur Durchsicht und werden erst danach verbucht).

- [ ] BMD erkennt alle Spalten der Kopfzeile; Belegdatum kommt richtig an; das Importprotokoll
      lehnt keine Zeile ab, die Zahl der Buchungen stimmt mit der Zahl der Zeilen überein.
- [ ] Zeilen mit `buchcode` 2 stehen im Haben, Zeilen mit `buchcode` 1 im Soll.
- [ ] Die Saldenliste zeigt je Konto dieselben Summen wie die Datei; das Vorsteuer- bzw.
      Umsatzsteuerkonto die Summe der Spalte `steuer`.
- [ ] Die UVA-Vorschau zeigt die Umsatzsteuer je Satz in der richtigen Kennzahl (KZ 022 für 20 %,
      KZ 029 für 10 %, KZ 006 für 13 %) und nichts in KZ 062, das dort nicht hingehört.
- [ ] Unter dem Buchungssymbol keine Warnung wegen doppelter Belegnummern, auch nicht mit einer
      zweiten Datei.
- [ ] Konten für steuerfreie Erlöse haben im Kontenplan keinen fest hinterlegten Steuercode, den
      BMD bei leerem Feld einsetzen würde.
- [ ] BMD nimmt `4,9` in `prozent` an (nur wenn der Satz vorkommt).
- [ ] Umlaute, ß und € sind im Buchungstext lesbar.

Was nicht passt, ist eine Einstellung der Importdefinition oder eine Zeile der Kanzleivorgabe,
keine Schätzung in der Datei.

## Quellen

Übernommen und gekürzt aus krautdawg/apaleo-bmd-export (MIT), `docs/bmd-format.md` und
`docs/bmd-import.md`; dort ausgewertet: BMD PR08/PR08A „Verbuchen Erfassungsfile“, „Das
Buchenprogramm in NTCS“, dvo „Handbuch BuErf-Import Fibu“ (2021). Herkunft und Änderungen in
`UPSTREAM.json`, Lizenz in `LICENSE.txt`.

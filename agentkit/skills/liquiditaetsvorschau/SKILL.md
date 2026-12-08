---
name: liquiditaetsvorschau
description: 13-Wochen-Liquiditätsvorschau für österreichische KMU aus Kontostand, offenen Posten, Zahlungsverhalten, Fixkosten und Steuerterminen - Methode, Eingabedateien, österreichische Fälligkeiten, Prüfliste.
metadata:
  version: "1.1.0"
---

# Liquiditätsvorschau (13 Wochen)

Gewinn ist eine Meinung, Liquidität eine Tatsache. Die Vorschau zeigt Woche für Woche, ob die
Einzahlungen die Auszahlungen decken und wann der tiefste Stand erreicht wird. Sie ist eine
**Planungshilfe**, keine Fortbestehensprognose, keine Steuer- oder Rechtsberatung.

## Methode

1. **Anfangsbestand nie annehmen.** Er kommt aus `bank.csv` (Kontostand mit Datum) oder vom
   Nutzer. Weiß ihn niemand, heißt die Überschrift wörtlich „kein Anfangsbestand – nur
   Veränderung“; dann gibt es keine Aussage über Kontostand, Unterdeckung oder Rahmen.
2. **Zahlungsdatum statt Rechnungsdatum.** Geld zählt in der Woche, in der es fließt.
   Forderungen verschieben sich um den mittleren Verzug des Kunden (Zahlungstag minus
   Fälligkeit, letzte bis zu 12 Zahlungen). Kunden mit weniger als drei Zahlungen bekommen den
   Durchschnitt aller Kunden. Verbindlichkeiten werden zur Fälligkeit eingeplant.
3. **Nur an Bankarbeitstagen.** Geld bewegt sich nur an TARGET2-Bankarbeitstagen (nicht am
   Wochenende, 1.1., Karfreitag, Ostermontag, 1.5., 25. und 26.12.; nationale Feiertage wie der
   8.12. oder 6.1. sind Bankarbeitstage). Fällt ein Termin auf einen anderen Tag, gilt:
   - Eingänge von Kunden, Zahlungen an Lieferanten und Fixkosten (`offene_posten.csv`,
     `fixkosten.csv`): **nächster** Bankarbeitstag – so bucht die Bank sie.
   - Termine aus `termine.csv` (Steuern, Lohnabgaben, Gehälter, Sonderzahlungen): **vorheriger**
     Bankarbeitstag. Das sind Zahlungen, die die Firma selbst auslöst und die zum Stichtag beim
     Empfänger sein müssen. Auch wo eine Abgabe am nächsten Werktag noch rechtzeitig wäre, rechnet
     die Vorschau vorsichtig mit dem früheren Tag, damit eine Lücke nie zu spät erscheint.
   Deshalb gehören Gehälter und Abgaben in `termine.csv`, nicht in `fixkosten.csv`. Eine
   Verschiebung kann eine Zahlung in eine andere Woche tragen (Gehalt am Sonntag 22.12. geht am
   Freitag 20.12. ab, vor dem Kundeneingang am Montag) und damit den tiefsten Stand. Jede
   Verschiebung steht in der Tabelle unter „Verschoben auf Bankarbeitstage“ (Posten, Betrag,
   ursprüngliches und neues Datum, Woche). Überfällige Zahlungen (Datum vor dem Stichtag) werden nicht
   verschoben und zählen in Woche 1; Termine aus `termine.csv` vor dem Stichtag gelten als bezahlt.
   Fällt der vorherige Bankarbeitstag vor den Stichtag, zählt die Zahlung ebenfalls in Woche 1.
4. **Band statt Scheingenauigkeit.** Band = gewichtete Standardabweichung der Zahlungsdauer
   (Rechnung bis Zahlung) geteilt durch die mittlere Zahlungsdauer, gewichtet mit den offenen
   Forderungen, gerundet auf eine Nachkommastelle, angewandt auf die kumulierten
   Kundeneingänge. Deckel ±50 % (darüber ist die Datenlage zu dünn: Hinweis). Unter drei
   Zahlungen eines Kunden gilt für ihn ±30 % mit Hinweis.
5. **Fortschreibung.** Ende = Anfang + Einzahlungen − Auszahlungen; das Ende einer Woche ist
   der Anfang der nächsten. Woche 1 beginnt am Stichtag.
6. **Tiefster Stand mit Woche.** Er ist der Zweck der Vorschau und steht vorne, nicht versteckt.
7. **Höchstens fünf benannte Risiken**, zuerst eine Unterdeckung, dann nach EUR-Wirkung:
   Unterdeckung auch nach Kontokorrentrahmen, Unterdeckung im unteren Band, überfällige
   Forderungen, Spätzahler, deren Geld in eine spätere Woche rutscht (eine Verschiebung nur
   wegen eines Wochenendes ist kein Spätzahler).

Das rechnet `liquiditaet_berechnen` exakt. Du rechnest nichts nach und nichts dazu.

## Eingabedateien (Strichpunkt, Dezimalkomma, Datum TT.MM.JJJJ)

| Datei | Spalten | Pflicht |
|---|---|---|
| `bank.csv` | `konto;datum;kontostand;rahmen` (Rahmen = zugesagter, ungenutzter Kontokorrent) | nein, sonst nur Veränderung |
| `offene_posten.csv` | `art;partner;betrag;faellig` (art: debitor oder kreditor) | ja |
| `zahlungshistorie.csv` | `partner;rechnungsdatum;faellig;bezahlt` | nein, sonst Band ±30 % |
| `fixkosten.csv` | `bezeichnung;gruppe;betrag;rhythmus;erster_termin` (woechentlich, monatlich, quartalsweise, jaehrlich, einmalig) | nein |
| `termine.csv` | `datum;bezeichnung;gruppe;betrag` | nein |

Beträge positiv. Wer Unterlagen in anderer Form liefert (Saldenliste, OP-Liste aus BMD), dem
überträgst du sie in diese Dateien, ohne einen Betrag zu verändern oder zu ergänzen.

## Österreichische Termine (Standardvorlage für termine.csv)

Die Termine stehen nicht im Programm. Lege sie in `termine.csv` an, **nur mit Beträgen, die der
Nutzer nennt oder die in den Unterlagen stehen**. Fehlt ein Betrag, trägst du den Termin nicht
ein und führst ihn unter „Offene Annahmen“.

| Zahlung | Fälligkeit | Gruppe |
|---|---|---|
| Umsatzsteuer-Vorauszahlung (UVA) | 15. des zweitfolgenden Monats (Oktober → 15.12.); Quartalszahler 15. des zweitfolgenden Monats nach dem Quartal | Umsatzsteuer |
| Lohnsteuer, DB, DZ, Kommunalsteuer | 15. des Folgemonats | Lohnabgaben |
| ÖGK-Beiträge (Dienstnehmer und Dienstgeber) | 15. des Folgemonats | Lohnabgaben |
| ESt- bzw. KöSt-Vorauszahlungen | 15.2., 15.5., 15.8., 15.11. (je ein Viertel laut Bescheid) | Vorauszahlung |
| SVS-Beiträge (Selbständige) | quartalsweise am Ende des zweiten Quartalsmonats (28.2., 31.5., 31.8., 30.11.), Betrag laut Vorschreibung | SVS |
| Gehälter und Löhne | Zahltag laut Dienstvertrag, meist Monatsende | Personal |
| Urlaubszuschuss (13. Gehalt) | als Spitze, Zeitpunkt laut Kollektivvertrag (oft Juni) | Personal |
| Weihnachtsremuneration (14. Gehalt) | als Spitze, Zeitpunkt laut Kollektivvertrag (oft November oder Dezember) | Personal |

Der Zeitpunkt der Sonderzahlungen hängt am Kollektivvertrag: Steht er nicht in den
Unterlagen, ist er eine **offene Annahme** und wird als solche genannt. Die Lohnabgaben im
Monat nach einer Sonderzahlung sind höher; auch das nur mit genanntem Betrag.

## Aufbau von liquiditaetsvorschau.md (höchstens zwei Seiten)

1. Überschrift mit Unternehmen und Stichtag; ohne Anfangsbestand wörtlich „kein Anfangsbestand
   – nur Veränderung“.
2. **Kernaussage** in drei Sätzen: tiefster Stand mit Woche und Betrag, Unterdeckung ja/nein
   (mit Rahmen), was ihn verursacht.
3. **Wochentabelle** aus `tabelle_md` (Anfang, Einzahlungen, Auszahlungen, Ende, Band).
4. **Risiken**: die benannten Risiken des Werkzeugs, je ein Satz.
5. **Annahmen**: Zahlungsverhalten, Kreditoren pünktlich, Termine und Sonderzahlungen samt
   offener Annahmen, Hinweise des Werkzeugs. Verschiebungen auf Bankarbeitstage nennst du, wenn
   sie eine Zahlung in eine andere Woche tragen oder den tiefsten Stand betreffen (Posten, Datum
   laut Plan, gebuchtes Datum).
6. **Hebel bei Engpass** mit Nachteil: Forderungen früher einziehen, Zahlungen staffeln,
   Ausgaben verschieben, Rahmen erhöhen, Ratenzahlung beim Finanzamt beantragen.
7. Schlusssatz: Planungshilfe, keine Fortbestehensprognose; vor Entscheidungen mit
   Steuerberatung bzw. Bank abstimmen.

## Bei negativem Tiefstand

Sinkt der Stand auch nach dem Kontokorrentrahmen unter null, gehört ein sachlicher Hinweis in
den Text, **ohne rechtliches Urteil**: Zahlungsunfähigkeit ist ein Insolvenzgrund (§ 66 IO);
die Vorschau stellt sie nicht fest. Die URG-Kennzahlen (Eigenmittelquote unter 8 %, fiktive
Schuldentilgungsdauer über 15 Jahre) prüft der Jahresabschluss, nicht diese Vorschau. Empfiehl
die Abstimmung mit Steuerberatung und Bank.

## Prüfliste vor dem Schreiben

- [ ] Zahlungsdatum, nicht Rechnungsdatum; gebucht nur an Bankarbeitstagen (Daten aus der Tabelle).
- [ ] Ende jeder Woche = Anfang der nächsten (das Werkzeug garantiert es; nichts umrechnen).
- [ ] Tiefster Stand mit Woche und Betrag steht in der Kernaussage.
- [ ] Annahmen ausdrücklich, offene Annahmen als solche benannt.
- [ ] Kein erfundener Anfangsbestand, kein erfundener Betrag, keine erfundene Zahl.
- [ ] Hebel mit ihrem Nachteil, keine Prognose als Zusage.
- [ ] Dezimalkomma, Beträge in EUR, ein negativer Wert mit Minus oder Wort wie „Unterdeckung“.

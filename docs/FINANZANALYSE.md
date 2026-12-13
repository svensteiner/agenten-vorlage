# Finanzanalyse: Bilanz und GuV rein, geprüftes Memo raus

Der Spezialist `finanzanalyse` macht aus Jahresabschlusszahlen ein Memo an die Geschäftsführung.
Das Programm rechnet alle Kennzahlen selbst (Werkzeug `kennzahlen_berechnen`). Die KI schreibt nur
den Text, ausschließlich über `memo_schreiben`, und das prüft jede Zahl im Memo samt Einheit und
Vorzeichen gegen die Daten. Datei-, Shell- und Git-Werkzeuge bekommt der Coworker nicht.

In OpenWorker: links unter *Coworker* den Spezialisten „Finanzanalyse“ wählen und den
Mandantenordner öffnen. Für einen unbeaufsichtigten Test ausschließlich mit Musterdaten in einer separaten Sitzung die Freigabe auf diesen Ordner begrenzen.

```powershell
$env:AGENTKIT_LAUFORDNER = "C:\Mandanten\Musterbau GmbH"
python -m agentkit lauf finanzanalyse --ordner "C:\Mandanten\Musterbau GmbH" --auftrag "Memo zum Jahresabschluss 2026 für die Musterbau GmbH. Mandantenordner: {ordner}"
Remove-Item Env:AGENTKIT_LAUFORDNER
```

Nur die Kennzahlen, ohne KI und ohne Kosten:

```powershell
python -m agentkit kennzahlen "C:\Mandanten\Musterbau GmbH" --unternehmen "Musterbau GmbH" --jahr 2026
```

## Ordner

| Datei | Pflicht | Inhalt |
|---|---|---|
| `zahlen.csv` | ja | Bilanz und GuV, siehe unten |
| `hinweise.md` | nein | Was Sie über das Jahr wissen (Großkunde insolvent, neue Mitarbeiter ...). Nur hieraus darf das Memo Ursachen nennen. |

Jeder Lauf schreibt in einen neuen Ordner `Analyse\<Jahr>_<Zeit>` mit `zahlen.csv`,
`kennzahlen.md` (vom Programm), `hinweise.md` und `memo.md` (von der KI). Andere Dateien des
Mandanten werden nicht angefasst.

## zahlen.csv

Semikolon, deutsches Zahlenformat, Aufwände positiv. Die Spalte `vorjahr` darf leer bleiben.
Fehlt eine Pflichtposition, steht eine unbekannte Position drin oder geht die Bilanz nicht auf,
meldet das Werkzeug alle Probleme, und es entsteht kein Memo. Excel speichert mit
„CSV (Trennzeichen-getrennt)“ das richtige Format.

```
position;vorjahr;aktuell
umsatz;2.600.000,00;2.400.000,00
materialaufwand;1.010.000,00;960.000,00
personalaufwand;790.000,00;820.000,00
abschreibungen;110.000,00;120.000,00
sonstiger_aufwand;360.000,00;380.000,00
anlagevermoegen;850.000,00;900.000,00
liquide_mittel;160.000,00;90.000,00
eigenkapital;245.000,00;150.000,00
bankverbindlichkeiten;760.000,00;880.000,00
...
```

- **Pflicht:** `umsatz`, `materialaufwand`, `personalaufwand`, `abschreibungen`,
  `sonstiger_aufwand`, `anlagevermoegen`, `liquide_mittel`, `eigenkapital`.
- **Optional:** `sonstige_ertraege`, `zinsertraege`, `zinsaufwand`, `steuern`, `vorraete`,
  `forderungen`, `sonstiges_umlaufvermoegen`, `aktive_rechnungsabgrenzung`, `rueckstellungen`,
  `bankverbindlichkeiten`, `lieferverbindlichkeiten`, `sonstige_verbindlichkeiten`,
  `passive_rechnungsabgrenzung`.

Ein vollständiges Beispiel liegt unter
`agentkit/spezialisten/finanzanalyse/evals/musterbau/`.

## Kennzahlen

Betriebsleistung, EBITDA, EBIT, Ergebnis vor Steuern, Jahresergebnis, EBITDA- und EBIT-Marge,
Umsatzrendite, Material- und Personalquote, Bilanzsumme, Eigenkapitalquote, Fremdkapital,
Nettoverschuldung, Working Capital, Mittelüberschuss, fiktive Schuldentilgungsdauer sowie die
Veränderung zum Vorjahr. Gerundet wird kaufmännisch.

**URG-Prüfung:** Nach § 22 Abs 1 Z 1 URG wird ein Reorganisationsbedarf vermutet, wenn die
Eigenmittelquote unter 8 % liegt und die fiktive Schuldentilgungsdauer über 15 Jahre. Vereinfacht:
Der Mittelüberschuss ist Jahresergebnis plus Abschreibungen (ohne Veränderung langfristiger
Rückstellungen), Gesamtkapital ist die Bilanzsumme. Vor einer Aussage gegenüber Dritten mit dem
Abschluss abgleichen.

## Zahlenprüfung im Memo

Jede Zahl im Memo muss nach Rundung zu einem Wert aus `zahlen.csv`, den Kennzahlen, den
Veränderungen, den URG-Schwellen oder `hinweise.md` passen. Sonst meldet `memo_schreiben`
`bestanden: false` mit den betroffenen Zahlen; der Coworker korrigiert (höchstens drei Versuche)
und sagt deutlich, wenn das Memo nicht weitergegeben werden darf.

- Die Einheit entscheidet: Beträge (EUR, Euro, €, TEUR, Tsd., Mio., Millionen, Mrd.) passen nur
  zu Beträgen, Prozent und Prozentpunkte nur zu Quoten, Jahre nur zu Tilgungsdauern. Zahlen ohne
  Einheit (etwa in Tabellen) dürfen zu jedem Wert passen, auch in TEUR.
- Vorzeichen: Ein Minus vor einem positiven Wert ist ein Fehler. Ein negativer Wert braucht ein
  Minus oder ein Wort wie „Verlust“, „Rückgang“ oder „sank“ in der Nähe.
- Englischer Dezimalpunkt (`12.5 %`) wird abgelehnt statt geraten.
- Nicht geprüft: Jahreszahlen 1900–2100, Datumsangaben, kleine Anzahlen bis 10, Listennummern und
  Verweise wie „§ 22 Abs 1 Z 1“, „Zeile 14“ oder „Punkt 3“.

Nennt das Memo ein Werkzeug oder eine Arbeitsdatei des Agenten, gilt es ebenfalls als nicht
bestanden: Ein Memo an die Geschäftsführung enthält keine Interna.

In `kennzahlen.md` steht eine Veränderung in % nur, wo sie aussagekräftig ist: nicht bei
Quoten (dort Prozentpunkte) und nicht beim Wechsel in den Verlust oder von null weg.

Eine passende Zahl in falschem Zusammenhang erkennt das Programm nicht. Das Memo bleibt deshalb
vor der Weitergabe zu lesen.

## Grenzen

- Die Zahlen gehen an den Modellanbieter, den OpenWorker nutzt. Für Mandantendaten braucht es
  eine Vereinbarung zur Auftragsverarbeitung oder ein lokales Modell.
- Keine Fristigkeit der Verbindlichkeiten, deshalb keine Liquiditätsgrade.
- Ein Beispiel belegt die Machbarkeit, nicht die Zuverlässigkeit bei jedem Abschluss; der
  Prüffall `musterbau` läuft mit `python -m agentkit pruefen finanzanalyse`.

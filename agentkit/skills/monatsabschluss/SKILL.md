---
name: monatsabschluss
description: Monatsabschluss für österreichische KMU - anteilige Sonderzahlungen mit Lohnnebenkosten, Urlaubsrückstellung, aktive und passive Rechnungsabgrenzung, monatliche AfA; Eingabedateien, Buchungsvorschläge nach EKR, Fortschreibung und offene Punkte.
metadata:
  version: "1.0.0"
---

# Monatsabschluss: Abgrenzungen und Rückstellungen

Der Monatsabschluss verteilt Aufwand und Ertrag auf den Monat, in den sie gehören
(Periodenabgrenzung). Er liefert **Buchungsvorschläge zur Freigabe**, nicht gebuchte
Buchungen, und eine **Fortschreibung**, die aufgeht: Anfang + Zugang − Abgang = Ende.
Eine Lücke wird als offener Punkt gezeigt, nie mit einem Ausgleichsbetrag geschlossen.

Rechnen tut `abgrenzungen_berechnen`, exakt und mit Rundung auf Cent. Du rechnest nichts nach
und nichts dazu.

## Positionen und Regeln

| Position | Rechnung | Grundlage |
|---|---|---|
| Anteilige Sonderzahlungen | Brutto × Anzahl Sonderzahlungen ÷ 12 je Monat; Ein- oder Austritt im Monat taggenau | Anzahl laut Kollektivvertrag oder Dienstvertrag (meist Urlaubszuschuss und Weihnachtsremuneration) |
| Lohnnebenkosten darauf | Zuführung × Lohnnebenkostensatz | Satz aus der Lohnverrechnung: DG-Anteil SV, DB, DZ, Kommunalsteuer, MVK |
| Verbrauch | ausgezahlte Sonderzahlungen des Monats samt Lohnnebenkosten, auch aus der Endabrechnung Ausgetretener; kein Buchungsvorschlag, der Hinweis des Werkzeugs sagt, wann er zu buchen ist | Lohnkonto des Monats |
| Urlaubsrückstellung | offene Tage × Brutto × (12 + Sonderzahlungen) ÷ 12 ÷ Teiler, plus Lohnnebenkosten, nur für am Monatsende Beschäftigte; gebucht wird die Veränderung zum Vormonat | § 198 Abs. 8 UGB; Teiler laut Urlaubsberechnung (z. B. 22 Arbeitstage oder 26 Werktage) |
| Aktive Rechnungsabgrenzung | im Voraus bezahlter Aufwand, taggenau über den Leistungszeitraum aufgelöst | § 198 Abs. 5 UGB |
| Passive Rechnungsabgrenzung | im Voraus erhaltener Ertrag, taggenau aufgelöst | § 198 Abs. 6 UGB |
| AfA | Anschaffungskosten ÷ (Nutzungsdauer × 12) je Monat, Monat der Inbetriebnahme voll | §§ 204, 226 UGB; Halbjahresregel nach § 7 Abs. 2 EStG nur, wenn in anlagen.csv verlangt |

**Sätze und Anzahlen stehen nie im Programm.** Lohnnebenkostensatz und Anzahl der
Sonderzahlungen kommen vom Mandanten, der Lohnverrechnung oder dem Kollektivvertrag. Fehlt
etwas, meldet das Werkzeug einen offenen Punkt; geschätzt wird nichts.

## Eingabedateien (Strichpunkt, Dezimalkomma, Datum TT.MM.JJJJ)

| Datei | Spalten | Pflicht |
|---|---|---|
| `personal.csv` | `name;brutto;sonderzahlungen;eintritt` und optional `austritt;sz_ausgezahlt;urlaub_offen;urlaub_teiler` | für Sonderzahlungen und Urlaub |
| `lohnnebenkosten.csv` | `bestandteil;satz` (Prozent) - oder den Gesamtsatz als Angabe des Nutzers | für Lohnnebenkosten |
| `vorauszahlungen.csv` | `art;bezeichnung;betrag;von;bis;konto` (art: aktiv oder passiv; konto: Aufwands- bzw. Ertragskonto) | für Rechnungsabgrenzung |
| `anlagen.csv` | `bezeichnung;ak;nutzungsdauer;inbetriebnahme;konto` und optional `halbjahresregel` (ja/nein) | für AfA |
| `vormonat.csv` | `position;bestand` mit position `sonderzahlungen` oder `urlaub` | für die Anfangsbestände |
| `konten.csv` | `position;konto;bezeichnung` | nein, sonst übliche EKR-Nummern |

Eine leere Zelle ist keine Null: Wer im Monat keine Sonderzahlung bekommen hat, bekommt in
`sz_ausgezahlt` eine 0. Unterlagen in anderer Form (Lohnkonto, Anlagenverzeichnis aus BMD)
überträgst du in diese Dateien, ohne einen Betrag zu verändern oder zu ergänzen.

Übliche EKR-Konten (im Kontenplan des Mandanten prüfen, `konten.csv` geht vor): 6200
Gehälter, 6600 gesetzlicher Sozialaufwand, 3080 Rückstellung Sonderzahlungen, 3090
Rückstellung Urlaub, 2900 aktive und 3900 passive Rechnungsabgrenzung, 7000 Abschreibungen.

## Aufbau von monatsabschluss.md (höchstens zwei Seiten)

1. Überschrift mit Unternehmen und Monat.
2. **Kernaussage** in zwei bis drei Sätzen: welche Buchungen mit welchem Betrag, was sich in den
   Rückstellungen und Abgrenzungen bewegt.
3. **Buchungsvorschläge** aus der Tabelle des Werkzeugs (Soll, Haben, Betrag, Text), mit dem
   Hinweis „zur Freigabe, nicht gebucht“ und der Kennzeichnung der zu prüfenden Konten.
4. **Fortschreibung** je Position (Anfang, Zugang, Abgang, Ende).
5. **Erläuterung**: Grundlage je Position in einem Satz (Quelle der Anzahl Sonderzahlungen so, wie sie in den
   Unterlagen steht, etwa Personalliste, Kollektivvertrag oder Dienstvertrag;
   Lohnnebenkostensatz, Leistungszeitraum, Nutzungsdauer) und die Hinweise des Werkzeugs.
6. **Offene Punkte** wörtlich aus dem Werkzeug, je mit der Unterlage, die sie schließt.

## Prüfliste vor dem Schreiben

- [ ] Jeder Betrag stammt aus dem Werkzeug, mit Dezimalkomma und EUR.
- [ ] Kein Satz, keine Anzahl, kein Anfangsbestand angenommen.
- [ ] Fortschreibung geht auf; „offen“ bleibt „offen“.
- [ ] Offene Punkte stehen unter der Überschrift „Offene Punkte“.
- [ ] Buchungsvorschläge sind als Vorschlag gekennzeichnet; keine Steuer- oder Rechtsberatung.

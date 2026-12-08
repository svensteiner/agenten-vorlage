---
name: abweichungsanalyse
description: Soll/Ist- und Vorjahres-Abweichungen in Treiber zerlegen (Menge/Preis, Personal, Kostenkategorie) und je Abweichung einen kurzen, belegten Kommentar schreiben.
---

# Abweichungsanalyse

## Zwei Vergleichsachsen

Jede Zeile gegen Soll (Budget) und, wenn im Workspace vorhanden, gegen den Vorjahresmonat bzw.
die Vorperiode: je Achse Betrag und Prozent. Fehlt eine Achse, steht das unter „Nicht geprüft“.

## Was kommentiert wird

- Jede Abweichung über 10 % oder 1.000 EUR, auf einer der beiden Achsen.
- Immer, auch unter der Schwelle: Umsatzerlöse, Personalaufwand, Bank (liquide Mittel).

## Zerlegen

- Menge/Preis (Umsatz, Material): Mengeneffekt = (Ist-Menge - Soll-Menge) x Soll-Preis;
  Preiseffekt = (Ist-Preis - Soll-Preis) x Ist-Menge. Probe: beide zusammen = Gesamtabweichung.
- Personal: Köpfe (Ist-Köpfe - Soll-Köpfe) x Soll-Durchschnitt, Satz (Ist-Schnitt - Soll-Schnitt)
  x Soll-Köpfe, dazu Timing (Eintritt früher/später) und Einmaleffekte.
- Sonstige Kosten nach Kategorie: personalgetrieben, mengengetrieben, frei steuerbar (Reise,
  Messe, Beratung), vertraglich fix (Miete, Lizenzen), einmalig, zeitlich verschoben.

Nur zerlegen, wenn Mengen, Preise oder Köpfe im Workspace stehen.

## Treiber erklärt warum, nicht was

Der Treiber nennt die Ursache aus der Tätigkeit dahinter, nicht die Zahl noch einmal.

- Richtig: „Reisekosten +2.400,00 EUR durch drei nicht geplante Kundenbesuche in Linz
  (Reisekostenabrechnung, reisen.pdf Seite 1, Zeile 4).“
- Falsch: „Reisekosten sind um 2.400,00 EUR (40 %) gestiegen.“ Das wiederholt nur die Tabelle.

Ist der Treiber aus den Unterlagen nicht klar, keinen erfinden: „Ursache offen – Treiber unklar,
beim Controller nachfragen“ und nennen, welcher Beleg die Frage klärt.

## Reihenfolge der Kommentare

Größte absolute Abweichung zuerst, dann größte prozentuale, dann unerwartete Richtung.

## Kommentar je Abweichung

`Konto Name: günstig/ungünstig um X EUR (Y %) gegenüber Soll, Z EUR gegenüber Vorjahr, Periode.`
Treiber in zwei bis drei Sätzen mit Zahl, Beleg in Klammern. Dann
`Ausblick: einmalig / hält an / unklar` und `Maßnahme: keine / beobachten / klären / Forecast anpassen`.

Nicht schreiben: Zirkelschlüsse („Kosten höher wegen höherer Kosten“), „Timing“ oder „einmalig“
ohne zu sagen was, „diverse Kleinigkeiten“ für eine wesentliche Abweichung, oder nur den
größten Treiber und gegenläufige Posten verschweigen.

## Überleitung

Bei mehreren Treibern eine Textbrücke: Soll, je Treiber +/- Betrag, Ist. Probe: Soll + Treiber = Ist.

Übernommen und gekürzt aus anthropics/knowledge-work-plugins, finance/skills/variance-analysis,
und anthropics/financial-services-plugins, month-end-closer/skills/variance-commentary (beide
Apache-2.0, siehe LICENSE.txt und UPSTREAM.json). Geändert: übersetzt, gekürzt, Beleg-Pflicht,
Schwelle 10 % oder 1.000 EUR und Liste „immer kommentieren“ für österreichische KMU angepasst.

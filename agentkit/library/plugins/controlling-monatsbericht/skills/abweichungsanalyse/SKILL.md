---
name: abweichungsanalyse
description: Soll/Ist-Abweichungen in Treiber zerlegen (Menge/Preis, Personal, Kostenkategorie) und je Abweichung einen kurzen, belegten Kommentar schreiben.
---

# Abweichungsanalyse

## Zerlegen

- Menge/Preis (Umsatz, Material): Mengeneffekt = (Ist-Menge - Soll-Menge) x Soll-Preis;
  Preiseffekt = (Ist-Preis - Soll-Preis) x Ist-Menge. Probe: beide zusammen = Gesamtabweichung.
- Personal: Köpfe (Ist-Köpfe - Soll-Köpfe) x Soll-Durchschnitt, Satz (Ist-Schnitt - Soll-Schnitt)
  x Soll-Köpfe, dazu Timing (Eintritt früher/später) und Einmaleffekte.
- Sonstige Kosten nach Kategorie: personalgetrieben, mengengetrieben, frei steuerbar (Reise,
  Messe, Beratung), vertraglich fix (Miete, Lizenzen), einmalig, zeitlich verschoben.

Nur zerlegen, wenn Mengen, Preise oder Köpfe im Workspace stehen. Sonst die Kategorie nennen
und "Ursache offen" mit dem benötigten Beleg schreiben.

## Reihenfolge der Kommentare

Größte absolute Abweichung zuerst, dann größte prozentuale, dann unerwartete Richtung.

## Kommentar je Abweichung

`Konto Name: günstig/ungünstig um X EUR (Y %) gegenüber Soll, Periode.`
Treiber in zwei bis drei Sätzen mit Zahl, Beleg in Klammern. Dann
`Ausblick: einmalig / hält an / unklar` und `Maßnahme: keine / beobachten / klären / Forecast anpassen`.

Nicht schreiben: Zirkelschlüsse ("Kosten höher wegen höherer Kosten"), "Timing" oder "einmalig"
ohne zu sagen was, "diverse Kleinigkeiten" für eine wesentliche Abweichung, oder nur den
größten Treiber und gegenläufige Posten verschweigen.

## Überleitung

Bei mehreren Treibern eine Textbrücke: Soll, je Treiber +/- Betrag, Ist. Probe: Soll + Treiber = Ist.

Übernommen und gekürzt aus anthropics/knowledge-work-plugins, finance/skills/variance-analysis
(Apache-2.0, siehe LICENSE.txt und UPSTREAM.json). Geändert: übersetzt, gekürzt, Beleg-Pflicht ergänzt.

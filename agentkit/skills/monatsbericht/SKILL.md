---
name: monatsbericht
description: Soll/Ist-Monatsbericht mit Vorjahresvergleich, nachgerechneten Summen und begründeten Abweichungen erstellen.
---

# Monatsbericht

1. Dateien und Perioden auflisten; prüfen, ob Soll, Ist und Vorjahresmonat (bzw. Vorperiode) für
   dieselbe Periode vorliegen. Excel-, PDF- und Word-Dateien mit `dokument_lesen` lesen.
2. Summen je Kostenart selbst nachrechnen; Differenz zum Export ausweisen, wenn es eine gibt.
3. Abweichungstabelle: Konto, Soll, Ist, Vorjahr, Abweichung zu Soll und zu Vorjahr, je absolut
   und in Prozent. Jede Zahl mit Anker auf die Quelle (Datei und Zeile oder Blatt!Zelle).
4. Kommentieren: jede Abweichung über 10 % oder 1.000 EUR, dazu immer Umsatz, Personal und Bank
   (Skill `abweichungsanalyse`). Ursache nur, wenn ein Beleg sie trägt, sonst „Ursache offen –
   Treiber unklar, beim Controller nachfragen“ mit dem Beleg, der die Frage klärt.
5. Abschnitt „Nicht geprüft“ mit allem, was mangels Daten offen bleibt (auch Hinweise von
   `dokument_lesen`, etwa Scans ohne Text oder Formeln ohne berechneten Wert).

Aufbau von monatsbericht.md: Periode, Kernaussage in drei Sätzen, Abweichungstabelle,
Kommentare, Nicht geprüft, Quellen (Dateinamen).

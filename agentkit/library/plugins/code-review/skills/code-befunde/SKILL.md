---
name: code-befunde
description: Befunde zu einem Diff im festen Zeilenformat mit Schweregrad, Datei und Zeile, damit das Programm jede Stelle nachpruefen kann.
metadata:
  version: "1.0.0"
---

# Code-Befunde

## Format von review.md

```
# Review

- [hoch] pfad/datei.py:42 – Was falsch ist. Folge: welche Eingabe zu welchem Fehler führt.
- [mittel] pfad/datei.py:17 – ...
- [niedrig] tests/test_x.py:5 – ...

## Offen
- Was ohne den Rest des Repositorys nicht prüfbar war.
```

- Jeder Befund ist genau eine Zeile, die mit `- [hoch]`, `- [mittel]` oder `- [niedrig]` beginnt.
- `pfad:zeile` ist der Pfad im Repository (ohne `dateien/`) und eine Zeile der aktuellen
  Fassung. Das Programm prüft, ob es die Datei im Diff und die Zeile gibt.
- hoch: falsches Ergebnis, Absturz, Datenverlust, Sicherheitslücke. mittel: Fehler in einem
  Randfall oder fehlender Test für geändertes Verhalten. niedrig: kleines Risiko.
- Keine Befunde: schreibe genau die Zeile `Keine Befunde.`

## Vorgehen

1. Ziel der Änderung lesen, dann den Diff Hunk für Hunk.
2. Für jede geänderte Funktion: leere Eingaben, Grenzwerte, Fehlerpfade, Typen.
3. Gibt es einen Test für das geänderte Verhalten? Wurde ein Test entfernt oder abgeschwächt?
4. Zeilennummer in der Datei unter dateien/ nachzählen, nicht aus dem Diff-Kopf schätzen.

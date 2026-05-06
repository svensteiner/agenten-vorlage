---
name: "example_skill"
description: "Vorlage für einen domänen-spezifischen Workflow-Skill"
triggers:
  - "analysiere"
  - "erstelle bericht"
  - "report"
  - "recherchiere"
version: "1.0"
---

# Skill: [SKILL_NAME]

> Ersetze diesen Skill mit deinem domänen-spezifischen Workflow.
> Je konkreter die Schritte, desto besser die Agenten-Entscheidungen.

## Wann dieser Skill greift

Dieser Skill wird aktiviert wenn die Aufgabe eines dieser Keywords enthält:
- `analysiere`, `erstelle bericht`, `report`, `recherchiere`

## Workflow

### Phase 1: Daten sammeln (→ reader Worker)

1. Relevante Quelldateien identifizieren
2. Externe Quellen prüfen (web_search wenn nötig)
3. Rohdaten strukturiert ablegen

**Handoff nach Phase 1:**
```
<<HANDOFF>>
{"target": "reader", "task": "Sammle Daten zu [THEMA]", "context": {"focus": "[FOKUS]"}}
<<END_HANDOFF>>
```

### Phase 2: Verarbeitung (→ compute Worker)

1. Gesammelte Daten normalisieren
2. Muster und Auffälligkeiten identifizieren
3. Kernaussagen formulieren (max. 5 Punkte)

**Qualitätskriterien:**
- Jede Aussage ist durch Daten belegt
- Keine Spekulation ohne expliziten Hinweis
- Zahlen immer mit Quelle angeben

### Phase 3: Ausgabe erstellen (→ writer Worker)

1. Ergebnis-Struktur: Executive Summary → Details → Empfehlungen
2. Datei schreiben: `output/[FILENAME]_[DATUM].md`
3. Benachrichtigung senden wenn kritische Ergebnisse

**Handoff nach Phase 3:**
```
<<HANDOFF>>
{"target": "writer", "task": "Schreibe Report über [THEMA]", "context": {"data": "[DATEN]"}}
<<END_HANDOFF>>
```

## Qualitäts-Checkliste

Vor dem Abschluss prüfen:
- [ ] Alle Daten sind aktuell (max. [X] Tage alt)
- [ ] Kernaussagen sind präzise und belegt
- [ ] Ausgabedatei wurde erfolgreich geschrieben
- [ ] Bei kritischen Findings: Benachrichtigung gesendet

## Häufige Fehler

- **Zu viele Quellen**: Max. 3-5 Primärquellen, nicht jede Quelle aufnehmen
- **Keine Priorisierung**: Immer klar was wichtig ist vs. nice-to-have
- **Veraltete Daten**: Datum der Quelle immer prüfen

# Der Baukasten: Skills, Spezialisten, Werkzeuge

```
agentkit/
  skills/<name>/SKILL.md            Fachwissen, von mehreren Spezialisten nutzbar
  spezialisten/<id>/manifest.md     OpenWorker-Persona: Front matter + Prompt
  spezialisten/<id>/evals/<fall>/   Prüffall: eval.yaml + Eingabedateien
  finanzanalyse.py, bmd.py          exakte Werkzeuge (MCP-Server)
```

## Einen Skill hinzufügen

1. Ordner `agentkit/skills/<name>/` mit `SKILL.md` anlegen:

   ```markdown
   ---
   name: angebotsvergleich
   description: Wann der Skill gilt, in einem Satz (das Modell entscheidet danach, ob es ihn lädt).
   ---
   Regeln, Schwellen, Aufbau, Beispiele.
   ```

2. Im Manifest des Spezialisten eintragen: `skills: [..., angebotsvergleich]`.
3. Übernommene Skills behalten `LICENSE.txt` und `UPSTREAM.json` (Quelle, Commit, Lizenz).

Ein Skill, den kein Spezialist nutzt, lässt der Test `test_every_skill_is_used_and_well_formed`
durchfallen: ungenutzte Skills werden gelöscht, nicht gesammelt.

Skills aus anderen Quellen (z. B. [anthropics/skills](https://github.com/anthropics/skills))
funktionieren unverändert, solange sie das Format `SKILL.md` mit `name` und `description` haben.

## Einen Spezialisten hinzufügen

```powershell
agentkit neu angebot-pruefen --name "Angebot prüfen" --beschreibung "Prüft Angebote gegen die Anfrage"
```

Das legt `agentkit/spezialisten/angebot-pruefen/` mit Manifest und Beispiel-Prüffall an. Dann:

- Im Manifest den Prompt schreiben: was gelesen wird, was nie passieren darf, welche Datei
  geschrieben wird, was am Ende berichtet wird.
- `tools:` nur, was nötig ist (`files`, `todo`; `shell` und `git` nur mit gutem Grund).
- Prüffälle unter `evals/<fall>/` mit echten Beispieldaten; `eval.yaml`:

  ```yaml
  auftrag: Prüfe das Angebot in angebot.md gegen anfrage.md und schreibe nach bewertung.md.
  werkzeuge: [agentkit-angebote/angebot_pruefen]   # optional: muss mindestens einmal erfolgreich laufen
  werkzeuge_nicht: [run_shell]                     # optional
  keine_fehlaufrufe: true                          # optional
  max_kosten_usd: 0.50                             # optional
  max_sekunden: 600                                # optional
  erwartet:
    - datei: bewertung.md          # Glob erlaubt, z. B. Analyse/*/memo.md
      enthaelt: [Lieferfrist, '12.400']
      enthaelt_eins: [Lieferfrist, Liefertermin]   # mindestens eines davon
      enthaelt_nicht: [Rabatt]
      muster: ['\d+ Werktage']                     # regulärer Ausdruck, Groß/klein egal
      max_woerter: 500
      pruefung: finanz-memo        # optional: finanz-memo oder bmd-import
      rubrik: ['Die Bewertung nennt für jede Abweichung die Stelle im Angebot.']  # optional, Richtermodell
      referenz: musterloesung.md   # optional, Datei im Fallordner, nicht im Arbeitsordner
  ```

  Optionale Ordner `beispiel_gut/` und `beispiel_schlecht/` im Fallordner kalibrieren den Fall:
  das gute Beispiel muss bestehen, das schlechte durchfallen (`tests/test_evals.py`).

  `{ordner}` im Auftrag wird durch den Arbeitsordner des Laufs ersetzt.

- `agentkit pruefen angebot-pruefen` bis alle Fälle bestehen, dann `agentkit einrichten`.

## Ein exaktes Werkzeug hinzufügen

Wenn etwas berechnet oder geprüft werden muss, gehört es in Code, nicht in den Prompt.

1. Modul mit `TOOLS` (MCP-Werkzeugdefinitionen) und `call(name, arguments)`; Eingaben prüft es
   mit `agentkit.mcp.text` und `agentkit.mcp.path` und meldet Probleme als `Fehler` (deutsch,
   damit das Modell sie beheben kann).
2. In `agentkit/mcp.py` unter `SERVERS` eintragen, z. B. `"angebote": "agentkit.angebote"`.
3. Im Manifest `mcp: [agentkit-angebote]`. `agentkit einrichten` trägt den Server ein.
4. Tests für das Modul; die Fachlogik bleibt ohne Modell testbar.

Andere MCP-Server (GitHub, Google Drive …) richtet der Kunde direkt in OpenWorker ein; ein
Spezialist nennt sie mit ihrem Namen unter `mcp:`, nur `agentkit-…`-Server prüft AgentKit selbst.

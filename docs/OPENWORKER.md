# OpenWorker installieren und AgentKit einrichten

## 1. OpenWorker

Installation laut [github.com/andrewyng/openworker](https://github.com/andrewyng/openworker)
(Desktop-App). Den Modellschlüssel (z. B. Anthropic) in OpenWorker unter Einstellungen eintragen.

## 2. AgentKit

```powershell
python -m pip install "company-agentkit @ git+https://github.com/svensteiner/agenten-vorlage"; agentkit einrichten
```

Ergebnis:

- Persona-Pakete unter `%APPDATA%\coworker\agentkit-spezialisten\<id>` (Manifest + Skills),
- in `%APPDATA%\coworker\mcp.json` die Server `agentkit-finanzanalyse` und `agentkit-bmd`
  (andere Einträge bleiben erhalten),
- läuft OpenWorker: alle Spezialisten installiert und freigegeben. Sonst den Befehl nach dem
  Start von OpenWorker noch einmal ausführen.

Die Server fragen vor jedem Aufruf nach Freigabe (`requires_approval`), solange OpenWorker nicht
im Auto-Modus läuft. `agentkit einrichten --ordner C:\Mandanten` begrenzt die Werkzeuge auf
diesen Ordner. Ein Update von AgentKit wird mit `agentkit einrichten` übernommen.

## Aus dem Quellstand (Entwicklerrechner)

Liegt OpenWorker als Checkout neben diesem Repository (`..\openworker`, mit `.venv` und
`surfaces\gui\node_modules`), startet ein Befehl Server, Oberfläche und Browser und richtet alle
Spezialisten aus diesem Repository ein:

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\botrunner\projects\werkzeuge\agenten-vorlage\Start-OpenWorker.ps1
```

Die MCP-Einträge setzen `PYTHONPATH` auf genau diese AgentKit-Kopie, damit keine ältere, im selben
Python installierte Version geladen wird.

## Unbeaufsichtigt

`agentkit lauf` und `agentkit pruefen` rufen `openworker run` auf (Freigaben übersprungen, Fragen
automatisch beantwortet, keine Web-Werkzeuge). Gefunden wird OpenWorker über `OPENWORKER_EXE`,
dann über `PATH`, dann im Checkout neben diesem Repository. Isolierte Prüfläufe lesen den
Schlüssel aus `ANTHROPIC_API_KEY`; `agentkit lauf` nutzt die Einstellungen von OpenWorker.

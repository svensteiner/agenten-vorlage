# OpenWorker installieren und AgentKit einrichten

## 1. OpenWorker

Installation laut [github.com/andrewyng/openworker](https://github.com/andrewyng/openworker)
(Desktop-App). Den Modellschlüssel (z. B. Anthropic) in OpenWorker unter Einstellungen eintragen.

## 2. AgentKit

`AgentKit-installieren.cmd` doppelklicken, oder in PowerShell:

```powershell
irm https://raw.githubusercontent.com/svensteiner/agenten-vorlage/main/installieren.ps1 | iex
```

Das Skript installiert Python 3.12 über winget, falls keins da ist, dann AgentKit aus GitHub
(ohne Git) und ruft `python -m agentkit` auf. Ergebnis:

- alle Spezialisten samt Skills unter `%APPDATA%\coworker\personas-installed\<id>`,
  freigegeben in `personas.json`; läuft OpenWorker gerade, über dessen Installations-Schnittstelle,
- in `%APPDATA%\coworker\mcp.json` die Server `agentkit-finanzanalyse` und `agentkit-bmd`
  (andere Einträge bleiben erhalten).

Wer Python schon hat: `python -m pip install https://github.com/svensteiner/agenten-vorlage/archive/refs/heads/main.zip`
und danach `python -m agentkit`.

Die Server fragen vor jedem Aufruf nach Freigabe (`requires_approval`), solange OpenWorker nicht
im Auto-Modus läuft. `python -m agentkit einrichten --ordner C:\Pilot\Musterfirma` begrenzt die
AgentKit-Werkzeuge auf genau diesen Ordner. Ohne explizite Freigabe bleiben sie gesperrt.
Nach Updates den Mandantenordner erneut setzen. Nicht den gemeinsamen Mandanten-Stammordner angeben.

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

`agentkit lauf` startet keinen unbeaufsichtigten OpenWorker-Echtlauf mehr. Für synthetische,
versionierte Prüffälle ruft `agentkit pruefen` OpenWorker isoliert auf (keine Web-Werkzeuge,
beschränkte Umgebung, Laufzeit-, Iterations- und Ausgabelimit). Nur diese Prüffälle überspringen
Freigaben. Das ist keine Betriebssystem-Sandbox. Keine Kundendaten in Prüffälle kopieren.
OpenWorker wird über `OPENWORKER_EXE`, `PATH` oder den benachbarten Checkout gefunden.
Der Prüflauf liest seinen Modellschlüssel aus `ANTHROPIC_API_KEY`.

# AgentKit — Fachspezialisten für OpenWorker

[OpenWorker](https://github.com/andrewyng/openworker) (MIT) ist die Arbeitsumgebung: Desktop-App,
Modellwahl, Freigaben, Audit-Protokoll, Sandbox, Zeitpläne. AgentKit liefert die Spezialisten
dafür, und zwar so, dass ihre Ergebnisse nachprüfbar sind:

- **Exakte Werkzeuge statt Rechnen im Modell.** Kennzahlen, URG-Prüfung und BMD-Importprüfung
  rechnet Python-Code (MCP-Server `agentkit-finanzanalyse`, `agentkit-bmd`). Das Modell schreibt
  nur den Text; jede Zahl im Finanzmemo wird gegen die Daten geprüft.
- **Fachwissen als Skills** (UGB-Abschluss, EKR-Kontenrahmen, BMD-Importformat, Monatsbericht …),
  gemeinsam genutzt von allen Spezialisten.
- **Autonome Prüffälle.** Jeder Spezialist hat Beispielfälle; `agentkit pruefen` lässt sie
  unbeaufsichtigt in OpenWorker laufen und prüft das Ergebnis maschinell.

| Spezialist | Ergebnis |
|---|---|
| `finanzanalyse` | Memo zum Jahresabschluss, jede Zahl belegt ([Format](docs/FINANZANALYSE.md)) |
| `bmd-buchungsvorschlag` | `buchungen.csv` für BMD NTCS (geprüft) und Prüfliste für Rückfragen |
| `controlling-monatsbericht` | Soll/Ist-Bericht, Abweichungen nur mit Beleg, UGB-Abschlussfragen |
| `linkedin-post` | Post-Entwurf auf Deutsch, nur aus belegten Fakten |
| `recherche-brief` | Entscheidungsvorlage auf einer Seite mit Quellen |

## Einrichten (für Kunden)

1. [OpenWorker](https://github.com/andrewyng/openworker) installieren und den Modellschlüssel
   unter Einstellungen eintragen.
2. `AgentKit-installieren.cmd` doppelklicken, oder in PowerShell:

   ```powershell
   irm https://raw.githubusercontent.com/svensteiner/agenten-vorlage/main/installieren.ps1 | iex
   ```

3. OpenWorker starten, links unter *Coworker* einen Spezialisten wählen, den Ordner mit den
   Unterlagen öffnen und den Auftrag in eigenen Worten schreiben.

Schritt 2 installiert bei Bedarf Python, holt AgentKit (ohne Git), installiert alle Spezialisten
samt Skills in OpenWorker, gibt sie frei und trägt die Werkzeug-Server ein, egal ob OpenWorker
gerade läuft. Derselbe Schritt bringt später Updates.

## Autonom arbeiten

```powershell
agentkit lauf bmd-buchungsvorschlag --ordner "C:\Mandanten\Huber" --auftrag "Buchungsvorschläge Oktober 2026 nach buchungen.csv, Rückfragen nach pruefliste.md"
```

Der Lauf nutzt OpenWorker ohne Rückfragen und ohne Freigabe-Dialoge; die Werkzeug-Server dürfen
nur im angegebenen Ordner arbeiten. Das Protokoll liegt unter
`%APPDATA%\coworker\agentkit-laeufe`. Zeitgesteuert geht dasselbe über OpenWorkers Zeitpläne.

## Prüfen

```powershell
$env:ANTHROPIC_API_KEY = "<Schlüssel>"; agentkit pruefen
```

Läuft jeden Prüffall aller Spezialisten isoliert (eigener Arbeitsordner, eigener OpenWorker-Zustand,
keine Web-Werkzeuge) und meldet je Fall bestanden oder die konkreten Abweichungen, mit Dauer und
Kosten. `agentkit pruefen linkedin-post --fall pilotkunde` prüft einen einzelnen Fall.

## Erweitern

Neue Skills, Spezialisten und Werkzeuge: [docs/BAUKASTEN.md](docs/BAUKASTEN.md).

## Ohne Modell

```powershell
agentkit kennzahlen "C:\Mandanten\Musterbau GmbH" --unternehmen "Musterbau GmbH" --jahr 2026
```

```powershell
agentkit bmd-pruefen "C:\Mandanten\Huber\buchungen.csv"
```

Die alte eigene Agenten-Engine (Cockpit, Backends, Workflow) liegt im Git-Tag
`archive/agentkit-eigene-engine-2026-12-06`.

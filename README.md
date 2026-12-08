# AgentKit — Fachspezialisten für OpenWorker

[OpenWorker](https://github.com/andrewyng/openworker) (MIT) ist die Arbeitsumgebung: Desktop-App,
Modellwahl, Freigaben, Audit-Protokoll, Sandbox, Zeitpläne. AgentKit liefert die Spezialisten
dafür, und zwar so, dass ihre Ergebnisse nachprüfbar sind:

- **Exakte Werkzeuge statt Rechnen im Modell.** Kennzahlen, URG-Prüfung und BMD-Importprüfung
  rechnet Python-Code (MCP-Server `agentkit-finanzanalyse`, `agentkit-bmd`, `agentkit-dokumente`).
  Das Modell schreibt nur den Text; jede Zahl in Memo und Liquiditätsvorschau wird gegen die
  Rechnung geprüft.
- **Echte Belege lesen.** `agentkit-dokumente` liest PDF, Excel (.xlsx) und Word (.docx) mit Anker
  je Zeile oder Zelle (`Saldenliste!C5;118350`, `Seite 2, Zeile 14`). Zahlen bleiben exakt; eine
  Formel ohne berechneten Wert wird gemeldet statt als 0 gelesen.
- **Fachwissen als Skills** (UGB-Abschluss, EKR-Kontenrahmen, BMD-Importformat, Monatsbericht …),
  gemeinsam genutzt von allen Spezialisten.
- **Autonome Prüffälle.** Jeder Spezialist hat Beispielfälle; `agentkit pruefen` lässt sie
  unbeaufsichtigt in OpenWorker laufen und prüft das Ergebnis maschinell.

| Spezialist | Ergebnis |
|---|---|
| `finanzanalyse` | Memo zum Jahresabschluss, jede Zahl belegt ([Format](docs/FINANZANALYSE.md)) |
| `bmd-buchungsvorschlag` | `buchungen.csv` für BMD NTCS (geprüft) und Prüfliste für Rückfragen, mit Dubletten-Warnung, camt.053-Kontoauszug samt Saldenprobe und IBAN-Prüfung |
| `controlling-monatsbericht` | Soll/Ist-Bericht mit Vorjahresvergleich aus CSV, Excel, PDF und Word, jede Zahl mit Zellanker, UGB-Abschlussfragen |
| `liquiditaetsvorschau` | 13-Wochen-Liquiditätsvorschau mit tiefstem Stand, Band und benannten Risiken, jede Zahl geprüft (Planungshilfe) |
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

Wiederkehrende Arbeit: im Spezialisten sagen „Mach das jeden Monat“. Bei Werkzeugfreigaben
„Immer erlauben“ wählen, dann fragt er dafür nicht mehr nach.

## Prüfen

```powershell
$env:ANTHROPIC_API_KEY = "<Schlüssel>"; agentkit pruefen
```

Läuft jeden Prüffall aller Spezialisten isoliert (eigener Arbeitsordner, eigener OpenWorker-Zustand,
keine Web-Werkzeuge) und meldet je Fall bestanden oder die konkreten Abweichungen, mit Dauer und
Kosten. `agentkit pruefen linkedin-post --fall pilotkunde` prüft einen einzelnen Fall.

`agentkit pruefen finanzanalyse --wiederholungen 3` lässt jeden Fall dreimal laufen und meldet
`OK 3/3`, `WACKELIG 2/3` oder `FEHLER 0/3`; bestanden ist ein Fall nur bei 3/3. Geprüft werden
auch die Werkzeugaufrufe (z. B. dass das Memo wirklich mit `kennzahlen_berechnen` entstanden ist).
Jeder Lauf landet in `%APPDATA%\coworker\agentkit-pruefung\verlauf.jsonl`; `agentkit pruefen
--verlauf` zeigt den letzten Stand je Fall und markiert `REGRESSION` und `NEU`. Fälle mit Rubrik
bewertet zusätzlich ein Richtermodell (Claude Haiku 5.5); `--kalibrieren` prüft, ob der Richter
`beispiel_gut` annimmt und `beispiel_schlecht` ablehnt.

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

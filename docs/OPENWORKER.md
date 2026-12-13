# OpenWorker installieren und AgentKit einrichten

## 1. OpenWorker

Installation laut [github.com/andrewyng/openworker](https://github.com/andrewyng/openworker)
(Desktop-App). Den Modellschlüssel (z. B. Anthropic) in OpenWorker unter Einstellungen eintragen.

## 2. AgentKit

### Im Windows-Paket

Im entpackten Ordner `START.md` lesen. Der Offline-Starter nutzt ein eigenes Python-Umfeld. Wenn OpenWorker im Suchpfad liegt, entfällt `--openworker` samt Pfad.

```powershell
.\AgentKit.cmd installieren --openworker "C:\Pfad\zu\openworker.exe"
.\AgentKit.cmd beispiel finanzanalyse
.\AgentKit.cmd einrichten --ordner "C:\Pfad\zum\Beispiel"
.\AgentKit.cmd selbsttest
```

Die beiden Beispielpfade durch den lokalen Programmpfad und den zuvor ausgegebenen Ordner ersetzen. Für die Befehle in dieser Anleitung entspricht `.\AgentKit.cmd` dem Aufruf `python -m agentkit`. Bei einem Versionswechsel die Einrichtung für den freigegebenen Ordner erneut ausführen, damit die Werkzeuge das aktualisierte Paket verwenden.

### Im vollständigen Quellordner

Den gewünschten Stand von GitHub vollständig herunterladen und prüfen. Im entpackten Quellordner `AgentKit-installieren.cmd` doppelklicken oder in PowerShell `.\installieren.ps1` aufrufen. Das Skript installiert bei Bedarf Python 3.12 über winget, installiert die lokale AgentKit-Version mit pip und richtet auf einem neuen System einen Testordner unter `%LOCALAPPDATA%\AgentKit\Beispiel` ein. Dafür wird eine Internetverbindung benötigt.

### Ergebnis der Einrichtung

- alle Spezialisten samt Skills unter `%APPDATA%\coworker\personas-installed\<id>`,
  freigegeben in `personas.json`; läuft OpenWorker gerade, über dessen Installations-Schnittstelle.
  Jedes Manifest wird vorher nach OpenWorkers Regeln geprüft und nach dem Schreiben noch einmal;
  ein Spezialist, der durchfällt, wird wieder entfernt und gemeldet,
- die Skills bleiben in den Spezialisten-Ordnern; nach `%APPDATA%\coworker\skills` kopiert die
  Einrichtung nichts (siehe unten),
- in `%APPDATA%\coworker\mcp.json` die Server `agentkit-finanzanalyse`, `agentkit-bmd`,
  `agentkit-dokumente` und `agentkit-abschluss` (andere Einträge bleiben erhalten),
- zum Schluss `python -m agentkit selbsttest` ohne Modellaufruf; das Ergebnis wird nur angezeigt,
  die Installation scheitert nie daran.

Wer Python schon hat: `python -m pip install https://github.com/svensteiner/agenten-vorlage/archive/refs/heads/main.zip`
und danach `python -m agentkit`.

Die Server fragen vor jedem Aufruf nach Freigabe (`requires_approval`), solange OpenWorker nicht
im Auto-Modus läuft. `python -m agentkit einrichten --ordner C:\Pilot\Musterfirma` begrenzt die Werkzeuge
auf diesen vorhandenen Ordner. Ohne Freigabe bleiben die Fachwerkzeuge gesperrt. Updates bringt derselbe Installationsschritt. Im Selbsttest und in den
Meldungen heißen die MCP-Server „Werkzeug-Server“.

## Aus dem Quellstand (Entwicklerrechner)

Liegt OpenWorker als Checkout neben diesem Repository (`..\openworker`, mit `.venv` und
`surfaces\gui\node_modules`), startet ein Befehl Server, Oberfläche und Browser und richtet alle
Spezialisten aus diesem Repository ein:

```powershell
powershell -ExecutionPolicy Bypass -File .\Start-OpenWorker.ps1 -Workspace "C:\Pilot\Musterfirma"
```

Die MCP-Einträge setzen `PYTHONPATH` auf genau diese AgentKit-Kopie, damit keine ältere, im selben
Python installierte Version geladen wird.

## Unbeaufsichtigt

`lauf` erfordert `AGENTKIT_LAUFORDNER` mit dem absoluten Pfad genau des Arbeitsordners. Die Sperrdatei `STOP` verhindert neue Läufe. Für das Beispiel siehe [README](../README.md). Die Freigabe bezieht sich auf diesen Befehl. Die OpenWorker-App, Plugins, Modelle und der Host benötigen eigene Zugriffsregeln.


`python -m agentkit lauf` und `python -m agentkit pruefen` rufen `openworker run` auf (Freigaben übersprungen, Fragen
automatisch beantwortet, keine Web-Werkzeuge). Gefunden wird OpenWorker über `OPENWORKER_EXE`,
dann über `PATH`, dann im Checkout neben diesem Repository. Isolierte Prüfläufe mit Claude lesen den
Schlüssel aus `ANTHROPIC_API_KEY`; `agentkit lauf` nutzt die Einstellungen von OpenWorker.

## Bekannte Upstream-Lücken und Workarounds

Stand OpenWorker `83dc779`. Diese Punkte gehören eigentlich in OpenWorker; bis sie dort gelöst
sind, fängt AgentKit sie ab.

- **Ein falsches Manifest verhindert den Start.** OpenWorker liest beim Start alle Manifeste unter
  `personas-installed` und fängt einen Fehler dort nicht ab: ein einziges falsches Feld (etwa
  `group: finance`) und die App startet nicht. AgentKit prüft deshalb jedes Manifest nach
  denselben Regeln (Werkzeuge, `default_permission_mode`, `group`, `team`, `approval_guidance`
  höchstens 2400 Zeichen, `version` als Text, `coverage`, `recommends` nur mit Servern aus
  `mcp:` und Connectoren aus `connectors:`, `media/` nur mit kleinen Bildern), prüft das
  geschriebene Bundle noch einmal und entfernt es, wenn es durchfällt. Die gespiegelten Regeln
  stehen in `agentkit/spezialisten.py`; der Test `test_openworker_parses_every_bundle` vergleicht
  sie mit einem OpenWorker-Checkout (`..\openworker` oder `OPENWORKER_SOURCE`) und lässt jeden
  Spezialisten von OpenWorkers eigenem Parser lesen.
- **Unbeaufsichtigte Läufe finden die Skills eines Spezialisten nicht.** Die App lädt Skills aus
  dem Spezialisten-Ordner, `openworker run` dagegen nur aus `%APPDATA%\coworker\skills`
  (`coworker/headless/runner.py` übergibt beim Bau der Engine keine zusätzlichen Skill-Ordner).
  Würde die Einrichtung die Skills dorthin kopieren, stünden sie im Menü jedes Coworkers, auch des
  Standard-Coworkers, und überdeckten die Kopien im Spezialisten. Deshalb kopiert nur
  `agentkit pruefen` die Skills des einen Spezialisten, und zwar in den eigenen, isolierten
  OpenWorker-Zustand des Prüflaufs (`skills_global`). `agentkit lauf` leiht sie für die Dauer des
  Laufs in `%APPDATA%\coworker\skills` aus: gezählt in `.agentkit-lauf.json`, geschützt durch die
  Sperrdatei `.agentkit-lauf.lock` (Sperren älter als 2 h werden übernommen), damit mehrere Läufe
  gleichzeitig laufen dürfen. Ein Ordner wird erst entfernt, wenn der letzte Lauf, der ihn nutzt,
  fertig ist; eigene Skill-Ordner und Ordner, deren Zählerstand verloren ging, bleiben unangetastet.
  Ausleihen hart beendeter Läufe (Prozess weg oder älter als 6 h) räumt der nächste Lauf auf,
  Strg+C gibt sie sofort zurück.
  Geplante Läufe aus der App laden die Skills selbst.
- **Empfohlene MCP-Server erscheinen immer als „nicht verbunden“.** OpenWorker zeigt einen Eintrag
  unter `recommends: - mcp:` mit einem „Hinzufügen“-Knopf, auch wenn der Server in `mcp.json`
  eingetragen ist. Weil AgentKit seine Server bei der Einrichtung selbst einträgt, verzichtet
  `finanzanalyse` auf die Empfehlung und sagt das in seiner Beschreibung.
- **Fortschritt und Ergebnis.** Die Fortschrittsanzeige entsteht nur aus `todo_write`, und ein
  Link `[Titel](artifact:<Pfad>)` öffnet das Ergebnis mit einem Klick. Der Standard-Coworker hat
  das in seinem eingebauten Prompt, ein Spezialist nicht; jeder Prompt bekommt deshalb die zwei
  Sätze aus `PROMPT_FORTSCHRITT` und `PROMPT_ERGEBNIS`.

Mögliche kleine Upstream-Änderungen (noch nicht eingereicht): Skill-Ordner der Persona auch im
headless-Lauf übergeben, Preiszeilen für die 5.5-Modelle in `prices.yaml`, eine `recommends`-
Empfehlung als verbunden zeigen, wenn der Server in `mcp.json` steht.

# AI Studio — lokaler Arbeitsraum mit eigenen Assistenten

AI Studio verbindet eine Browseroberfläche mit portablen AgentKit-Agenten. Assistenten
anlegen, Modell und Workspace auswählen, Aufträge ausführen, Nachweise prüfen und auf
abgeschlossenen Ergebnissen aufbauen — mit dauerhaftem lokalem Verlauf.

```powershell
python -m pip install -e ".[execution]"
.\Start-AI-Studio.ps1
# http://127.0.0.1:8765
```

## Fachagenten mit gemeinsamer Assistenz-Arbeitsweise

Neue Packs erhalten die gleichen Regeln für verifizierte Ergebnisse, Freigaben,
kurze Rückmeldungen und offene Zusagen. Das Profil `assistant` ist für
Geschäftsassistenz; die Fachprofile behalten ihre Fachrollen und Prüfregeln.

```powershell
python -m agentkit init .\agents\geschaeftsassistenz --profile assistant --name geschaeftsassistenz --company "Meine Firma"
python -m agentkit validate --agent .\agents\geschaeftsassistenz
```

Der lokale Runner hat keine eigene Mail-, Kalender- oder Hintergrundanbindung.
Ein Host muss solche Werkzeuge bereitstellen und freigeben; ohne Scheduler liefert
der Agent einen nächsten Prüfschritt, aber keine aktive Überwachung.
Bereits erzeugte Packs behalten ihre Vorgaben; vorhandene Verläufe werden nicht verändert.

Die optionale [Offline-Wake-Queue](docs/ALWAYS-ON.md) erprobt gespeicherte
Ereignisse, Zeitgeber und Wiederanlauf. Sie richtet keinen Hintergrunddienst ein.

## Jetzt selbst mit echten Agenten arbeiten

Der X-Wachstumsagent erzeugt aus dem laufenden Marketingbot einen kuratierten Snapshot
ohne Code, Zugangsdaten oder Browserprofile. Er startet mit Codex und einer vorbereiteten
read-only Wachstumsanalyse:

```powershell
& .\Start-Marketing-Agent.ps1
```

Der Coding-Agent setzt einen Auftrag in einem sauberen Git-Repository um und aendert nur die
freigegebenen Dateien. Committet wird nichts; danach `git diff` ansehen
([Anleitung](docs/CODING-AGENT.md)):

```powershell
agentkit code "C:\Pfad\zum\repository" --auftrag "Fehler beschreiben" --dateien "src\modul.py, tests\test_modul.py"
```

Vor dem Übernehmen kann ein zweiter Agent die Änderung prüfen (`agentkit review` oder
`agentkit code ... --review`).

Die Finanzanalyse macht aus Bilanz und GuV ein Memo an die Geschäftsführung. Die Kennzahlen
rechnet das Programm, jede Zahl im Memo wird gegen die Daten geprüft
([Anleitung](docs/FINANZANALYSE.md)):

```powershell
agentkit finanzanalyse "C:\Mandanten\Musterbau GmbH" --jahr 2026
```

Dieselbe Finanzanalyse läuft auch als Coworker in der Desktop-App
[OpenWorker](docs/OPENWORKER.md); AgentKit liefert dort die Kennzahlen und die Zahlenprüfung.

Der Marketing-Launcher oeffnet AI Studio, waehlt den passenden Agenten und fuellt einen ersten
Auftrag vor. Der Text bleibt vor dem Absenden editierbar. Er startet keinen zweiten
Bot-Prozess und fuehrt selbst keine Live-X-Aktion aus. AI Studio ist im lokalen Modus ein
Single-Owner-Server; Startpraeferenzen und der kuratierte Workspace werden beim Start geladen.

Der Agentic-Gesamtauftrag ist noch nicht abgenommen; offene Nachweise stehen in
[STATUS.md](STATUS.md) und der [Agentic-Abnahme](docs/AGENTIC-ACCEPTANCE.md). Die
historische MVP-Quote ist keine Produktionsfreigabe oder allgemeine Zuverlaessigkeitsquote.

Der aktuelle Stand enthält zwei klar getrennte Betriebsarten. Der lokale
Single-Owner-MVP ist mit 11 von 11 verbindlichen Bereichen abgenommen. Zusätzlich
gibt es einen **öffentlichen Single-Tenant-Mehrbenutzer-Release-Candidate** hinter
OIDC- und TLS-Proxy: getrennte Nutzerzustände, CSRF- und Origin-Schutz, Rollen,
Rate- und Speichergrenzen, manipulationsgeprüfte Auditkette sowie eine gehärtete
Container-Vorlage. Im öffentlichen Modus laufen nur Demo und optional DeepSeek mit
begrenzten Text-/Dateiwerkzeugen; Codex, `run_pytest`, beliebiger Fremdcode und
binäre Anhänge sind dort gesperrt.

Der Quellstand ist lokal geprüft, aber eine konkrete Internet-Installation ist erst
nach realer OIDC-/TLS-, Backup-, Last- und unabhängiger Sicherheitsabnahme freigegeben.
Die Demo funktioniert ohne Modellzugang; reale Codex-Luna-Läufe belegen weiterhin den
separaten lokalen Modus.
Die 11/11-Zahl ist eine Funktionsumfangsquote, keine Fehlerwahrscheinlichkeit oder
Code-Coverage; aktuell gemessen sind 80 % kombinierte Line-/Branch-Coverage.
[Abnahme und offene Grenzen](docs/PRODUCT-READINESS.md),
[Betrieb und Wiederherstellung](docs/OPERATIONS.md),
[öffentliche Bereitstellung](docs/PUBLIC-DEPLOYMENT.md),
[GitHub-Auswahl](docs/GITHUB-ADOPTION.md).

DeepSeek, Codex und die Browser-Demo zeigen vor Dateiänderungen konkrete
Aktionsfreigaben. Codex liefert dafür read-only Vorschläge; ein lokaler Allowlist-
Host-Executor führt exakt bestätigte Aktionen aus. Native per-tool interception der
Codex CLI wird nicht behauptet. [Ablauf und Grenzen](docs/ACTION-APPROVALS.md).

Die CLI begrenzt Schreibaktionen mit wiederholtem `--allow-write DATEI` auf eine
vom Host festgelegte Dateiliste. `--autonomous-writes` erlaubt diese Aktionen ohne
einzelne Zustimmung und verlangt eine solche Liste. Projektausfuehrung bleibt
dabei gesperrt. Die Python-API bietet dieselbe Policy; das lokale Cockpit kann
optionale hostseitige Profile mit exakten Schreiblisten verwenden. Ohne Profil bleiben
die bisherigen Freigaben aktiv; oeffentliches Hosting akzeptiert keine Hostprofile.
[Strikte Schreibrechte](docs/WRITE-POLICY.md).

Ein Host kann ausserdem mit `--test-policy DATEI` eine feste vollstaendige Testsuite,
Container-Image, Abhaengigkeitssperre und Snapshot-Dateiliste pinnen. Der Agent kann
nur diese Suite ohne Pfad- oder Kommandoargumente anfordern; `run_pytest` bleibt in
diesem Modus gesperrt. Ein erfolgreicher Host-Testbeleg und ein separates Review
sind beide Voraussetzung fuer den Abschluss. Ein lokales Cockpit-Profil kann ein
hostseitig gepinntes Manifest binden; der Browser waehlt nur die passende Profil-ID.
Oeffentliches Hosting exponiert diese Hostausfuehrung nicht.
[Isolierte Hosttests](docs/ISOLATED-TEST-EXECUTION.md).

Arbeitsdialoge unterstützen UTF-8-Textanhänge bis 32 KiB sowie PDF-, DOCX-, XLSX-
und PPTX-Dokumente bis 2 MiB. Extrahierter Text dient als Referenz; die Originaldateien
bleiben im Verlauf und lassen sich unverändert herunterladen. PNG/JPEG-Bilder
unterstützen lokale Windows-Texterkennung; das Modell erhält den erkannten Text.
Keine OCR für Scan-PDFs und keine visuelle Bildanalyse.
[Formate, Grenzen und Speicherung](docs/ATTACHMENTS.md).

DeepSeek-Zugangsdaten lassen sich unter `/settings` für das Windows-Benutzerkonto
verschlüsselt speichern. Speichern führt keinen kostenpflichtigen Modelltest aus.
[Provider-Einrichtung und Grenzen](docs/PROVIDERS.md).

Unter `/assistants` lassen sich Assistenten aus der Neuauswahl archivieren und
wiederherstellen sowie ihre Beschreibung und Vorgaben bearbeiten. Neue Aufträge
übernehmen die Änderungen; bestehende Läufe behalten ihre gespeicherten Vorgaben.
[Assistentenverwaltung](docs/ASSISTANT-MANAGEMENT.md).

Öffentliche GitHub-Textdateien lassen sich im Dialog zuerst als Vorschau laden und
dann als Quellen-Snapshot anhängen. Kein Login, keine GitHub-Schreibaktionen.
[GitHub-Connector](docs/GITHUB-CONNECTOR.md).

## Plug-and-play: eine Tätigkeit = ein Ordner

Neue Tätigkeiten brauchen keinen Code. Ein Plugin besteht aus `plugin.yaml` plus Markdown-Rollen und
`SKILL.md`-Skills, und `agentkit use` startet es mit einem Befehl:

```powershell
agentkit plugins
agentkit use controlling-monatsbericht --job monatsbericht --param periode=2026-10 --workspace C:\Daten\Kunde --backend anthropic
agentkit plugin new angebot-schreiben --dir C:\Users\botrunner\agentkit-plugins
```

Mitgeliefert werden `controlling-monatsbericht`, `recherche-brief`, `linkedin-post` und
`bmd-buchungsvorschlag` ([Produktblatt](docs/BMD-BUCHUNGSVORSCHLAG.md)).
Format, Sicherheitsregeln und Evals stehen in [docs/PLUGINS.md](docs/PLUGINS.md), Strategie und Zielkriterien in
[docs/STRATEGIE-PLUG-AND-PLAY.md](docs/STRATEGIE-PLUG-AND-PLAY.md).

## AgentKit — eine Vorlage, viele Agenten

Eine gemeinsame Basis für Programmierung, Recherche, Marketing, Sales und Support.
Jeder Agent besteht aus **Identität + Rollen + ausgewählten Skills + austauschbarer Laufzeit**.
Der Workflow wählt nach jedem Ergebnis den nächsten Schritt; es gibt keine feste Kette
aus Planer, Entwickler und Tester.

Verfrühte Abschlüsse werden zur begrenzten Nacharbeit an den Planer zurückgegeben.
Den aktuellen Nachweisstand und die verbleibenden Anforderungen an vollständige
Autonomie dokumentiert die [Agentic-Abnahme](docs/AGENTIC-ACCEPTANCE.md).

Für den direkten Wiedereinstieg einer LLM steht der aktuelle Projektstand in
[`STATUS.md`](STATUS.md).

Die Vorlage wurde auf dein Projekt `C:\Users\botrunner\projects\AI-Company` abgestimmt.
Paperclip bleibt die Company-Steuerung. Für die Ausführung gibt es einen kleinen lokalen
Runner mit Codex-Adapter sowie portable Agentenpakete für DeepSeek Harness.

## Schnellstart unter Windows

Python 3.11 oder neuer. Aus diesem Verzeichnis:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[execution]"
.\.venv\Scripts\python.exe -m agentkit profiles
.\.venv\Scripts\python.exe -m agentkit init generated\mein-cto --profile developer --name mein-cto
.\.venv\Scripts\python.exe -m agentkit run --agent generated\mein-cto --backend demo --task "Dynamischen Workflow demonstrieren"
```

Die **Offline-Demo** benötigt keinen API-Key und erzeugt `workspace/demo-result.md`.
Sie ist ein deterministischer Funktionstest, kein Sprachmodell und kein Löser beliebiger Aufgaben:
Erstellen → Review schlägt fehl → Korrektur → Review besteht → Abschluss.
Entscheidungen und Ergebnisse stehen in `.runs/<run-id>/state.json` im Agentenpaket.

Die Oberfläche **AI Studio** liegt unter `cockpit/`. Sie nutzt dieselbe Engine wie die CLI,
bietet Assistentenerstellung, Backend-/Modellauswahl, Auftragsverlauf, Folgeaufträge,
dauerhafte Dialoge unter `/chat`, Fortschritt, Nachweise, Artefakt-Downloads und
kontrollierte Wiederaufnahme. Dialoge erhalten den bisherigen sichtbaren Gesprächskontext;
bei Erreichen der Kontextgrenze wird ausdrücklich angehalten. Der Server
akzeptiert ausschließlich lokale Loopback-Adressen:

```powershell
python cockpit\server.py
# danach http://127.0.0.1:8765 öffnen
```

Die Oberfläche ist ein lokaler Bedienlayer. Company-weite Ziele und
Agentenverwaltung bleiben in Paperclip; das Cockpit eignet sich für einzelne Aufträge und
später als Paperclip-Adapter.

## Öffentlicher Mehrbenutzerbetrieb

Der öffentliche Einstiegspunkt ist `python -m cockpit.public_server`; er startet nur
mit `AGENTKIT_PUBLIC=1` und gültigen dateibasierten Secrets. Er darf ausschließlich
hinter dem mitgelieferten OIDC-/TLS-Proxy betrieben werden. Jeder Nutzer erhält einen
opaken, getrennten Agenten-, Workspace- und Zustandsbaum. Browser erhalten nur
Ressourcen-IDs, keine Hostpfade oder gespeicherten Modellfortsetzungen.

Die produktionsnahe Compose-Vorlage, die vollständige Variablenliste, Secret-Erzeugung,
Abnahmeschritte, Backup und Rollback stehen in
[docs/PUBLIC-DEPLOYMENT.md](docs/PUBLIC-DEPLOYMENT.md). Für einen sicheren ersten
Smoke-Test `AGENTKIT_PUBLIC_BACKENDS=demo` verwenden; DeepSeek erst nach Einspielen
des serververwalteten Provider-Secrets aktivieren.

In diesem Arbeitsordner sind `generated/mein-cto` und `generated/ai-studioxyz` bereits
vorbereitet. Dafür den `init`-Schritt überspringen oder einen neuen Verzeichnisnamen wählen;
vorhandene Pakete werden bewusst nicht überschrieben.

## Wirklich programmieren mit Codex

Codex CLI muss installiert und angemeldet sein. Aktuell geprüft wird CLI 0.159.2 mit
`--ignore-user-config`. `doctor` prüft die lokale Verfügbarkeit. Ein echter Lauf nutzt
standardmäßig `gpt-5.6-luna` mit niedrigem Reasoning und kann dessen Kontingent verbrauchen.

```powershell
.\.venv\Scripts\python.exe -m agentkit doctor
.\.venv\Scripts\python.exe -m agentkit run --agent generated\mein-cto --backend codex --task "Erstelle eine Python-Funktion zur Normalisierung von Telefonnummern mit dokumentiertem Eingabeformat und passenden Tests."
```

Das Arbeitsverzeichnis ist zunächst `generated/mein-cto/workspace`. Für ein vorhandenes
Repository `--workspace "C:\Pfad\zu\einem\isolierten\Checkout"` ergänzen. Für parallele
Implementierungen getrennte Git-Worktrees verwenden. `--model` ist optional; ohne Angabe
gilt `gpt-5.6-luna`. Authentifizierung bleibt erhalten. Unter Windows übernimmt der Adapter
ausschließlich die bereits eingerichtete Auswahl `[windows].sandbox` (`elevated`
oder `unelevated`); fehlt diese, bricht er vor einem Modellaufruf ab. Sonstige globale
CLI-Einstellungen werden für diesen Prozess ignoriert. Der Adapter setzt Rollen-Sandbox, Netzwerkgrenze und Modell
explizit und aktiviert keinen Fast-Tier-Aufpreis. Die globale Konfiguration bleibt unverändert.

Für einen direkten DeepSeek-API-Pilot steht zusätzlich `--backend deepseek` bereit. Dafür
`DEEPSEEK_API_KEY` nur lokal als Umgebungsvariable setzen und einen separaten Test-Workspace
verwenden. Details stehen in [docs/DEEPSEEK.md](docs/DEEPSEEK.md).

Der Koordinator läuft read-only. Schreibende Rollen nutzen `workspace-write`, Reviewer
read-only. Ein Reviewer kann für einen schreibenden Testlauf einen Entwickler-Schritt
anfordern. Der Runner verwendet keinen Sandbox-Bypass. Tools/Netzwerkzugriff außerhalb
der CLI-Sandbox hängen weiterhin von deiner Host-Konfiguration ab.

Auf der elevated-Windows-Sandbox können neu erzeugte Dateien für den Host direkt
unlesbar bleiben. AI Studio lädt ein vom Auftrag gemeldetes Codex-Artefakt in diesem
Fall über den offiziellen App-Server mit read-only-Sandbox und deaktiviertem Netzwerk.
Der Pfad bleibt auf den Workspace begrenzt; Größe, Länge und SHA-256 werden geprüft.
Der reale Qualifikationslauf schrieb und prüfte `RESULT.txt` bytegleich und exportierte
den Marker `STUDIO-FACT-4729` in 101,61 Sekunden. Details:
[Live-Qualifizierung](docs/LIVE-QUALIFICATION.md).

### Modelle fuer Reparatur und Review

CLI und Python-API koennen ein ausdruecklich konfiguriertes Reparaturmodell und
ein separates Reviewmodell verwenden:

```powershell
python -m agentkit run --agent generated\mein-cto --backend codex --model gpt-6-luna --repair-model gpt-6.1-sol --review-model gpt-6.1-sol --task "Behebe den reproduzierten Fehler und pruefe die Regressionen."
```

Der Planer bleibt beim primaeren Modell. Nach standardmaessig zwei abgeschlossenen
`needs_revision`-Berichten seit dem letzten erfolgreichen, belegten Review werden
weitere Worker-Auftraege an das Reparaturmodell gegeben. `--repair-after` setzt
die Schwelle auf 1 bis 10. Das Reviewmodell wird anhand der registrierten
Reviewfaehigkeit gewaehlt. Provider, Zeit-/Schritt-/Fehlerbudgets und Freigaben
bleiben erhalten; Exceptions und unbekannte Ausgaenge werden nicht automatisch
wiederholt. Die ausgefuehrte Modellauswahl steht in `history[].model_route`.

Beim Fortsetzen einer ausstehenden Freigabe dieselben Routingoptionen angeben;
eine geaenderte Modellpolicy macht die alte Freigabe ungueltig. Die Optionen
funktionieren auch mit den anderen Modellbackends, wechseln aber keinen Provider.
Die Laufzeit kennt keine aktuellen Modellpreise und erzwingt damit keine
Geldausgabenobergrenze. Die Browseroberflaeche verwendet weiterhin ein festes Modell.

## DeepSeek Harness

Dein vorgeschlagener [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)
ist ein sinnvoller Ausführungshost: Plugins und native Sessions bleiben dort, unsere
Rollen und Skills bleiben portabel. Siehe den [konkreten Startweg](docs/DEEPSEEK.md).

```powershell
.\.venv\Scripts\python.exe -m agentkit native-prompt --agent generated\mein-cto --task "Untersuche die Aufgabe und waehle passende Skills. Erstelle einen kleinen getesteten Prototyp." | Set-Content -Encoding utf8 generated\mein-cto\TASK.md
```

`TASK.md` kann anschließend in der Harness-Oberfläche verwendet oder an dessen Headless-CLI
übergeben werden. Das ist **nativer Harness-Betrieb**, kein implementierter DSH-Backendadapter:
AgentKit-Limits und Sperren wirken dort nicht; die entsprechenden Regeln muss der Host tragen.

## Agenten-Baukasten

Alle Agenten verwenden dieselbe Laufzeit. Ein Profil ist ein getesteter Satz aus Rollen,
Skills, Sandbox-Grenzen und Review-Gates. Ein Skill ist ein portables `SKILL.md`-Paket;
er fuegt einer Rolle Fachwissen hinzu, ohne den Runner zu forken. So entstehen aus demselben
Baukasten ein Coding-Agent und ein Buchhaltungsagent:

```powershell
python -m agentkit init generated\mein-coding-agent --profile developer --name mein-coding-agent --company AI_Studioxyz
python -m agentkit init generated\mein-buchhaltungsagent --profile bmd-tax-advisor --name mein-buchhaltungsagent --company AI_Studioxyz
```

In AI Studio zeigt **Assistent erstellen** zu jedem Profil die enthaltenen Rollen und das
Review-Gate. Der Agent wird als eigenes portables Paket erzeugt; die gemeinsame Engine bleibt
unveraendert.

Fuer eine freie Zusammenstellung lassen sich Bibliotheksrollen und Zusatzskills direkt stecken:

```powershell
python -m agentkit init generated\buchhaltung-custom `
  --role tax-advisor --role bmd-operator --role tax-reviewer --role researcher `
  --skill researcher:bookkeeping-review `
  --name buchhaltung-custom --company AI_Studioxyz

python -m agentkit init generated\coding-mit-finanzpruefung `
  --profile developer --skill researcher:bookkeeping-review `
  --name coding-mit-finanzpruefung --company AI_Studioxyz
```

Jede gewaehlte Rolle bringt ihre Standardskills mit; `--skill ROLLE:SKILL` steckt weitere
gepruefte Bibliotheksbausteine dazu. Skills sind Anweisungs- und Wissenspakete. Reale Buchungen,
X-Posts oder Deployments benoetigen weiterhin einen getrennten, freigegebenen Adapter.

### Skills nachtraeglich ein- und ausstecken

Aus dem Vorlagen-Ordner:

```powershell
python -m agentkit skills
$agent = 'generated\geschaeftsassistenz'
python -m agentkit init $agent --profile assistant --name geschaeftsassistenz --company "Meine Firma"
python -m agentkit add-skill --agent $agent --skill inbox-triage
python -m agentkit add-skill --agent $agent --skill meeting-brief
python -m agentkit add-skill --agent $agent --skill interim-cfo-screen --role researcher
python -m agentkit skills --agent $agent
python -m agentkit remove-skill --agent $agent --skill inbox-triage
```

`init` ist nur fuer ein neues Paket. Bei einem vorhandenen Paket einfach dessen Pfad setzen;
Schritte zum Ein- oder Ausstecken zwischen Laeufen ausfuehren. Beim Einstecken ohne `--role` wird die einzige
schreibende Rolle gewaehlt, ersatzweise die eindeutige Fachrolle. Bei mehreren Kandidaten
`--role` angeben. Beim Ausstecken ist `--role` nur bei mehrfacher Zuordnung noetig.
Von keiner Rolle mehr genutzte Pakete
werden ausserhalb der aktiven Skill-Erkennung aufbewahrt. Erneutes `add-skill --skill NAME`
aktiviert die lokale Kopie wieder. Bestehende Pakete werden nicht automatisch aktualisiert.

Beim naechsten Auftrag waehlt die Laufzeit passende zugeordnete Skills aus und laedt nur deren
Anleitung vollstaendig. Die drei Beispiele funktionieren mit bereitgestellten Mails, Einladungen oder
Angeboten. Live-Zugriff auf Gmail, Kalender, Websuche und Zeitplaene haengt von den Werkzeugen des
gewählten Backends und den Freigaben ab. Ein Skill schaltet keine Werkzeuge oder Rechte frei.

Aktuelle Anleitungen: [Gmail und Google Kalender](docs/GOOGLE-WORKSPACE.md) und
[beaufsichtigter BMD-Desktop-Pilot](docs/BMD-DESKTOP-PILOT.md).
Der Google-Pilot liest lokal ueber Googles offizielle MCP-Server. Er speichert
keine Google-Inhalte in Agentenlaeufen und bietet keine Schreibaktionen an.

Ein konkreter Agent liegt unter
[`agents/bmd-tax-advisor`](<C:/Users/botrunner/Documents/ChatGPT/AGenten vorlage/agents/bmd-tax-advisor>).
Er ist für BMD NTCS und österreichische Steuerberatung vorbereitet, nutzt aber ohne einen
freigegebenen Adapter nur Preview-/Importpläne und keine echte Verbuchung.

| Wiederverwendbares Profil | Geeignet für |
|---|---|
| `developer` | Implementierung, Debugging, Recherche und Review durch eine separate read-only Rolle |
| `research` | Recherche mit Quellen und Entscheidungsvorlagen |
| `assistant` | Geschaeftsassistenz, Nachverfolgung, Recherche und separates Review |
| `marketing` | Content-Entwürfe mit Recherche und Review |
| `sales` | Lead-Qualifizierung und Antwortentwürfe |
| `support` | Supportanalyse und Antwortentwürfe |
| `company` | Koordinator mit allen sieben Spezialisten |
| `bmd-tax-advisor` | BMD-Workflow, österreichische Steuerrecherche, kontrolliertes Lernen und Vier-Augen-Review |

Die fertigen Pakete `x-growth-agent` und `bmd-tax-advisor` sind konkrete
Zusammenstellungen aus diesen Bausteinen. `x-growth-agent` hat zusaetzliche, speziell fuer den
Marketingbot entwickelte Rollen und Skills.

```powershell
.\.venv\Scripts\python.exe -m agentkit init generated\mein-cmo --profile marketing --name mein-cmo --company AI_Studioxyz
.\.venv\Scripts\python.exe -m agentkit init generated\company --profile company --name company
```

Passe `SOUL.md` für Produkt, Zielgruppe und Zuständigkeiten an. `agent.json` definiert Rollen,
zugeordnete Skills, Sandbox und Limits. Die konkrete Reihenfolge entscheidet der Koordinator.

Für einen eigenen Skill kopiere `agentkit/library/skill-template` in einen neuen Ordner,
z. B. `meine-skills/python-api`. Ändere `name` in `SKILL.md` ebenfalls zu `python-api`.
Beschreibe Einsatzfall, relevante Entscheidungen, erwartetes Ergebnis und dessen Prüfung.

```powershell
.\.venv\Scripts\python.exe -m agentkit add-skill --agent generated\mein-cto --source meine-skills\python-api --role developer
.\.venv\Scripts\python.exe -m agentkit validate --agent generated\mein-cto
.\.venv\Scripts\python.exe -m agentkit inspect --agent generated\mein-cto
```

`add-skill` kopiert ein lokal geprüftes Paket und registriert es. Es installiert keine
Abhängigkeiten und führt kein `skill.py` aus. Weitere Rollen lassen sich mit einer Markdown-Datei
unter `roles/` und einem Eintrag in `agent.json` ergänzen. Kein Fork des Runners erforderlich.

## Struktur eines erzeugten Agenten

```text
mein-cto/
├── agent.json           Rollen, Skill-Zuordnung und Limits
├── STATUS.md            Aktueller Stand und LLM-Handoff
├── AGENTS.md            Gemeinsamer Arbeitsvertrag
├── SOUL.md              Identität und Company-Kontext
├── WORKFLOW.md          Dynamische Entscheidungsregeln
├── roles/              Austauschbare Spezialisten
├── .agents/skills/      Portable SKILL.md-Pakete, inklusive Herkunft/Lizenz
├── workspace/          Arbeitsergebnisse
└── .runs/              Atomare Checkpoints und Entscheidungshistorie
```

Die geteilte Python-Laufzeit liegt in `agentkit/`; `agentkit/library/` enthält die Vorlagen.
Jedes erzeugte Paket besitzt eine eigene Kopie seiner Rollen/Skills. Updates werden bewusst
übernommen, nicht während eines laufenden Auftrags still eingespielt.

`STATUS.md` ist der kanonische Einstieg für eine neue LLM-Session. Sie enthält Status,
letzten Nachweis, nächste Aktion, Blocker und Grenzen. Nach jedem relevanten Lauf wird sie
aktualisiert; die Engine validiert, dass jeder Agenten-Pack diese Datei besitzt.

## Fortsetzen und skalieren

```powershell
.\.venv\Scripts\python.exe -m agentkit resume --agent generated\mein-cto --backend codex --run-dir generated\mein-cto\.runs\RUN_ID --feedback "Der fehlende Testdienst ist jetzt erreichbar."
```

Bei einer unterbrochenen Ausführung zuerst Dateien und mögliche Seiteneffekte prüfen;
danach zusätzlich `--acknowledge-interruption` verwenden. Ein abgeschlossener Lauf wird
nicht erneut ausgeführt. Verbrauchte Laufzeit, Schritte und Fehler bleiben beim Fortsetzen
erhalten. Limits werden bewusst in `agent.json` geändert, nicht durch einen Retry zurückgesetzt.

Innerhalb eines Workspace laufen Schritte nacheinander. Separate Instanzen in separaten
Workspaces können unabhängig laufen. Für Company-weite Warteschlangen, Budgets, Heartbeats
und Zuständigkeiten Paperclip nutzen: [Integration in AI-Company](docs/AI-COMPANY.md).
Für verteilte Worker/Container braucht es zusätzliche Isolation und einen zentralen Scheduler.

## Nachweise und Grenzen

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

- Die Offline-Demo und automatisierten Tests prüfen Routing, Review, Limits, Checkpoints,
  Sperren, Skill-Validierung und Adapterverträge.
- Aktueller Gesamtstand: 376 Tests in 209,230 Sekunden mit
  Branch-Coverage-Instrumentierung, `OK`, drei erwartete
  Windows-Symlink-Skips; sechs echte isolierte Chromium-Journeys, 80 % kombinierte
  Line-/Branch-Coverage, Ruff, Bandit ohne mittlere/hohe Befunde, zehn
  Workflow-Trace-Szenarien und 20/20
  Offline-Release-Checks mit echter lokaler Windows-OCR bestanden
  (`offline_only=true`, `model_tested=false`).
- Der Codex-Adapter ist gegen die installierte CLI-Hilfe und mit Prozess-/Vertragstests geprüft.
  Ein vollständiger gpt-5.6-luna/low-Live-Schreibablauf bestand am 30.09.2026 mit
  isolierter Konfiguration, elevated-Windows-Sandbox, Python-Byteprüfung,
  separatem read-only Review und sicherem Artefaktexport. Reale Repository-, Test-Recovery-
  und GitHub-Connector-Aufgaben bestanden ebenfalls. Der gehärtete Planner-Abbruch/
  Resume-Lauf terminierte den Kindprozess, verweigerte die unbestätigte Wiederaufnahme
  und schloss nach Bestätigung mit unverändertem Workspace ab.
  Aktuelle Nachweise und die verbleibenden Gates stehen in
  [docs/PRODUCT-READINESS.md](docs/PRODUCT-READINESS.md).
- DeepSeek-Startbefehle und Skill-Verzeichnisse sind aus dem Upstream-Quellcode abgeleitet;
  DSH wurde hier nicht installiert oder live ausgeführt. Developer-Preview-APIs können wechseln.
- Review-Evidenz ist ein strukturierter Agentenbericht, kein kryptografischer Erfolgsbeweis.
  Der Runner prüft Schema und Artefaktexistenz; fachliche Korrektheit muss geprüft werden.
- Rollen-/Skill-Auswahl ist keine Betriebssystem-Sicherheitsgrenze. Native Tools und
  Hostberechtigungen bleiben entscheidend. Zeit-/Schrittlimits sind kein Euro-Budget.
- Checkpoints enthalten Aufgaben und Ergebnisse lokal unverschlüsselt. Keine Credentials
  in Aufgaben oder Berichte schreiben. Sie werden durch `.gitignore` vom normalen Commit ausgeschlossen.

[Architektur](docs/ARCHITECTURE.md) · [GitHub-Auswahl und Quellen](docs/RESEARCH.md)

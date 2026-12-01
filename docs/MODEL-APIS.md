# Austauschbare Modell-APIs

Rollen, Skills, Workspace, Freigaben und Review bleiben gleich. Fuer die Ausfuehrung
stehen `codex`, `deepseek` und lokal `api` sowie `anthropic` zur Wahl. `api` nutzt eine frei konfigurierte
Chat-Completions-Schnittstelle; ein OpenAI-Konto ist dafuer nicht erforderlich.

## Konfiguration

Setze diese Variablen in der Umgebung des AgentKit-/AI-Studio-Prozesses:

- `AGENTKIT_API_BASE_URL`: HTTPS-Basisadresse inklusive API-Praefix, ohne
  `/chat/completions`, eingebettete Zugangsdaten, Query oder Fragment.
- `AGENTKIT_API_KEY`: Schluessel des gewaehlten Anbieters; nicht in Git speichern.
- `AGENTKIT_API_MODEL`: Modellkennung des Anbieters.
- Optional `AGENTKIT_API_JSON_MODE=off`: fuer Modelle ohne `json_object`-Unterstuetzung.
  Der Agent verlangt weiterhin strukturierte JSON-Antworten und validiert sie.

**OpenAI** (`AGENTKIT_API_BASE_URL=https://api.openai.com/v1`, zum Beispiel Modell `gpt-5.5`): Für genau
diesen Host passt das Backend die Anfrage an. Statt `max_tokens` wird `max_completion_tokens` gesendet,
`temperature` entfällt, und Tools mit optionalen Feldern laufen ohne `strict`, weil OpenAI im
Strict-Modus jedes Feld als Pflicht verlangt. Andere Anbieter erhalten die Anfrage unverändert.

Die Konfiguration muss vor dem Serverstart vorhanden sein. Ein schon laufender
Server uebernimmt keine spaeteren Variablen aus einer anderen PowerShell-Sitzung.
Schluessel werden weder ueber CLI-Argumente noch ueber die Browserkonfiguration ausgegeben.
Die bisherige DeepSeek-Schluesselverwaltung bleibt separat.

```powershell
# Basisadresse und Modell gemaess der Dokumentation deines Anbieters waehlen.
$env:AGENTKIT_API_BASE_URL = "https://openrouter.ai/api/v1"
$env:AGENTKIT_API_MODEL = "<Modellkennung>"
# AGENTKIT_API_KEY in der Prozessumgebung setzen, nicht als Programmargument.
agentkit code "C:\Pfad\zum\repository" --backend api `
  --auftrag "Behebe den beschriebenen Fehler und pruefe Code und Tests." --dateien "src\modul.py"
```

CLI:

```powershell
python -m agentkit run --backend api --agent generated\mein-coding-agent `
  --workspace "C:\Pfad\zum\projekt-worktree" --task "Dein konkreter Auftrag"
```

In AI Studio erscheint **Eigene Modell-API**. Sie wird erst bei vollstaendiger,
gueltiger Serverkonfiguration waehlbar. Das Modellfeld kann die konfigurierte
Modellkennung fuer einen neuen Auftrag ueberschreiben. Ein Endpointwechsel kann
keinen offenen Checkpoint oder eine ausstehende Aktion des bisherigen Providers uebernehmen.

## Anbieter und Protokolle

- [OpenRouter Chat Completions](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request?explorer=true)
  verwendet `https://openrouter.ai/api/v1` und die dort angebotenen Modellkennungen.
- [Google Gemini: kompatible Schnittstelle](https://ai.google.dev/gemini-api/docs/openai)
  verwendet `https://generativelanguage.googleapis.com/v1beta/openai` und Gemini-Zugangsdaten.
- DeepSeek und andere gehostete Chat-Completions-Anbieter koennen mit ihrer jeweiligen
  HTTPS-Basisadresse und Modellkennung verwendet werden.

Kompatibles Protokoll bedeutet kein Zugriff auf OpenAI: Schluessel und Modellanfragen
gehen ausschliesslich an die konfigurierte Adresse. Gemini-spezifische Zusatzfunktionen,
Azure-Sonderauthentifizierung und unverschluesselte
lokale HTTP-Endpunkte werden von diesem Adapter nicht angeboten.

## Privater Ollama-Server

`ollama` verbindet den Agenten mit einer expliziten privaten IP oder Loopback-IP.
`AGENTKIT_OLLAMA_BASE_URL` enthaelt URL, Port und `/v1`;
`AGENTKIT_OLLAMA_MODEL` ist optional und standardmaessig `qwen3-coder-next:latest`.
Ein echter API-Schluessel ist nicht erforderlich. Der Kompatibilitaetswert `ollama`
ist kein Zugangsschutz. HTTP ist nur fuer diesen privaten Adapter erlaubt und
uebertraegt Code/Modellnachrichten im LAN unverschluesselt. Kein Cloud-Fallback.
Ein schluesselloser Server sollte nur im vertrauenswuerdigen privaten Netz erreichbar sein.
Der oeffentliche Mehrnutzer-Modus bietet diesen Adapter nicht an.

Fuer groessere Quellprojekte liest Ollama Dateien in Zeilenbereichen: standardmaessig
100, maximal 200 Zeilen und 12.000 Zeichen pro Antwort. `next_line` und `truncated`
machen fehlenden Kontext sichtbar. `search_file` sucht literal und liefert maximal
20 kurze Treffer mit Zeilennummern. Dateien sind auf 2 MB begrenzt. Ungueltige
Bereichsargumente liefern eine korrigierbare Fehlerantwort ohne Dateizugriff;
Workspace-/Berechtigungsverletzungen bleiben harte Fehler.

```powershell
$env:AGENTKIT_OLLAMA_BASE_URL = "http://<private-IP>:11434/v1"
agentkit code "C:\Pfad\zum\repository" --backend ollama --auftrag "Dein Auftrag" --dateien "src\modul.py"
```

Fuer spaetere Launcher-Starts kann lokal `cockpit/.runs/ollama.json` mit
`base_url` und `model` hinterlegt werden. Die Datei bleibt ausserhalb von Git.
Explizite Prozessvariablen haben Vorrang. Workers muessen vor einem Bericht echte
Werkzeuge verwenden; eine fehlerhafte finale JSON-Ausgabe darf einmal innerhalb
des bestehenden Zeit-/Kontextlimits ohne weitere Werkzeuge korrigiert werden.

## Native Anthropic Messages

`anthropic` verwendet ausschliesslich `https://api.anthropic.com/v1/messages`.
Standardmodell ist `claude-haiku-5-5`; `ANTHROPIC_MODEL` oder das Modellfeld
koennen die Modellkennung ersetzen. Den Schluessel in den lokalen Provider-Einstellungen
unter Anthropic hinterlegen oder `ANTHROPIC_API_KEY` in der Prozessumgebung setzen.
Die lokale Schluesselablage ist unter Windows mit CurrentUser-DPAPI geschuetzt.
Transportfehler wechseln nicht still zu einem anderen Anbieter. Freigaben, Workspace-
Grenzen, Testnachweise und separates Review gelten weiterhin.

Die lokalen Adapter `api` und `anthropic` bieten `inspect_git` als read-only
Werkzeug fuer den echten Git-Status und `diff HEAD` des Workspace-Roots an.
Fehlende Git-Repositories, uebergeordnete Repository-Roots, Zeitlimits und gekuerzte
Ausgaben sind keine vollstaendigen Nachweise. Dateilisten allein belegen keinen Diff.

```powershell
agentkit code "C:\Pfad\zum\repository" --auftrag "Dein Auftrag" --dateien "src\modul.py"
```

## Gepruefte Grenzen

Transport-, Tool-, JSON-Modus-, Konfigurations- und Checkpoint-Vertraege werden mit
Fixtures geprueft. Der vorhandene reale Codex-Nachweis ist kein Live-Nachweis fuer
weitere Anbieter. Ein API-Modell muss strukturierte Antworten und Function Calling
fuer die angebotenen Werkzeuge unterstuetzen; konkreter Modellzugriff ist erst nach
einem erfolgreichen Auftrag bestaetigt. Kosten entstehen beim gewaehlten Anbieter.
Eigene API-Endpunkte sind nur im lokalen Modus freigeschaltet.

Am 12.10.2026 bestand ein echter nativer Anthropic-Lauf mit Haiku 4.5:
`dd23c252e06347fc9879c3fb34cd7aee`. In einem isolierten Git-Projekt wurde nur
`app.py` geaendert, ein unveraenderter Test bestand und eine separate read-only
Rolle bestaetigte Diff und Testnachweis. `STATUS.md` und Testdatei blieben
unveraendert. Lokaler Nachweis: `.runs/qualification/anthropic-native-final-proof.json`.
Dies belegt diesen begrenzten Auftrag, nicht die Zuverlaessigkeit beliebiger Aufgaben.

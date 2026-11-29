# Strategie: Ein Agent, viele Tätigkeiten (Plug-and-play)

Stand: 2026-11-29 · Gilt für `agenten-vorlage` (AgentKit)

## 1. Ziel in einem Satz

Ein Laufzeitkern, der für jede neue Tätigkeit (Controlling-Bericht, Recherche, Content, Coding …)
nur einen **Ordner mit Markdown und einer `plugin.yaml`** braucht, ohne eine Zeile Python, und mit
**einem Befehl** startet:

```powershell
agentkit use controlling-monatsbericht --job monatsbericht --param periode=2026-10 --workspace C:\Daten\Kunde
```

## 2. Was der Markt macht (Recherche 29.11.2026)

Die meistgesternten aktiven Projekte, Stand gh-API am 29.11.2026: obra/superpowers mit 329k Sternen, anthropics/skills mit 202k,
AutoGPT mit 188k, openai/codex mit 137k, paperclip mit 118k, deer-flow mit 86k, crewAI mit 61k und openai-agents-python mit 31k.
Sie definieren neue Aufgaben fast alle gleich:

| Muster | Wer | Übernehmen wir? |
|--------|-----|-----------------|
| Rolle/Skill als Markdown mit YAML-Frontmatter (`SKILL.md`, offener Standard seit 12/2025, >70 Plattformen) | anthropics/skills, superpowers, codex, crewAI | **Ja**, das Format haben wir schon, also keine Eigenerfindung |
| Kurzer, immer geladener Kontext (`AGENTS.md`), Details erst bei Bedarf | codex, agents.md | Ja, das ist bereits so in `library/base` |
| Bündel als installierbares Paket (Team-Katalog, Plugin-Marktplatz) | paperclip, ruflo | **Ja**, das ist neu: `plugin.yaml` |
| Freigabe pro Aktion als Konfiguration (allow/ask/off, Standard „read + ask") | paperclip, ruflo | Ja: `permissions` im Plugin, Standard `ask` |
| Evals am Skill/Pack selbst | paperclip Skill Studio, superpowers | Ja: `evals:` im Plugin |
| Provider-Abstraktion über Modellklassen statt Modellnamen | openai-agents, nanobot | Ja: `model_class: fast|strong` |

Auf X und in den Fachblogs dominieren diese Positionen:
1. **Skills statt neuer Server.** Prozesswissen in natürlicher Sprache ist leichter zu schreiben und zu teilen (Simon Willison).
2. **Skills und MCP sind zwei Schichten**, kein Entweder-oder: MCP verbindet Systeme, Skills tragen das Vorgehen.
3. **Harness schlägt Modell.** Wie zuverlässig ein Agent ist, hängt an Kontext, Prüfschritten und Grenzen, weniger am Modell.
4. **Ein Agent plus Prüfer statt Schwarm.** Fehler multiplizieren sich über Übergaben (0,99¹⁰ ≈ 90 %), und Multi-Agent kostet 1,6- bis 6-mal so viele Tokens.
5. **Fremde Skills sind ein Lieferketten-Risiko.** Versteckte Anweisungen, auch über unsichtbare Unicode-Zeichen, sind schon aufgetaucht.

## 3. Unsere Entscheidungen

1. **Plugin = Ordner, kein Code.** `plugin.yaml`, `roles/*.md`, `skills/<name>/SKILL.md`. Erlaubt sind nur
   Text-Dateitypen (`.md .yaml .yml .json .txt .csv`). Python, Skripte, Binärdateien und Symlinks werden abgelehnt.
   Das ist die Konsequenz aus Punkt 5: Ein Plugin kann Anweisungen geben, aber nie selbst Code einschleusen.
2. **Wiederverwenden vor Neuschreiben.** Ein Plugin darf eingebaute Rollen (`builtin: reviewer`) und
   eingebaute Skills referenzieren. Eine neue Tätigkeit ist oft nur eine neue Rolle plus ein Skill.
3. **Immer ein Arbeiter und ein unabhängiger Prüfer.** Eine schreibende Rolle braucht eine read-only Prüfrolle.
   Das bestehende Prüfgate von AgentKit gilt unverändert auch für Plugins, es gibt keinen Plugin-Sonderweg.
4. **Ein Befehl, Aufträge als Vorlage.** `jobs:` im Plugin sind benannte Auftragsvorlagen mit Parametern.
   `agentkit use` baut das Agent-Pack beim ersten Mal selbst und baut es neu, sobald sich das Plugin ändert.
   Der Verlauf (`.runs`) und der Workspace bleiben dabei erhalten.
5. **Freigaben deklarativ.** `permissions.writes: ask` ist Standard. `allow` gilt nur zusammen mit einer festen
   Dateiliste. Senden, Publizieren und Zahlen bleiben außerhalb des Agenten. Das ist dieselbe Autonomie-Decke wie in der AI-Company.
6. **Kein Plugin ohne Eval.** Jedes Plugin liefert mindestens einen Eval-Fall (Auftrag plus Text, der im Ergebnis
   stehen muss). `agentkit plugin eval` führt die Fälle mit einem echten Modell aus. Der Demo-Lauf prüft offline die Verdrahtung.
7. **Modellklasse statt Modellname.** `model_class: fast|strong` wird über `AGENTKIT_MODEL_FAST` und
   `AGENTKIT_MODEL_STRONG` aufgelöst. Ein Modellwechsel ändert so kein einziges Plugin.

Bewusst **nicht** jetzt: ein Online-Marktplatz und Installation direkt aus Git-URLs (die Herkunftsprüfung muss
zuerst stehen), MCP-Server-Deklaration im Plugin (kommt, sobald ein Backend MCP durchreicht) und Multi-Agent-Schwärme.

## 4. Konkretes Ziel (Definition of Done)

| # | Kriterium | Nachweis |
|---|-----------|----------|
| Z1 | Neue Tätigkeit ohne Python: `agentkit plugin new <name>` erzeugt ein Gerüst, das sofort `plugin validate` besteht | Test `test_new_skeleton_validates_and_runs` |
| Z2 | Ein Befehl startet: `agentkit use <plugin> --job <job> --param k=v` | CLI-Test mit Demo-Backend |
| Z3 | 3 mitgelieferte Plugins (Controlling-Monatsbericht, Recherche-Brief, LinkedIn-Post) laufen offline durch und haben je ≥ 1 Eval-Fall | Test über alle eingebauten Plugins |
| Z4 | Abgelehnt werden: Code-Dateien, Symlinks, unsichtbare Unicode-Steuerzeichen, Pfad-Ausbruch, Arbeiter ohne Prüfer | Negativtests |
| Z5 | Gesamte Testsuite und CI auf `main` grün | GitHub Actions |

## 5. Arbeitsweise

Ein Loop aus Bauen, Testen und Fixen, immer auf `main`. Jede Runde endet mit grüner Suite und Push.
Rot wird nie gepusht. Die Fortschritte stehen in `STATUS.md`.

## Quellen

GitHub-API vom 29.11.2026 (Repos siehe Tabelle) · simonwillison.net/2025/Oct/16/claude-skills ·
anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation · arize.com/blog/mcp-vs-cli-skills ·
addyosmani.com/blog/agent-harness-engineering · towardsdatascience.com/the-multi-agent-trap ·
oreilly.com/radar/the-hidden-cost-of-agentic-failure

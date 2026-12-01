# Plugins: eine neue Tätigkeit ohne Code

Ein Plugin ist **ein Ordner**. Er enthält eine `plugin.yaml`, Markdown-Rollen und Skills im offenen
`SKILL.md`-Format. Python, Skripte und Binärdateien sind darin nicht erlaubt. Die Strategie dahinter
steht in [STRATEGIE-PLUG-AND-PLAY.md](STRATEGIE-PLUG-AND-PLAY.md).

## In drei Befehlen zur neuen Tätigkeit

```powershell
agentkit plugin new angebot-schreiben --dir C:\Users\botrunner\agentkit-plugins
agentkit plugin validate C:\Users\botrunner\agentkit-plugins\angebot-schreiben
agentkit use C:\Users\botrunner\agentkit-plugins\angebot-schreiben --job standard --param auftrag="Angebot fuer Website-Relaunch" --backend anthropic --workspace C:\Daten\Kunde
```

`plugin new` erzeugt ein Gerüst, das sofort gültig ist. Danach passt du nur noch die Markdown-Texte an.

## Mitgelieferte Plugins

```powershell
agentkit plugins
```

| Plugin | Job | Beispiel |
|--------|-----|----------|
| `controlling-monatsbericht` | `monatsbericht`, `abweichung`, `abschlussfrage` (UGB) | `agentkit use controlling-monatsbericht --job monatsbericht --param periode=2026-10 --workspace C:\Daten\Kunde` |
| `recherche-brief` | `brief` | `agentkit use recherche-brief --job brief --param frage="..." --param zielgruppe=Geschaeftsfuehrung` |
| `linkedin-post` | `post` | `agentkit use linkedin-post --job post --param thema="..." --param zielgruppe="KMU"` |
| `bmd-buchungsvorschlag` | `belege` | `agentkit use bmd-buchungsvorschlag --job belege --param mandant="..." --param periode=2026-10 --workspace C:\Daten\Mandant` |
| `code-aenderung` | `auftrag` | `agentkit code C:\Projekte\shop --auftrag "Rabatt ab genau 100 EUR" --dateien "shop.py, tests/test_shop.py"` |
| `code-review` | `pruefen` | `agentkit review C:\Projekte\shop --ziel "Rabatt ab 100 EUR"` |
| `finanzanalyse` | `memo` | `agentkit finanzanalyse "C:\Mandanten\Musterbau GmbH" --jahr 2026` |

Eine BMD-Importdatei prueft `agentkit bmd check buchungen.csv` ohne Modell: Pflichtspalten,
Datum, Dezimalkomma, Buchcode, Steuersatz, Steuer passend zum Bruttobetrag und Doppelbuchungen.
Erlaubte Steuersaetze aendert `--rates 0,10,13,20`. Steuercodes und Buchungssymbole haengen von
der BMD-Installation ab und werden nur auf Vorhandensein geprueft. Im Lauf ruft der Agent
dieselbe Pruefung als Werkzeug `check_bmd_import` auf; angeboten wird es nur Schritten mit dem
Skill `bmd-import` (API-, Ollama-, Anthropic- und DeepSeek-Backend).

## Aufbau von `plugin.yaml`

```yaml
name: angebot-schreiben          # = Ordnername
version: "0.1.0"
description: Ein Satz, was die Taetigkeit liefert.
model_class: strong              # fast | strong -> AGENTKIT_MODEL_FAST / AGENTKIT_MODEL_STRONG
permissions:
  writes: ask                    # ask (Standard) | allow: nur mit allow_write UND --trust-plugin-writes
  # allow_write: [angebot.md]
roles:
  bearbeiter:                    # eigene Rolle: Markdown im Plugin
    description: Schreibt das Angebot
    instructions: roles/bearbeiter.md
    skills: [angebot-schreiben, verification-before-completion]   # eigene oder eingebaute Skills
    sandbox: workspace-write
  pruefer:
    builtin: reviewer            # eingebaute Rolle wiederverwenden
jobs:
  standard:
    description: Standardauftrag
    task: "Erstelle ein Angebot fuer {auftrag}. Schreibe es nach angebot.md."
    params: [auftrag]
evals:
  - name: grundfall
    job: standard
    params: {auftrag: Website-Relaunch}
    fixtures: evals/grundfall      # optional: Eingabedateien fuer diesen Fall
    expect_file: angebot.md
    must_contain: ["Preis"]
    must_not_contain: ["Rabatt"]   # optional: darf nicht vorkommen
    max_words: 800                 # optional: Laengengrenze fuer expect_file
    checks: [bmd-import]           # optional: deterministische Pruefung von expect_file
    also_writes: [pruefliste.md]   # optional: weitere Dateien, die der Lauf schreiben darf
```

Ein Skill wird zuerst unter `skills/<name>/SKILL.md` im Plugin gesucht, danach unter den eingebauten Skills.
Eingebaute Rollen sind developer, reviewer, researcher, product, marketing, sales, support, tax-advisor,
bmd-operator und tax-reviewer.

## Was abgelehnt wird

- Andere Dateitypen als `.md .yaml .yml .json .txt .csv`, Symlinks, Junctions, Dateien über 256 KB und Dateien, die kein UTF-8 sind.
- Unsichtbare oder irreführende Zeichen, mit denen sich Anweisungen verstecken lassen. Abgelehnt werden die Unicode-Kategorien
  Cf, Co, Cn, Cs, Zl und Zp, Steuerzeichen außer Tab und Zeilenumbruch, Variation Selectors und Hangul-Füllzeichen.
- YAML-Anker/-Aliase und doppelte Schlüssel. Ein doppelter `permissions`-Block würde sonst still den ersten überschreiben.
- Pfade, die aus dem Plugin herausführen (`../`), auch in `allow_write` und `expect_file`.
- Auftragsvorlagen mit anderem als `{param}` für deklarierte Parameter, also kein `{0}`, `{x.attr}`, `{x!r}` und kein Format-Spec.
- Eigene Skills mit dem Namen eines eingebauten Skills. Sonst ließe sich der Skill des Prüfers aushebeln.
- Eine schreibende Rolle ohne read-only Prüfrolle.
- `writes: allow` ohne feste `allow_write`-Liste.
- Plugins ohne Eval-Fall oder mit Eval-Parametern, die nicht zum Job passen.

Jede Datei wird genau einmal gelesen. Geprüft, gehasht und geschrieben werden dieselben Bytes. Eine Änderung
nach der Prüfung landet deshalb nie ungeprüft im Agent-Pack. Ein kaputtes Plugin im Suchpfad blendet die
anderen nicht aus: `agentkit plugins` listet es unter `_invalid`.

## Schreibrechte

`writes: allow` im Plugin ist nur ein Antrag. Wirksam wird er erst mit `agentkit use ... --trust-plugin-writes`.
Ohne dieses Flag braucht jeder Schreibschritt eine Freigabe. Ein Plugin kann sich also nie selbst Autonomie geben.

## Wo Plugins gesucht werden

Es gewinnt der erste Treffer:
1. `AGENTKIT_PLUGIN_PATH`: Ordner, getrennt durch `;` unter Windows bzw. `:`.
2. `%USERPROFILE%\.agentkit\plugins`. Dorthin kopiert `agentkit plugin install <ordner>` geprüfte Plugins.
3. Die eingebauten Plugins in `agentkit/library/plugins`.

`agentkit use` baut das Agent-Pack unter `%USERPROFILE%\.agentkit\agents\<plugin>`. Ändert sich das Plugin
oder ein verwendeter eingebauter Skill, wird das Pack neu gebaut. `.runs` und `workspace` bleiben dabei erhalten.
`AGENTKIT_HOME` verlegt den Ordner.

## Evals

```powershell
agentkit plugin eval controlling-monatsbericht --backend anthropic
```

Jeder Fall läuft in einem frischen Workspace unter `.agentkit\evals\<plugin>\<zeitstempel>\<fall>`. Dort darf
ohne Einzelfreigabe genau eine Datei geschrieben werden, nämlich `expect_file` (Pflichtfeld). Bestanden ist ein Fall, wenn der
Lauf `completed` ist, alle `must_contain`-Texte in `expect_file` stehen, kein `must_not_contain`-Text
vorkommt und die Datei nicht mehr als `max_words` Woerter hat. Steht `checks` im Fall, muss die Datei
zusaetzlich die genannte Pruefung bestehen (Bericht: `check_problems`). Der Bericht nennt je Fall `missing`,
`forbidden` und `words`, damit ein Fehlschlag ohne Nachlesen erklaerbar ist.

Eingabedaten für einen Fall gehören in einen Ordner im Plugin, zum Beispiel `evals/oktober/soll.csv`,
der in `fixtures: evals/oktober` angegeben wird. Sein Inhalt wird vor dem Lauf in den Workspace
kopiert. Ein Agent, der korrekt arbeitet, erfindet ohne Daten nichts, sondern meldet einen Blocker.
Ein Eval ohne Eingabedaten prüft deshalb nur, ob der Agent ablehnt. Die Fixtures dürfen die
Ergebnisdatei nicht schon enthalten. Das
Demo-Backend prüft nur die Verdrahtung und keine Inhalte. Evals brauchen deshalb ein echtes Modell.

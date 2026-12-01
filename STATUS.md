---
schema: agent-status/v1
project: agenten-vorlage
status: active
last_updated: "2026-12-01"
---

# Agentenvorlagen: aktueller Stand

## Coding-Agent `agentkit code` (2026-12-01)

Schlanker Coding-Agent als Plugin `code-aenderung` ([Anleitung](docs/CODING-AGENT.md)): ein
Auftrag in einem sauberen Git-Repository, Schreibrechte nur für die genannten Dateien, pytest
erlaubt, danach prüft der Host ohne Modell `git status` gegen die Liste und wiederholt die Tests.
Nichts wird committet. Mit Sonnet 5.5 bestanden: Fehlerbehebung mit RED vor dem Fix (75 s) und
ein Gegentest, bei dem eine nicht freigegebene README unberührt blieb (115 s). Neu dafür:
`WritePolicy(..., allow_tests=True)` und abgelehnte Lesepfade als Meldung statt Laufabbruch.
Nicht geprüft: große Codebasen, andere Sprachen als Python, Projekte mit eigener `.venv`.

## Kanzlei-Edition BMD-Buchungsvorschlag (2026-11-29)

Verkaufbares Paket nur mit dem BMD-Plugin, gebaut mit `python scripts/build_kanzlei_edition.py`
(ergibt `dist/BMD-Buchungsvorschlag-1.0.0.zip`, rund 190 KB). Enthalten: `Installieren.cmd`,
Startskript für die Desktop-Verknüpfung, [Kurzanleitung](kanzlei/ANLEITUNG.md) und
`agentkit kanzlei <Mandantenordner>`. Nicht enthalten: andere Plugins, Agenten, Cockpit,
Deploy, Doku und Belege der Entwicklung.

- **Ablauf:** Belege (PDF mit Text, JPG/PNG über Windows-Texterkennung, TXT/MD) liegen in
  `<Mandant>\Belege`. Jeder Lauf schreibt in einen neuen Ordner `Ergebnis\<Periode>_<Zeit>`;
  der Agent darf dort nur `buchungen.csv` und `pruefliste.md` schreiben. Unlesbare Dateien
  stehen in `nicht-lesbar.md`. Danach prüft `bmd.check_import` die Datei noch einmal ohne Modell.
- **Schlüssel:** Der Installer speichert den Claude-Schlüssel mit Windows-DPAPI unter
  `%APPDATA%\BMD-Buchungsvorschlag`; lesbar nur für diesen Windows-Benutzer. Standardmodell
  ist `claude-sonnet-5-5`, weil Haiku 5.5 für das Buchen nicht geprüft ist.
- **Geprüft am 2026-11-29:** ZIP gebaut, entpackt, `Installieren.ps1` (ohne Schlüsselabfrage
  und ohne Verknüpfung) in 35 Sekunden durchgelaufen, danach das Startskript im Modus `-Still`
  mit Sonnet 5.5 am Beispielmandanten: 4 Belege gelesen, 3 gebucht, die unklare Quittung auf der
  Prüfliste, Prüfung bestanden. Ein zweiter Lauf mit einem Beleg als PDF lieferte dasselbe.
- **Nicht geprüft:** Schlüsselabfrage, Desktop-Verknüpfung und die Dialoge (brauchen einen
  Menschen am Bildschirm), die Python-Installation über winget, gescannte Belege, echte Belege.
- **Offen für den Verkauf:** Lizenz- und Nutzungsbedingungen, Auftragsverarbeitung mit
  Anthropic, Trefferquote mit einer Pilotkanzlei.

## Plug-and-play-Plugins (2026-11-29)

Eine Tätigkeit ist ein Ordner mit `plugin.yaml` und Markdown, ohne Code
([Anleitung](docs/PLUGINS.md), [Strategie](docs/STRATEGIE-PLUG-AND-PLAY.md)).
Stand der Ziele aus dem Strategiepapier:

- **Z1 erfüllt:** `agentkit plugin new` erzeugt ein Gerüst, das `plugin validate` sofort besteht.
- **Z2 erfüllt:** `agentkit use <plugin> --job ... --param ...` baut das Pack und läuft in einem Schritt.
- **Z3 erfüllt:** `controlling-monatsbericht`, `recherche-brief` und `linkedin-post` laufen offline
  mit dem Demo-Backend bis `completed`. Mit echtem Modell (OpenAI `gpt-5.5`, 2026-11-29) bestehen
  alle sechs Eval-Fälle, zwei je Plugin. Händisch nachgeprüft:
  - Monatsbericht: Summen, Abweichungen und Ergebnis (-13.000 EUR, -55,3 %) stimmen; die
    Werbe-Abweichung wird nur mit dem Beleg (Messe) erklärt.
  - Abweichung 6200 ohne Beleg: korrekt +3.900 EUR / +10,3 % und "Ursache offen", nichts erfunden.
  - Recherche-Brief AI Act: KMU richtig als Betreiber, Art. 4 und 50 zitiert, 750 statt 2.200 Wörter.
    Schwäche: nennt zusätzlich Art. 5, 26 und 53 aus dem Modellwissen, die nicht in den Quellen stehen.
  - Tool-Auswahl: wählt Rechnio, weil nur dort das Muss-Kriterium ZUGFeRD belegt ist.
  - LinkedIn-Post Pilotkunde: nutzt nur die vier Fakten, keine erfundenen Prozente oder Zitate.
  Zwei Fälle je Plugin belegen die Machbarkeit, nicht die Zuverlässigkeit.
- **Z4 erfüllt:** 38 Plugin-Tests, davon Ablehnungstests für versteckte Zeichen, YAML-Aliase,
  unsichere Vorlagen, Pfadausbruch, Skill-Überschattung und Schreibrechte ohne Operator-Flag.
- **Z5 erfüllt:** volle Suite lokal 731 bestanden und 10 übersprungen. Alle 7 Jobs der
  [CI 46265942887](https://github.com/svensteiner/agenten-vorlage/actions/runs/46265942887) sind am Commit `775abe6` grün.

Für die Evals waren vier Fixes nötig: Eval-Fixtures für Eingabedaten, OpenAI-taugliche Anfragen
im `api`-Backend, ein Pack-Neubau bei geänderten Code-Defaults und Werkzeug-Ergebnisse mit `/`
statt `\` unter Windows (sonst lehnte `read_file` den Pfad ab, den `list_files` gerade genannt hatte).
Evals prüfen jetzt auch `max_words` und `must_not_contain`. Mit Anthropic konnte nicht
geprüft werden, weil der vorhandene Key mit HTTP 401 abgelehnt wird.

## Skills aus GitHub und eigene UGB-Skills (2026-11-29)

- Übernommen und gekürzt, mit `LICENSE.txt` und `UPSTREAM.json` (Commit und SHA-256):
  `abweichungsanalyse` (Anthropic variance-analysis, Apache-2.0) im Controlling-Plugin,
  `vergleichsmatrix` (Anthropic competitive-brief, Apache-2.0) im Recherche-Brief,
  `ki-floskeln` (coreyhaines31/marketingskills, MIT) im LinkedIn-Post. Kein Skript übernommen.
- Selbst geschrieben, weil es für Österreich nichts gab: `ugb-abschluss` (Bilanz § 224,
  GuV § 231, Rückstellungen § 198 Abs. 8 / § 211) und `ekr-kontenrahmen` mit Klassen-Zuordnung
  zu den UGB-Posten. Aufbau nach den HGB-Skills aus kjgarza/finanz-pilot.
- Neuer Job `abschlussfrage` im Controlling-Plugin. Eval `rueckstellung-ugb` besteht mit gpt-5.5:
  Rückstellungspflicht richtig, 12.500 EUR (Vergleich + Prozesskosten) statt des Klagsbetrags,
  Buchungsvorschlag gegen 3000.

## BMD-Buchungsvorschlag (2026-11-29, erstes verkaufbares Produkt)

Belege rein, geprüfte BMD-Importdatei raus ([Produktblatt](docs/BMD-BUCHUNGSVORSCHLAG.md)).
- `agentkit bmd check` prüft die Importdatei ohne Modell; Evals können das mit `checks: [bmd-import]`
  verlangen. Eval-Fälle dürfen mit `also_writes` weitere Dateien schreiben.
- Beide Eval-Fälle bestehen mit gpt-5.5. Händisch geprüft: drei richtige Buchungen
  (Summe 2.532,50 EUR, Steuer stimmt), die unklare Quittung Q-4 steht nur auf der Prüfliste.
- Der Agent prüft seine Datei im Lauf selbst mit dem Werkzeug `check_bmd_import` (dieselbe
  Prüfung wie `agentkit bmd check`) und behebt gemeldete Probleme. Das Werkzeug bekommt nur ein
  Schritt mit dem Skill `bmd-import`; andere Agenten sehen es nicht. In beiden Evals mit gpt-5.5
  aufgerufen und in der Prüfliste belegt. Codex-Backend: nicht angebunden.
- Auch mit `claude-sonnet-5-5` (Anthropic-Backend) bestehen beide BMD-Evals. Dafür nimmt das
  Backend jetzt `thinking`-Blöcke an und schickt sie im Werkzeug-Loop unverändert zurück; vorher
  brach jeder Lauf mit „Anthropic returned an invalid message“ ab.
- `pypdf` im öffentlichen Image auf 6.21.4 (Hash selbst nachgerechnet), Mindestversion ebenso.
  Die Dependabot-Warnungen zum eingefrorenen Beleg `docs/evidence/trusted-test-image-20261017`
  betreffen keinen installierten Stand; der Beleg bleibt unverändert.
- Noch nicht geprüft: echte Belege, PDF/Scans, die Importdefinition einer echten Kanzlei.

Alle 11 Eval-Fälle der vier Plugins bestehen mit gpt-5.5 (zuletzt 2026-11-29). Der AI-Act-Brief
trennt jetzt, welche Artikel die Workspace-Quellen belegen, nennt aber weiter Art. 5, 6, 53 und
113 mit Verweis auf EUR-Lex, ohne dass diese im Workspace stehen - Schwäche kleiner, nicht weg.

Zwei Befunde aus diesen Evals behoben: Ein Eval mit zwei Ergebnisdateien blockierte, weil nur
`expect_file` beschreibbar war (jetzt `also_writes`). Und ein Planer-Schritt mit einem Skill, den
die Rolle nicht hat, brach den ganzen Lauf ab; jetzt wird nur der Schritt abgelehnt und neu geplant.

Keine Produktionsfreigabe.

## Vorheriger Stand (2026-10-17)

**Gesamtziel nicht abgenommen; keine Produktionsfreigabe.** Coding- und
Marketingagent sollen Ziele mit austauschbaren Skills planen, ausfuehren,
pruefen und nacharbeiten. Die Mietplattform ist zurueckgestellt.
Der laufende Original-Marketingbot bleibt unveraendert; Versuche verwenden
isolierte Kopien. Technische Tests ersetzen keine Inhaltsqualifikation.

## Technisch gepruefter Runtime-Stand

Die [hostseitige Ausgangskopie](docs/evidence/execution-profiles-20261017/retained-baseline-recovery.json)
und private pfadgebundene Ruecksetzung bestehen 702 Gesamttests mit neun Skips
und ohne Fehler; alle erfassten Quell-/Schemaeingaben blieben unveraendert.
38 Offline-Releasepruefungen, separates Review und Windows-Cache-/Legacy-
Resume-Gegenproben bestehen. Alle sieben Jobs der CI 39047216916 sind am
Runtime-Commit 902b809 gruen. Der [frische Coding-Auftrag V8](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v8-started.json)
ist beendet und nicht abgenommen: vier Schritte, zwei Fehler. RED bestand;
ein gezielter Testlauf hatte 242 bestandene und einen fehlgeschlagenen Test.
Nach Testnacharbeit war RED ungueltig. Der Planner stoppte, statt den
vorhandenen Ruecksetzungsweg und einen frischen RED-Lauf zu nutzen.
Volltest und separates Review fehlen. [Terminalnachweis](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v8-terminal.json).
Keine Produktionsfreigabe.

## Vorheriger gepruefter Runtime-Stand

Commit `f46a97b`: [private Reviewer-Schnittstelle](docs/evidence/execution-profiles-20261017/private-review-observations.json).

- 672 Gesamttests, sieben Skips, keine Fehler; erfasste Quell- und Schemaeingaben unveraendert.
- 80,45 % kombinierte Coverage: 83,21 % Statements, 73,55 % Branches.
- 37 Offline-Releasepruefungen bestanden; separates Code- und Vorbereitungsreview.
- Alle sieben Jobs der [CI 39043783201](https://github.com/svensteiner/agenten-vorlage/actions/runs/39043783201) erfolgreich.
- Vier neue Reviewer-Regressionen in allen vier Windows-/Linux-/Python-Kombinationen ausgefuehrt und bestanden.
- Echter Sol-Lesetest: zwei Modellaufrufe, eine Host-Dateibeobachtung, korrekter Bericht, keine Effektanfrage, Workspace unveraendert.

Die private Reviewer-Rolle kann nur Dateien/Git beobachten und berichten;
native Shell, Schreibaktionen und Testphasen bleiben gesperrt. Dieser
Lesetest belegt weder eine vollstaendige Coding-Aufgabe noch allgemeine
Review-Zuverlaessigkeit. [Privates Testprofil](docs/LOCAL-PHASE-TESTS.md).
Die anschliessende Recovery-Korrektur ist noch nicht abgenommen.

## Letzter echter Coding-Auftrag: V7 gescheitert

[V7](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v7-terminal.json)
endete nach fuenf Schritten und drei Fehlern ohne Abnahme. Der Agent schrieb
vier Regressionen; RED bestaetigte die vorgesehenen Assertion-Fehler.
Anschliessend aenderte er die Produktionsdatei. Die gezielten Tests scheiterten;
nach Testnacharbeit war RED veraltet und der Host lehnte auch die
Wiederherstellung des Produktions-Ausgangsstands ab. Volltest und finales
Review fehlen. Drei erlaubte Dateien geaendert, keine fremde Codehilfe,
keine Aenderung ausserhalb der erlaubten Pfade, keine Uebernahme.

Die aktuelle Arbeit behebt zwei konkrete Recovery-Luecken: eine eng
gebundene Wiederherstellung des exakten Produktions-Ausgangsinhalts und
begrenzte, unvertrauenswuerdige Testfehlerdiagnostik fuer das Modell.
V7 bleibt unveraendert; kein Replay oder nachtraegliches Erfolgslabel.
Der [erste Recovery-Kandidat](docs/evidence/execution-profiles-20261017/exact-baseline-recovery-v1-failed.json)
ist ebenfalls nicht abgenommen: 677 Tests, sieben Skips und zwei Fehler in
bestehenden Prompt-Wortlautpruefungen. Zudem fehlten exakte Ausgangsbytes in
spaeteren Worker-Aufrufen. Eine hostseitige, hashgepruefte Ausgangskopie und
eine private Ruecksetzungsaktion sind deshalb implementiert und lokal geprueft;
der frische Modellnachweis steht noch aus.

## Offene Abnahme des Gesamtziels

1. Vollstaendige Coding-Aufgabe ohne Operator-Codehilfe: eigene Aenderungen,
   gueltiges RED, frische gezielte und volle Tests sowie separates Review.
   Die Testkollektion muss die 4.729 urspruenglichen IDs und vier neue
   Regressionen erhalten; die Zahl allein reicht nicht.
2. Nutzbare, interessante und quellentreue Marketingtexte im echten
   Generierungsablauf nachweisen. Die bisherigen Qualitaetsversuche sind
   nicht freigegeben; Fehler und ungepruefte Faelle bleiben im Nenner.
3. Eine neue Qualitaetsmessung an den fertig geprueften Kandidaten binden.
   Die vorbereitete V16-Messung ist noch auf einen aelteren Kandidaten
   gebunden. Vier Faelle, maximal 64 physische Anfragen, lokale
   3-Dollar-Reservierung; kein Anbieter-Billinglimit und kein Best-of.
4. Vollstaendige isolierte Marketingbot-Integration und direkte Nutzung
   ueber den Coding-/Marketing-Einstieg pruefen, erst danach begrenzt uebernehmen.
   API-Auswahl und Skill-Komposition muessen dabei erhalten bleiben.

Kleine erfolgreich abgeschlossene Coding-Aufgaben und synthetische Tests
belegen keine unbeaufsichtigte Gesamtzuverlaessigkeit. Die
[Agentic-Abnahme](docs/AGENTIC-ACCEPTANCE.md) und
[Coding-Abnahme](docs/CODING-AGENT-ACCEPTANCE.md) halten Umfang und Grenzen fest.

## Verwendung

`Start-Coding-Agent.ps1 -Workspace <isolierter Checkout>` startet den
Coding-Einstieg. Optional bindet `-ExecutionProfiles <Hostregistry>` genaue
Schreibdateien und eine gepinnte Testsuite. Ohne Profil bleiben Einzelfreigaben
aktiv; Registry und Testimage werden nicht automatisch eingerichtet.
`Start-Marketing-Agent.ps1` oeffnet den Marketing-Einstieg, keine zweite
Bot-Instanz und keine Live-X-Aktion. [Start und Betriebsarten](README.md),
[hostgebundene Ausfuehrung](docs/ISOLATED-TEST-EXECUTION.md).

## Historische Nachweise

Der [vollstaendige fruehere Status](https://github.com/svensteiner/agenten-vorlage/blob/e554863/STATUS.md)
bleibt mit allen Zwischenstaenden erhalten. Einzelne fehlgeschlagene Laeufe:
[V4](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v4-terminal.json),
[V5](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v5-terminal.json),
[V6](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v6-terminal.json),
[V7](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v7-terminal.json).
Alle Rohbelege bleiben erhalten; fruehere Gruenstaende sind keine aktuelle
Produktionsfreigabe.

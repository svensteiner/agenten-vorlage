---
schema: agent-status/v1
project: agenten-vorlage
status: active
last_updated: "2026-12-03"
---

# Agentenvorlagen: aktueller Stand

## Gmail und Google Kalender (2026-12-03)

- [Google-Workspace-Anbindung](docs/GOOGLE-WORKSPACE.md) verwendet Googles
  offizielle MCP-Server. Der lokale Pilot liest ausgewaehlte Inbox-Ausschnitte
  und Termine im Hauptkalender. Kein REST-Fallback.
- Google-Daten werden nicht in dauerhafte AgentKit-Laeufe uebernommen. Archivieren,
  Terminbuchungen und Hintergrundlaeufe sind in diesem Pilot nicht freigeschaltet.
- Desktop-Agent-OAuth auf Windows live freigegeben; Kalender-Lesetest erfolgreich.
  Gmail antwortete autorisiert, lieferte im Posteingangstest aber keine Threads und
  meldete DATA_PROTECTION_POLICY. Keine Umgehung, keine Rechteerweiterung.
  Es wurden keine Mail- oder Termininhalte protokolliert.

## BMD-Desktop-Pilot (2026-12-03)

- Der mitgelieferte BMD-Agent kann eine vom Menschen geoeffnete Sitzung als
  lesenden Pilotauftrag behandeln. Dazu ist der Skill
  [bmd-desktop-handoff](docs/BMD-DESKTOP-PILOT.md) gesteckt.
- Paket- und Prompt-Vertrag geprueft. Kein Live-BMD-Test; kein Import und keine
  Buchung. Das Desktop-Werkzeug muss der ausfuehrende Host bereitstellen.

## Steckbare Skills (2026-12-03)

- `agentkit skills` zeigt den Katalog; `add-skill --skill NAME` und `remove-skill`
  aendern bestehende Packs ohne Neubau. Lokale Pakete lassen sich weiterhin per
  `--source` einstecken; ausgehaengte Kopien bleiben fuer Reaktivierung erhalten.
- Drei neue optionale Bausteine: Inbox-Triage, Terminbriefing, Interim-CFO-Screening.
  Skills liefern Vorgehen, keine neuen Berechtigungen oder Live-Anbindungen.

## Gemeinsame Assistenz-Arbeitsweise (2026-12-03)

- Neue Fachagenten erhalten über die Basisregeln denselben Ablauf: Auftrag übernehmen,
  Primärquellen und Zielzustand prüfen, innerhalb erteilter Freigaben handeln, Ergebnis
  knapp melden und offene Zusagen übergeben. Alte unternehmensspezifische Vorgaben
  wurden aus der gemeinsamen Vorlage entfernt.
- Profil `assistant`: Assistenzrolle plus Recherche und unabhängiges Read-only-Review.
  Nachverfolgung beschreibt, wann geprüft, gemeldet oder beendet wird.
- `agentkit init`, `validate` und der Offline-Demolauf wurden mit dem neuen Profil
  geprüft. Kein Live-LLM-Test. Keine neuen Mail-, Kalender- oder Scheduler-Dienste;
  bestehende Packs werden beim Update nicht ungefragt verändert.

## Finanzanalyse und Code-Review (2026-12-01)

- **`agentkit finanzanalyse <Ordner>`** ([Anleitung](docs/FINANZANALYSE.md)): `zahlen.csv` mit
  Bilanz und GuV rein, Memo an die Geschäftsführung raus. Die Kennzahlen und die URG-Prüfung
  (§ 22 Abs 1 Z 1) rechnet das Programm (`agentkit/kennzahlen.py`), die KI schreibt nur
  `memo.md`. Danach prüft das Programm jede Zahl samt Einheit und Vorzeichen gegen die Daten; der Agent hat dieselbe
  Prüfung als Werkzeug `check_finanz_memo`. `agentkit kennzahlen` liefert die Tabelle ohne KI.
  Mit Sonnet 5.5 am Beispiel Musterbau GmbH: 77 s, jede Zahl belegt, Ursachen nur aus
  `hinweise.md`.
- **`agentkit review` / `agentkit code --review`** ([Anleitung](docs/CODING-AGENT.md)): Prüfer
  sieht nur Diff und geänderte Dateien in einem Temp-Ordner, Geheimnisse nach Name, Ordner und Inhalt ausgelassen;
  der Host prüft jede Befundstelle `datei:zeile`. Live: zwei echte Fehler gefunden (55 s),
  `code --review` sauber (120 s).
- **Schreibgrenze:** Eine Datei außerhalb der Liste wird jetzt als Meldung abgelehnt statt den
  Lauf abzubrechen (Anlass: Planer-Prompt verlangte `STATUS.md`). Ausbrüche brechen weiter ab.
- Der alte Programmier-Agent (`agents/programming-agent`, `Start-Coding-Agent.ps1`) ist entfernt.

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
Marketingagent sollten Ziele mit austauschbaren Skills planen, ausfuehren,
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

## Offene Abnahme des Gesamtziels

1. Nutzbare, interessante und quellentreue Marketingtexte im echten
   Generierungsablauf nachweisen. Die bisherigen Qualitaetsversuche sind
   nicht freigegeben; Fehler und ungepruefte Faelle bleiben im Nenner.
2. Vollstaendige isolierte Marketingbot-Integration pruefen, erst danach
   begrenzt uebernehmen.

Der fruehere schwere Coding-Einstieg (`agents/programming-agent`,
`Start-Coding-Agent.ps1`) hat seine Abnahme nie bestanden (V7/V8) und ist
am 2026-12-01 entfernt; Coding laeuft ueber `agentkit code`.
`Start-Marketing-Agent.ps1` oeffnet den Marketing-Einstieg, keine zweite
Bot-Instanz und keine Live-X-Aktion. [Agentic-Abnahme](docs/AGENTIC-ACCEPTANCE.md).

## Historische Nachweise

Der [vollstaendige fruehere Status](https://github.com/svensteiner/agenten-vorlage/blob/e554863/STATUS.md)
bleibt mit allen Zwischenstaenden erhalten. Einzelne fehlgeschlagene Laeufe:
[V4](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v4-terminal.json),
[V5](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v5-terminal.json),
[V6](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v6-terminal.json),
[V7](docs/evidence/execution-profiles-20261017/marketing-evidence-correction-v7-terminal.json).
Alle Rohbelege bleiben erhalten; fruehere Gruenstaende sind keine aktuelle
Produktionsfreigabe.

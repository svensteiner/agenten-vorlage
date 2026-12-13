# AgentKit 0.6.0

**Bei welchen Rechnungen sollten Sie heute nachfassen?** Der [Forderungsagent](https://aistudioxyz.com/forderungen/) sortiert offene Posten aus Ihrer EUR-CSV, verfolgt Zahlungszusagen und stellt Streitfälle zurück. Die lokale Tagesliste mit Entwürfen benötigt weder ein Sprachmodell noch einen API-Schlüssel. Ihr Team prüft die Zahlungseingänge und entscheidet über den Versand. AgentKit versendet keine Nachrichten.

[Produktübersicht](https://aistudioxyz.com/agentenvorlage/) · [Grafische Übersicht als PDF](https://aistudioxyz.com/agentenvorlage/AgentKit.pdf) · [Betriebsgrenzen](docs/PILOT-SCHUTZ.md) · [Technische Abnahme 0.6.0](docs/ABNAHME-0.6.0.md)

## Betreuter Windows-Arbeitsplatz für offene Posten

Für den einzelnen Buchhaltungsprozess gibt es eine [portable Pilotausgabe](docs/Arbeitsplatz.html). Die Windows-Anwendung enthält ihre eigene Laufzeit. Öffnen Sie `Forderungsagent.exe` und wählen Sie „Mit Musterdaten testen“. Die Ersteinrichtung eines Betriebs umfasst den Spaltenabgleich, die Saldenkontrolle und die Festlegung der Zugriffsrechte. Die [Importprofile](docs/IMPORTPROFILE.md) verarbeiten vereinbarte CSV-Exporte. Den tatsächlichen Ablauf prüfen Sie mit dem [Pilotprotokoll](docs/PILOTABNAHME.md).

Im Quellbaum starten Sie den Arbeitsplatz unter Windows mit `python -m betrieb.start`. Für einen isolierten Funktionstest ohne Windows-Aufgabe und ohne echte Betriebsdaten verwenden Sie `python -m betrieb.start --selbsttest`. Für den ZIP-Bau in einer frischen Python-3.12-x64-Umgebung mit Tk zuerst `python -m pip install pyinstaller==6.19.0 pypdf==7.3.1`, dann `python -m scripts.desktop_release Forderungsagent.zip` ausführen. Die nicht signierte Ausgabe ist für betreute Pilotinstallationen vorgesehen.

## Windows-Paket mit Offline-Installation

Im entpackten Windows-Paket `START.md` lesen und PowerShell im AgentKit-Ordner öffnen. Das Paket enthält die Python-Abhängigkeiten für CPython 3.11 bis 3.14 auf Windows x64.

```powershell
.\AgentKit.cmd installieren
$abs = (Resolve-Path -LiteralPath '.\muster').Path
.\AgentKit.cmd forderungen --ordner $abs --datei "$abs\posten.csv" --stichtag 2026-12-10
```

Im Musterfall sind 4.590 Euro offen. Bei AR-1042 und AR-1048 sollten Sie wegen insgesamt 2.750 Euro nachfassen. Die übrigen 1.840 Euro entfallen auf einen Streitfall und eine laufende Zahlungszusage. Der Befehl zeigt das Ergebnis im Terminal. Für den betreuten Einsatz vereinbaren Sie mit dem Team den Export, den Tageslauf und die Zuständigkeit für die Freigabe. Die [Anleitung zum Forderungsagenten](docs/FORDERUNGEN.md) beschreibt die Einrichtung.

Weitere Beispiele im Windows-Paket

- Mit `.\AgentKit.cmd testdaten` die Werkzeuge an einer synthetischen Testfirma prüfen. Mit `--ziel NEUER_ORDNER` bleiben die CSV-Dateien und der Abnahmebericht erhalten.
- Mit `.\AgentKit.cmd pilot demo` die Rechnung M-288, eine Dublette und ein fehlendes Konto prüfen.
- [Zwölf Rollen ausprobieren](docs/ROLLEN.md) und die Ergebnisse anhand der Prüfkriterien nachvollziehen.
- Mit `.\AgentKit.cmd testshop NEUER_ORDNER` einen Python-Testshop anlegen oder [zwei Programmieraufgaben vergleichen](docs/BENCHMARK.md).

## Aus dem Quellordner mit Musterdaten starten

Im vollständigen Checkout können Sie für den lokalen Test in einer eigenen Python-Umgebung die folgenden Befehle ausführen. Die Installation benötigt Zugriff auf die Paketquellen.

```powershell
python -m pip install .
$abs = (Resolve-Path -LiteralPath '.\agentkit\spezialisten\forderungsagent\evals\tagesliste').Path
python -m agentkit forderungen --ordner $abs --datei "$abs\posten.csv" --stichtag 2026-12-10
```

## Mit einem Sprachmodell in OpenWorker arbeiten

1. [OpenWorker](https://github.com/andrewyng/openworker) installieren, starten und den Modellzugang lokal einrichten.
2. Unter Windows `AgentKit-installieren.cmd` starten. Bei einer Erstinstallation ohne bestehende MCP-Konfiguration und ohne Beispielordner legt der Installer eine Musterfirma unter `%LOCALAPPDATA%\AgentKit\Beispiel` an. Bei Updates bleiben vorhandene Werkzeugfreigaben erhalten.
3. In OpenWorker unter *Coworker* die Finanzanalyse wählen, diesen Ordner öffnen und den Auftrag aus `LIESMICH.txt` übernehmen. Einen anderen Arbeitsordner stets ausdrücklich einrichten. Falls bereits eine Konfiguration existiert, so beginnen:

```powershell
python -m agentkit beispiel finanzanalyse
# Den ausgegebenen Befehl für den neuen Beispielordner ausführen.
python -m agentkit selbsttest
python -m agentkit pilot demo
```

`python -m agentkit einrichten --ordner "C:\Pilot\Musterfirma"` beschränkt die AgentKit-Werkzeuge auf einen vorhandenen Ordner. Der Pilot mit der Rechnung M-288 läuft lokal ohne Modell. Für Cloud-Aufträge dürfen nur freigegebene Inhalte an den Anbieter gehen. Im Pilot mit getrennten Testdaten arbeiten und alle Vorschläge vor der Verwendung fachlich prüfen.

## Die Spezialisten

12 Rollen nutzen 19 Fachwerkzeuge über fünf lokale Dienste. Der Prüfkatalog enthält 37 Modellfälle.

| Spezialist | Was Sie bekommen |
|---|---|
| [Forderungsagent](docs/FORDERUNGEN.md) | Tagesliste mit offenen Rechnungen, fälligen Zahlungszusagen und Entwürfen zur Prüfung. Bei Streit oder Mahnstopp bleibt der Fall intern. |
| [Eingangsrechnungsprüfung](docs/RISIKO.md) | XML-Rechnungen mit Stammdaten und bisherigen Belegen abgleichen, Abweichungen bei Beträgen, UID, IBAN oder Rechnungskopie erkennen |
| [Auftragsprüfung](docs/RISIKO.md) | Vor Auftragsannahme oder Ausgangsrechnung Außenstände, Zahlungsverhalten und Kreditrahmen prüfen. Behördliche Auskünfte erfordern separate Berechtigungen. |
| BMD-Buchungsvorschlag | `buchungen.csv` für den Import in BMD NTCS (geprüft), Prüfliste mit Rückfragen, auf Wunsch Bankabstimmung mit dem Kontoauszug, Zahlungsvorschlag als SEPA-Datei zur Freigabe im Online-Banking, Mahnvorschlag mit Verzugszinsen und Reisekosten im In- und Ausland (Taggeld, Nächtigungs- und Kilometergeld); zahlt und verschickt nichts |
| UVA-Vorbereitung | alle Kennzahlen der Umsatzsteuervoranmeldung (U 30), Zahllast oder Gutschrift, Fälligkeit und offene Punkte; keine Abgabe über FinanzOnline |
| Monatsabschluss | Buchungsvorschläge für anteilige Sonderzahlungen, Urlaubsrückstellung, Rechnungsabgrenzung und AfA |
| Liquiditätsvorschau | 13 Wochen Liquidität mit tiefstem Stand, Schwankungsband und Risiken |
| Controlling-Monatsbericht | Soll/Ist-Bericht mit erklärten Abweichungen, jede Zahl mit Datei und Zelle belegt |
| Finanzanalyse | Memo zum Jahresabschluss an die Geschäftsführung ([Format](docs/FINANZANALYSE.md)) |
| LinkedIn-Post | Post-Entwurf auf Deutsch, nur aus belegten Fakten |
| Recherche-Brief | Entscheidungsvorlage auf einer Seite, mit Quellen |
| [Coding-Agent](docs/CODING-AGENT.md) | Python-Fehler beheben, Regressionstests schreiben, Testprotokoll und geprüften Patch vorlegen |

Die Entscheidung über Buchung, Zahlung, Versand und Übernahme von Code bleibt beim Menschen.

Eingangsrechnungen und Aufträge lassen sich mit `agentkit risiko` ohne Sprachmodell prüfen. Für die automatisierte Ausgabe und die optionalen Behördenanbindungen siehe [Einrichtung und Beispieldaten](docs/RISIKO.md). In der CLI ist Claude Haiku 5.5 das Standardmodell für Modellprüfungen. In der OpenWorker-App das tatsächlich gewählte Modell kontrollieren.

## Welche Prüfungen laufen?

- **Rechenwerkzeuge.** Python berechnet die Kennzahlen und Beträge. Für Memo, UVA, Monatsabschluss und Liquiditätsvorschau prüfen Werkzeuge die Zahlen im Entwurf.
- **Fundstellen.** Aus PDF-, Excel- und Word-Dateien lassen sich Fundstellen wie `Saldenliste!C5` oder Seitenangaben übernehmen.
- **Offene Punkte.** Rechtslage, Steuercodes, mehrdeutige Zuordnungen und geänderte Bankverbindungen mit der zuständigen Fachperson klären.

## Selbsttest

Die Befehle hier lauten `python -m agentkit …`. Funktioniert `python` auf Ihrem Rechner nicht, nehmen Sie
den Startbefehl, den das Installationsprogramm am Ende anzeigt (z. B. `py -3 -m agentkit`).

```powershell
python -m agentkit selbsttest
```

Zeigt mit Ampel, ob Python, OpenWorker, die Spezialisten, die Werkzeug-Server und der
Modellschlüssel bereit sind. Vom Schlüssel wird nur angezeigt, wo er eingetragen ist. Rote Punkte
nennen die nötige Handlung, gelbe sind optional. Mit `--mit-modell` läuft zusätzlich ein kleiner
Auftrag (kostet wenige Cent).

Zeigt der Selbsttest „OpenWorker wurde mit diesem Benutzerkonto noch nie gestartet“: OpenWorker einmal
starten. Die Spezialisten sind dann schon da, die Installation muss nicht wiederholt werden. Meldet die
Installation „Der Ordnerpfad ist für Windows zu lang“: PowerShell als Administrator öffnen, diesen Befehl
ausführen und die Installation wiederholen:

```powershell
Set-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem LongPathsEnabled 1
```

## Automatisierte Testläufe

Für einen konkreten Testordner ist ein Lauf ohne Rückfragen möglich. Die Variable gilt nur in dieser Sitzung. Eine Datei `STOP` verhindert den nächsten Start. Laufende Aufträge beendet sie nicht.

```powershell
$env:AGENTKIT_LAUFORDNER = (Resolve-Path 'C:\Pilot\Musterfirma').Path
try {
    python -m agentkit lauf finanzanalyse --ordner $env:AGENTKIT_LAUFORDNER --auftrag "Memo für die Musterfirma erstellen"
} finally {
    Remove-Item Env:AGENTKIT_LAUFORDNER
}
```

Das Protokoll liegt unter `%APPDATA%\coworker\agentkit-laeufe`. Mit `--json` stehen Status, Dauer, verfügbare Kostenangaben und Dateiänderungen für Skripte bereit. Die Ordnergrenze der MCP-Werkzeuge ersetzt keine Isolation des Betriebssystems. [Betrieb und Grenzen](docs/OPENWORKER.md).

## Ohne KI

```powershell
python -m agentkit kennzahlen "C:\Mandanten\Musterbau GmbH" --unternehmen "Musterbau GmbH" --jahr 2026
python -m agentkit bmd-pruefen "C:\Mandanten\Huber\buchungen.csv" --zuordnung "C:\Mandanten\Huber\zuordnung.csv"
```

`--zuordnung` ist die Kanzleivorgabe, welcher Steuercode zu welcher Kennzahl gehört (wie bei der
Umsatzsteuervoranmeldung); ohne die Angabe gilt die Standardzuordnung, und die Ausgabe nennt, welche
Zuordnung verwendet wurde. Die Standardzuordnung ist keine BMD-Codeliste: Steuercode 3 ist dort die
innergemeinschaftliche Lieferung, in BMD meist nicht abzugsfähige Vorsteuer, auch 4, 5 und 7 weichen ab.
Die Steuercodes deshalb vor der ersten Weitergabe mit der Kanzlei abgleichen.

`python -m agentkit --help` zeigt alle Befehle.

## Für Entwickler

- Neue Skills, Spezialisten und Werkzeuge: [docs/BAUKASTEN.md](docs/BAUKASTEN.md).
- OpenWorker aus dem Quellstand und bekannte Lücken: [docs/OPENWORKER.md](docs/OPENWORKER.md).
- Für Codeaufträge und die vollständige Modellabnahme zuerst `python -m agentkit sandbox` ausführen. Die [Testumgebung](docs/CODING-AGENT.md) benötigt lokales Docker unter Linux oder WSL 2 mit Ubuntu.
- `python -m ruff check .` und `python -m unittest discover -v` prüfen das Projekt lokal.
- Mit lokalem `ANTHROPIC_API_KEY` die Modellabnahme starten. Diese Aufrufe kosten Geld.

```powershell
python -m agentkit pruefen --kalibrieren
python -m agentkit pruefen --wiederholungen 3
python -m agentkit pruefen --verlauf
python -m agentkit abnahme
```

Die Abnahme liest die neuesten Serien für das gewählte Modell. Fehlende, veraltete oder schwankende Ergebnisse verhindern die Freigabe. Die Bewertung umfasst Dateien, Pflichtwerkzeuge, die Reihenfolge von Berechnung und Ausgabe sowie ausgewählte Textkriterien. Für `openai:gpt-5.4-mini` bei jedem Schritt `--modell openai:gpt-5.4-mini` angeben und `OPENAI_API_KEY` lokal bereitstellen.

Die frühere eigene Agenten-Engine liegt im Git-Tag `archive/agentkit-eigene-engine-2026-12-06`.

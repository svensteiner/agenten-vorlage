# AgentKit {version} unter Windows

**Welche Rechnungen gehören heute auf die Liste zum Nachfassen?** Der [Forderungsagent](https://aistudioxyz.com/forderungen/) zeigt Ihnen abgelaufene Zahlungszusagen, überfällige Rechnungen und Fälle zur internen Klärung. Die Tagesliste lässt sich lokal ohne OpenWorker, Sprachmodell oder API-Schlüssel erstellen. Es erfolgt kein Versand.

Die [Produktübersicht](AgentKit.pdf) zeigt die zwölf Rollen und auf Seite 8 die Tagesliste mit vier Musterrechnungen. In der [Anleitung zu den Rollen](docs/ROLLEN.md) finden Sie die jeweiligen Musteraufträge. Der [Abnahmebericht](docs/ABNAHME-{version}.md) beschreibt die geprüfte Umgebung und deren Grenzen.

## Den Musterfall lokal prüfen

Sie benötigen Windows x64 mit CPython 3.11 bis 3.14. Verwenden Sie nur Pakete aus einer vertrauenswürdigen Quelle und vergleichen Sie vor dem Entpacken den SHA-256-Wert des ZIP mit dem separat übermittelten Wert. Entpacken Sie das ZIP in einen neuen Ordner und öffnen Sie PowerShell im Unterordner `AgentKit` neben `AgentKit.cmd`.

```powershell
.\AgentKit.cmd installieren
$abs = (Resolve-Path -LiteralPath '.\muster').Path
.\AgentKit.cmd forderungen --ordner $abs --datei "$abs\posten.csv" --stichtag 2026-12-10
```

Die JSON-Ausgabe im Terminal zeigt vier offene Rechnungen über insgesamt **4.590 Euro**. Bei zwei davon stehen zusammen **2.750 Euro zum Nachfassen** an.

| Beleg | Offen | Befund am 10.12.2026 | Nächster Schritt |
|---|---:|---|---|
| AR-1042 | 1.800 € | Zahlungszusage verstrichen | Entwurf prüfen |
| AR-1048 | 950 € | Überfällig ohne Zusage | Entwurf prüfen |
| AR-1051 | 640 € | Strittig | Intern klären |
| AR-1053 | 1.200 € | Zusage läuft noch | Zahlungstermin abwarten |

Der Musterlauf zeigt die Liste ausschließlich im Terminal. Für den betreuten Betrieb legen Sie gemeinsam mit dem Team einen eigenen Mandantenordner fest. Prüfen Sie vor der Kontaktaufnahme die aktuellen Zahlungseingänge und Vereinbarungen. Die [Anleitung zum Forderungsagenten](docs/FORDERUNGEN.md) beschreibt den CSV-Export und die optionale Planung mit `scripts\Forderungen-planen.ps1`.

## Installation und weitere Beispiele

Mit `.\AgentKit.cmd pilot demo` prüfen Sie eine Musterrechnung, eine Dublette und ein fehlendes Konto. Mit `.\AgentKit.cmd spezialisten` sehen Sie die Rollenliste.

Die Installation prüft die Paketdateien und richtet die AgentKit-Laufzeit in `%LOCALAPPDATA%\AgentKit\Runtime` ein. Die Python-Abhängigkeiten und die Musterrechnung M-288 funktionieren offline. OpenWorker, Git, Docker und ein eigener Modellzugang sind separate Voraussetzungen für die jeweiligen Aufgaben. Ein Update wird in einer eigenen Umgebung installiert, wenn sich die Paketdateien ändern.

Der Starter vergleicht bei jedem Aufruf die installierten Paketdateien mit den mitgelieferten Wheels. Bei einer Abweichung die Herkunft und Prüfsumme des ZIP erneut prüfen. Durch `.\AgentKit.cmd installieren` werden beschädigte Paketdateien aus dem geprüften Paket neu installiert.

Bei `WinError 206` ist der Installationspfad zu lang. Wählen Sie einen kurzen lokalen Ordner, auf den nur Ihr Windows-Konto Schreibzugriff hat. Setzen Sie in diesem Fall vor der Installation und in jedem neuen Terminal dieselbe Variable, beispielsweise `$env:AGENTKIT_RUNTIME_DIR = "$env:USERPROFILE\AK"`. Speichern Sie die Laufzeit getrennt von den Ordnern mit Aufträgen.

## Optional mit OpenWorker verbinden

Ist die CLI bereits im Suchpfad, genügt die normale Installation. Andernfalls einmal den vollständigen Pfad zum Programm angeben. Er bleibt in der lokalen Laufzeit hinterlegt. Das Beispiel zeigt einen Platzhalter.

```powershell
.\AgentKit.cmd installieren --openworker "C:\Pfad\zu\openworker.exe"
.\AgentKit.cmd beispiel finanzanalyse
```

Nach einem Umzug von OpenWorker den Installationsbefehl mit dem neuen Pfad wiederholen. `.\AgentKit.cmd installieren --openworker-vergessen` entfernt die gespeicherte Zuordnung. Anschließend gilt die normale Programmsuche. Die lokale Rechnung, die Rollenliste und die Auswertung vorhandener Nachweise funktionieren auch bei einem veralteten Pfad.

Kopieren Sie den ausgegebenen Beispielordner. Setzen Sie ihn im folgenden Befehl ein. Damit begrenzen Sie die AgentKit-Werkzeuge für OpenWorker auf den ausgewählten Ordner. Öffnen Sie OpenWorker einmal und starten Sie den Selbsttest.

```powershell
.\AgentKit.cmd einrichten --ordner "C:\Pfad\zum\Beispiel"
.\AgentKit.cmd selbsttest
```

Hinterlegen Sie für die App den Modellzugang in OpenWorker. Für einzelne Terminalbefehle können Sie eine lokal geschützte UTF-8-Textdatei mit dem Anthropic-Schlüssel angeben. Der Starter übergibt den Inhalt über die Prozessumgebung und speichert ihn nicht in der Konfiguration. Wählen Sie eine lokale Datei ohne Verknüpfungen außerhalb der Projekt-, Test-, Laufzeit- und Paketordner. Keine Schlüssel in den Chat oder in den Auftrag schreiben.

```powershell
.\AgentKit.cmd --schluesseldatei "C:\Pfad\zum\Schluessel.txt" selbsttest
```

Für Python-Aufträge zuerst `.\AgentKit.cmd sandbox` ausführen. Dafür werden Git, eine lokale Docker Engine in Ubuntu unter WSL 2 und einmalig Internetzugriff benötigt. Die Testcontainer besitzen keinen externen Netzwerkzugang. Das Cloud-Modell kann freigegebenen Quelltext sehen. Details stehen in [Coding-Agent](docs/CODING-AGENT.md).

## Den Coding-Agent ausprobieren

Mit Git und Python legen Sie einen neuen Testshop in einem eigenen Ordner an. Wenn das Ziel bereits existiert, wählen Sie einen anderen Namen.

```powershell
.\AgentKit.cmd testshop "$env:LOCALAPPDATA\AgentKit-Testshop"
```

Das Skript zeigt die nächsten Befehle. Erst ein Modellauftrag kann API-Kosten verursachen. Die [Benchmark-Anleitung](docs/BENCHMARK.md) erklärt die separate Prüfung mit unabhängigen Fällen.

## Eigene Testfirma erzeugen

```powershell
.\AgentKit.cmd testdaten --ziel "$env:LOCALAPPDATA\AgentKit-Testfirma"
.\AgentKit.cmd benchmark --export Vergleich
```

Beide Aufrufe arbeiten lokal und benötigen einen jeweils neuen Zielordner. Die Testfirma umfasst zwölf Monate und absichtlich fehlerhafte Belege. `Abnahme.json` listet bei jeder der 30 Kontrollen Soll und Ist. Der Aufruf ohne `--ziel` arbeitet nur in einem temporären Verzeichnis. Es werden weder Buchungen importiert noch Modellanfragen gestellt.

Der Export legt zwei Python-Aufgaben für einen [Vergleich](docs/BENCHMARK.md) an. Die getrennten Referenztests bleiben außerhalb der Aufgabenordner. Nutzen Sie `.\AgentKit.cmd --help` für die Übersicht und `.\AgentKit.cmd hilfe` für alle Kernbefehle.

## Rechnungen und Aufträge prüfen

Starten Sie mit der [Anleitung für beide Prüfungen](docs/RISIKO.md). Unter `muster` liegen unabhängige Beispieldaten. Die folgenden Befehle arbeiten ohne Modellkosten. Der Rückgabewert 2 bedeutet offene Punkte, 3 eine interne Sperre zur fachlichen Prüfung.

```powershell
.\AgentKit.cmd risiko eingang --ordner "$PWD\muster" --datei "$PWD\muster\eingang.xml"
.\AgentKit.cmd risiko auftrag --ordner "$PWD\muster" --datei "$PWD\muster\auftrag.json"
```

## Betrieb

Vor einer Freigabe mit Betriebsdaten die [Betriebsgrenzen](docs/PILOT-SCHUTZ.md) prüfen. Die Modellabnahme verwendet lokale Testserien. Der Export enthält keine Zugangsdaten, Anwendungsdatenbanken oder Nutzerprotokolle. Der normale Selbsttest führt keinen kostenpflichtigen Modellaufruf aus.

Die technische Dokumentation nutzt `python -m agentkit`. Für die isolierte Windows-Installation ersetzen Sie diesen Teil durch `.\AgentKit.cmd`. Der [Quellstand auf GitHub](https://github.com/svensteiner/agenten-vorlage/tree/{commit}) enthält auch die Entwicklungs- und Betriebsprüfungen.

# AgentKit {version} unter Windows

Öffnen Sie zuerst [die Produktübersicht](AgentKit.pdf). Sie zeigt die neun Rollen und zwei Beispiele. Der [Abnahmebericht](docs/ABNAHME-{version}.md) beschreibt die geprüfte Umgebung und deren Grenzen.

## Installation und erste Prüfung

Sie benötigen Windows x64 mit CPython 3.11 bis 3.14. Entpacken Sie das ZIP in einen neuen Ordner und öffnen Sie dort PowerShell. Verwenden Sie nur Pakete aus einer vertrauenswürdigen Quelle und vergleichen Sie den SHA-256-Wert des ZIP mit dem separat übermittelten Wert.

```powershell
.\AgentKit.cmd installieren
.\AgentKit.cmd pilot demo
.\AgentKit.cmd spezialisten
```

Die Installation prüft die Paketdateien und richtet die AgentKit-Laufzeit in `%LOCALAPPDATA%\AgentKit\Runtime` ein. Die Python-Abhängigkeiten und die Musterrechnung M-288 funktionieren offline. OpenWorker, Git, Docker und ein eigener Modellzugang sind separate Voraussetzungen für die jeweiligen Aufgaben. Ein Update wird in einer eigenen Umgebung installiert, wenn sich die Paketdateien ändern.

Der Starter vergleicht bei jedem Aufruf die installierten Paketdateien mit den mitgelieferten Wheels. Bei einer Abweichung die Herkunft und Prüfsumme des ZIP erneut prüfen. Durch `.\AgentKit.cmd installieren` werden beschädigte Paketdateien aus dem geprüften Paket neu installiert.

Bei `WinError 206` ist der Installationspfad zu lang. Wählen Sie einen kurzen lokalen Ordner, auf den nur Ihr Windows-Konto Schreibzugriff hat. Setzen Sie in diesem Fall vor der Installation und in jedem neuen Terminal dieselbe Variable, beispielsweise `$env:AGENTKIT_RUNTIME_DIR = "$env:USERPROFILE\AK"`. Speichern Sie die Laufzeit getrennt von den Ordnern mit Aufträgen.

## Mit OpenWorker verbinden

Ist die CLI bereits im Suchpfad, genügt die normale Installation. Andernfalls einmal den vollständigen Pfad zum Programm angeben. Er bleibt in der lokalen Laufzeit hinterlegt. Das Beispiel zeigt einen Platzhalter.

```powershell
.\AgentKit.cmd installieren --openworker "C:\Pfad\zu\openworker.exe"
.\AgentKit.cmd beispiel finanzanalyse
```

Kopieren Sie den ausgegebenen Beispielordner. Setzen Sie ihn im folgenden Befehl ein. Damit begrenzen Sie die AgentKit-Werkzeuge für OpenWorker auf den ausgewählten Ordner. Öffnen Sie OpenWorker einmal und starten Sie den Selbsttest.

```powershell
.\AgentKit.cmd einrichten --ordner "C:\Pfad\zum\Beispiel"
.\AgentKit.cmd selbsttest
```

Hinterlegen Sie für die App den Modellzugang in OpenWorker. Für einzelne Terminalbefehle können Sie eine lokal geschützte Textdatei mit dem Anthropic-Schlüssel angeben. Der Starter übergibt den Inhalt nur an den betreffenden Prozess und speichert ihn nicht in der Konfiguration. Legen Sie die Datei außerhalb der Projekt-, Test- und Paketordner ab. Keine Schlüssel in den Chat oder in den Auftrag schreiben.

```powershell
.\AgentKit.cmd --schluesseldatei "C:\Pfad\zum\Schluessel.txt" selbsttest
```

Für Python-Aufträge zuerst `.\AgentKit.cmd sandbox` ausführen. Dafür werden Git, eine lokale Docker Engine in Ubuntu unter WSL 2 und einmalig Internetzugriff benötigt. Die Testcontainer besitzen keinen externen Netzwerkzugang. Das Cloud-Modell kann freigegebenen Quelltext sehen. Details stehen in [Coding-Agent](docs/CODING-AGENT.md).

## Betrieb

Vor einer Freigabe mit Betriebsdaten die [Betriebsgrenzen](docs/PILOT-SCHUTZ.md) prüfen. Die Modellabnahme verwendet lokale Testserien. Der Export enthält keine Zugangsdaten, Anwendungsdatenbanken oder Nutzerprotokolle. Der normale Selbsttest führt keinen kostenpflichtigen Modellaufruf aus.

Die technische Dokumentation nutzt `python -m agentkit`. Für die isolierte Windows-Installation ersetzen Sie diesen Teil durch `.\AgentKit.cmd`. Der [Quellstand auf GitHub](https://github.com/svensteiner/agenten-vorlage/tree/{commit}) enthält auch die Entwicklungs- und Betriebsprüfungen.

# Coding-Agent für Python-Projekte

Der Befehl `code` verwendet den Coding-Agenten in OpenWorker und prüft das Ergebnis separat mit Git und pytest. Ein gewöhnlicher Chat mit der Rolle führt diese Prüfungen nicht automatisch aus.

## Umfang und Schutz

Jeder pytest-Lauf verwendet ab Version 0.4.1 einen frischen lokalen Linux-Container. Fehlen Docker, das Python-Image oder ein verifiziertes Paket, stoppt der Auftrag vor dem Modellaufruf. Auch bei einem Fehler bleibt die Ausführung auf dem Host gesperrt.

- Der Test läuft als Benutzer 65534 ohne Linux-Capabilities. Das System ist schreibgeschützt. Es gibt keine eingebundenen Host-Verzeichnisse, keinen Docker-Socket im Container und keine externe Netzwerkschnittstelle.
- Die Eingaben und fünf geprüfte Python-Pakete kommen über die Standardeingabe. Unterstützt werden kleine Projekte mit Python-Standardbibliothek und pytest. Projektabhängigkeiten aus dem Entwicklerkonto stehen im Container nicht zur Verfügung.
- Pro Test gelten eine CPU, 384 MB Arbeitsspeicher, 48 MB temporärer Speicher, 32 Prozesse und 90 Sekunden Testlaufzeit. Der Host begrenzt Start, Transport und Test zusammen auf 100 Sekunden. Veränderte Eingabedateien, übersprungene Tests, ein fehlender Testabschluss oder mehr als 128.000 Bytes Ausgabe verhindern die Freigabe.
- Die Isolation betrifft die Testausführung. OpenWorker, Git und der Docker-Dienst selbst laufen außerhalb. Nur vertrauenswürdige Projekte auf einem gepflegten Testsystem verwenden. Ein Container teilt den Kernel seiner Linux-Umgebung. Für feindliche Fremdprojekte bleibt eine getrennte, kurzlebige VM nötig.

Das Repository muss sauber sein. Alle versionierten Python-Dateien (bis 500 Dateien und 5 MB) werden in eine Arbeitskopie übernommen und können vom Modell gelesen werden. Keine geheimen Daten in Quelltext, Testprotokollen oder Aufträgen. Der Parameter `--dateien` begrenzt die akzeptierten Änderungen. Die Arbeitskopie, Modellprotokolle, Tests und der Patch verbleiben lokal im Zustand von OpenWorker unter `agentkit-code`. Aufbewahrung und Löschung vorab regeln.

## Beispiel

Voraussetzungen sind Git, OpenWorker mit CLI, ein Modellzugang und Docker Engine für Linux mit lokalem Unix-Socket. Unter Windows verwendet AgentKit die WSL-2-Distribution Ubuntu mit Docker Engine. Einmalig mit Internetzugriff `python -m agentkit sandbox` ausführen. Die Einrichtung lädt das über SHA-256 festgelegte Python-Image und fünf anhand von Prüfsummen verifizierte pytest-Pakete. Führen Sie die Einrichtung nach einer Paketänderung erneut aus. Ein Probelauf prüft den effektiven Benutzer im Container. Die Prüfsummen und Ressourcenlimits stehen in [sandbox.py](../agentkit/sandbox.py).

Das Beispiel nimmt ein bestehendes Modul `shop.py` und vorhandene pytest-Tests unter `tests` an. `tests/test_rabatt.py` muss neu sein.

```powershell
python -m agentkit code C:\Test\Shop --auftrag "10 Euro Rabatt ab 100 Euro. Teste 99, 100 und 101." --dateien shop.py,tests/test_rabatt.py --tests tests --modell anthropic:claude-sonnet-5-5
```

1. AgentKit prüft den Ausgangsstand. Bereits scheiternde oder übersprungene Tests stoppen den Auftrag.
2. OpenWorker bearbeitet die Kopie ohne Shell-Werkzeug. Bestehende Tests und alle Dateien außerhalb der Liste bleiben geschützt. Eine unerlaubte Änderung bricht die Abnahme ab.
3. Ein neuer Test muss den Fehler mit einer fehlgeschlagenen Assertion auf dem alten Stand zeigen. Auf dem neuen Stand müssen der Regressionstest und das gesamte Testverzeichnis bestehen.
4. Bei einem misslungenen Versuch erhält der Agent das Testprotokoll zur Korrektur. Standard sind drei Runden, mit `--runden` lassen sich eine bis fünf einstellen. Ein pytest-Aufruf hat maximal 90 Sekunden.
5. AgentKit vergleicht den Projektstand erneut und prüft den Patch mit `git apply --check`. Erst dann erhalten Sie `vorschlag.patch` und `bericht.json`. Der Mensch prüft den Diff und entscheidet über Anwendung, Commit und Auslieferung.

## Modell wechseln

Claude verwendet `ANTHROPIC_API_KEY`, alternativ ist `--modell openai:gpt-5.4-mini` mit `OPENAI_API_KEY` möglich. Für ein späteres lokales Modell unterstützt der Befehl `--modell ollama:modellname` über einen kompatiblen lokalen OpenWorker-Anschluss. Vor dem Wechsel Werkzeugaufrufe, Dateischreibzugriffe und denselben Shop-Test in einer Testumgebung wiederholen. Die ASUS-Anbindung ist noch nicht abgenommen.

Die zwei Modellfälle prüfen Dateiinhalte, Syntax, die Wirkung des Regressionstests am alten und neuen Code sowie unabhängige Referenztests im Container. Die automatisierten Tests von `code` prüfen zusätzlich echte Git- und pytest-Abläufe.

## Betrieb prüfen

Im Checkout nach der Einrichtung unter PowerShell mit `$env:AGENTKIT_CONTAINER_TESTS = "1"` die Integration aktivieren. Dann `python -m unittest -v tests.test_sandbox tests.test_coding` ausführen. Diese Tests sind ein eigener Lauf im GitHub-Workflow.

Technische Referenzen sind die Docker-Dokumentation zu [Containern](https://docs.docker.com/engine/containers/run/), [Netzwerkisolation](https://docs.docker.com/engine/network/drivers/none/) und [Ressourcenlimits](https://docs.docker.com/engine/containers/resource_constraints/).

## Vergleich auf derselben Aufgabe

Im AgentKit-Checkout startet `python -m scripts.benchmark_code --testcode-ausfuehren --modell anthropic:claude-sonnet-5-5` einen echten, kostenpflichtigen Test. Nur auf einem isolierten Testsystem ausführen. Für einen späteren Vergleich lediglich das Modell austauschen. Das Skript legt ein kleines Git-Projekt an. Der Agent soll zwei Module für monatliche Rechnungstermine korrigieren. Er muss die beiden Bestandstests erhalten und einen wirksamen Regressionstest hinzufügen.

Erst nach Abschluss der Änderung prüft das Skript die Implementierung separat mit einem anderen Rechenweg. 90 Kombinationen umfassen Monatsenden, negative Verschiebungen, Jahreswechsel und Schaltjahre einschließlich 2000 und 2100. Die Ergebniszeile nennt Modell, erfolgreiche Fälle, Runden, Laufzeit und Protokoll. Für einen Vergleich mit einem anderen Assistenten dieselben Ausgangsdateien und nur den Auftrag verwenden, dann dieselbe unabhängige Prüfung starten. Mehrere Aufgaben und Wiederholungen sind nötig, bevor sich allgemeine Qualitätsaussagen treffen lassen.

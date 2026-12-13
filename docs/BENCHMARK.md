# Coding-Agent und externe Lösungen vergleichen

Der Vergleich beantwortet eine begrenzte Frage. Besteht eine eingereichte Python-Lösung dieselben Bestandstests, weist sie den ursprünglichen Fehler nach und besteht sie unabhängige fachliche Prüfungen? Beide Aufgaben zählen jeweils einmal. Die Einzelprüfungen innerhalb einer Aufgabe beruhen auf demselben Reparaturversuch.

| Aufgabe | Funktionsumfang | Unabhängige Prüfungen |
|---|---|---:|
| `kalender-v1` | Monatsende, Schaltjahre, Rechnungszyklen und Rückwärtsrechnung | 90 |
| `intervalle-v1` | Überlappungen, leere und angrenzende Zeitintervalle, doppelte Einträge, fehlerhafte Grenzen | 68 |

## Lokale Lösungen ohne Modellaufruf prüfen

Voraussetzungen sind ein AgentKit-Checkout mit installiertem Paket oder das Windows-Paket und die [isolierte Docker-Testumgebung](CODING-AGENT.md). Einmalig mit Internetzugriff `python -m agentkit sandbox` ausführen. Für die folgenden Schritte benötigt die Prüfung weder einen Modellschlüssel noch eine Netzwerkverbindung.

Im installierten Windows-Paket `.\AgentKit.cmd sandbox` zur Einrichtung verwenden und in allen folgenden Befehlen `python -m scripts.benchmark_code` durch `.\AgentKit.cmd benchmark` ersetzen.

```powershell
python -m scripts.benchmark_code --export VergleichA
```

1. Für jede Aufgabe nur den zugehörigen Unterordner und den Auftrag aus der gleichnamigen Textdatei bereitstellen. Quelltext des Benchmarks, Referenzlösungen und Testberichte bleiben außerhalb des Arbeitsbereichs des Assistenten. Für jeden weiteren Assistenten oder Versuch mit einem neuen Ordner beginnen.
2. Ausschließlich die zwei genannten Module bearbeiten und die verlangte neue Testdatei schreiben lassen. Die vorhandene Testdatei und die Auftragsdatei bleiben bytegenau erhalten. Die Prüfung liest je Aufgabe diese vier Python-Dateien und die zugehörige Textdatei. Zusätzliche Dateien werden ignoriert. Für einen fairen Vergleich dieselben Werkzeuge, Rückmeldungen, Laufzeit- und Kostenlimits vereinbaren und Abweichungen protokollieren.
3. Die Lösung auf einer isolierten Testmaschine prüfen. Die Prüfung verändert den abgegebenen Ordner nicht.

```powershell
python -m scripts.benchmark_code --vergleich VergleichA --testcode-ausfuehren
```

Nur eine Aufgabe lässt sich bei Export und Vergleich mit `--fall kalender-v1` oder `--fall intervalle-v1` auswählen. Beide Aufgaben sind öffentlich. Bei unbekannten oder absichtlich manipulativen Eingaben gelten die [Grenzen der Isolation](CODING-AGENT.md).

## AgentKit mit einem Modell ausführen

Der folgende Aufruf startet eine Modellreparatur und kann Kosten verursachen. Voraussetzung ist der jeweilige eingerichtete Modellzugang. Ohne `--fall` startet im Modellmodus ausschließlich der Kalenderfall. Für beide Aufgaben ausdrücklich `--fall alle` angeben.

```powershell
python -m scripts.benchmark_code --modell anthropic:claude-sonnet-5-5 --fall kalender-v1 --testcode-ausfuehren
```

AgentKit arbeitet an einer temporären Kopie und wendet den geprüften Patch dort an. Danach durchläuft das Ergebnis dieselbe Prüfung wie eine externe Lösung. Der Prüfablauf führt die Bestandstests im Ausgangszustand aus, prüft den neuen Regressionstest auf beiden Fassungen und kontrolliert Bestandstests sowie Gesamtsuite. Die unabhängigen Prüfungen laufen in einem eigenen Container mit den beiden Implementierungsdateien und den jeweiligen Referenztests. Der Kalenderfall rechnet in Tagen. Die Intervallprüfung ermittelt die belegten Minuten einzeln.

## Ergebnis lesen

Die Ausgabe ist ein JSON-Objekt. Exitcode `0` bedeutet, dass alle ausgewählten Aufgaben vollständig bestanden wurden. Exitcode `1` kennzeichnet einen Fehlschlag oder Abbruch und `2` ungültige Argumente.

- `aufgaben` und `geloest` geben die Zahl der Aufgaben und der vollständigen Lösungen an. `ergebnisse` enthält pro Aufgabe die Zahl der bestandenen unabhängigen Prüfungen, den erwarteten Umfang und einen Befund. Ein Testabbruch oder ein unvollständiger Prüflauf ergibt keine Gutschrift.
- `eingabe_sha256` umfasst Ausgangsdateien und Auftrag, `pruefung_sha256` die unabhängigen Tests, `loesung_sha256` die tatsächlich eingelesenen Dateien. Für Vergleiche müssen Aufgabe, Eingabe- und Prüfhash, AgentKit-Version und Container-Image übereinstimmen.
- `pruefsekunden` misst die gemeinsame Prüfung. `sekunden` umfasst im Modellmodus zusätzlich die Erzeugung und interne Validierung des Patches. Bei externen Einreichungen sind Zeit, Modell und Kosten der Erstellung separat zu dokumentieren.
- Lokale Berichte können Dateipfade enthalten. Vor einer Weitergabe prüfen und bei Bedarf entfernen.

Für belastbare Vergleiche alle Versuche einschließlich Fehlschlägen dokumentieren. Eine bestandene Lösung belegt die konkrete Aufgabe. Aus diesen zwei Aufgaben allein folgt keine allgemeine Rangfolge von Coding-Assistenten.

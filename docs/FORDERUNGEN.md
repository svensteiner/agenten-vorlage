# Offene Rechnungen im betreuten Tageslauf

Die Buchhaltung exportiert die offenen Posten jedes Mandanten in einen eigenen lokalen Ordner. AgentKit sortiert die Posten und erstellt bei Bedarf Formulierungsvorschläge. Es gibt keinen Mailversand, keinen ERP-Schreibzugriff und keine Modellanfrage. Ein Mensch gleicht die Liste mit dem tatsächlichen Zahlungseingang und den aktuellen Vereinbarungen ab.

## Erste Prüfung mit Testdaten

Verwenden Sie zunächst einen leeren, zugriffsgeschützten Ordner auf einem lokalen NTFS-Laufwerk. Bereiche mit Cloud-Synchronisation, Verknüpfungen, Netzlaufwerken oder Zugriff durch fremde Benutzer sind ungeeignet. Halten Sie das Programm und die Mandantenordner getrennt. Neutrale Pfade wie `C:\OP\M01` verwenden, weil die Aufgabenplanung Programmpfad und Ordner als Parameter speichert.

Speichern Sie dieses Beispiel als UTF-8-Datei `C:\OP\M01\posten.csv`. Verwenden Sie für den Test ausschließlich die fiktiven Daten.

```csv
kunde;beleg;offen;faellig;zusage;strittig;mahnstopp;letzte_mahnung
Musterbau GmbH;R-100;1800,00;2026-03-01;2026-03-10;nein;nein;
Testhandel AG;R-101;450,50;2026-03-01;;ja;nein;
Beispielfirma GmbH;R-102;275,00;2026-03-08;2026-03-15;nein;nein;
Probeladen GmbH;R-103;100,00;2026-03-01;;nein;nein;2026-03-12
```

Öffnen Sie PowerShell im entpackten AgentKit-Verzeichnis. Nach `.\AgentKit.cmd installieren` reicht für diese Funktion die lokale Python-Laufzeit. OpenWorker, Docker und API-Schlüssel werden dafür nicht benötigt.

```powershell
.\AgentKit.cmd forderungen --ordner "C:\OP\M01" --datei "C:\OP\M01\posten.csv" --stichtag 2026-03-15
```

Mit diesem Stichtag erwarten Sie vier offene Posten über insgesamt **2.625,50 EUR**. Nur R-100 über **1.800,00 EUR** bekommt einen Entwurf. Die Vorschau zeigt Kundendaten im Terminal und schreibt keine Datei. Nur in geschützter Umgebung ohne Sitzungsmitschnitt einsetzen. Im Quellordner mit installierten Abhängigkeiten funktioniert `python -m agentkit` anstelle von `.\AgentKit.cmd`.

## Entscheidungsregeln

| Reihenfolge | Bedingung | Aktion |
|---|---|---|
| 1 | Saldo ist null | Posten auslassen |
| 2 | Strittig oder Mahnstopp aktiv | `klaeren` |
| 3 | Zahlungsziel heute oder später | `warten` |
| 4 | Zusage für heute oder später | `zusage` |
| 5 | Seit der letzten Mahnung sind weniger als sieben Kalendertage vergangen | `warten` |
| 6 | Sonstige überfällige Posten | `nachfassen` |

Nur die letzte Gruppe erhält neutrale Entwürfe. Verstrichene Zusagen stehen darin zuerst, anschließend entscheidet der höhere offene Betrag. Bei gleichem Betrag dient die Belegnummer als Sortiermerkmal. Nach genau sieben Tagen greift die Wartefrist der fünften Regel nicht mehr. Die Regeln ersetzen keine rechtliche Beurteilung.

Der Export darf 1 bis 5.000 Datenzeilen und höchstens 2.000.000 Bytes enthalten. Pflichtspalten sind `kunde`, `beleg`, `offen`, `faellig`, `strittig` und `mahnstopp`. `zusage` und `letzte_mahnung` sind optional und dürfen leer bleiben. Wenn `waehrung` enthalten ist, muss überall `EUR` stehen.

- Trennzeichen sind Semikolon oder Komma. Bei Komma als Trennzeichen einen Wert wie `"1800,00"` in Anführungszeichen setzen. Keine Tausendertrennzeichen verwenden.
- Als Saldo den offenen Restbetrag mit höchstens zwölf Vor- und zwei Nachkommastellen liefern. Das Dezimalzeichen darf Punkt oder Komma sein. Negative Beträge getrennt klären.
- Datum im Format `JJJJ-MM-TT` oder `TT.MM.JJJJ`, Schalter als `ja`, `nein`, `true` oder `false`. Keine letzte Mahnung nach dem Stichtag angeben.
- Jede Belegnummer muss im Bestand eindeutig sein. Auch bezahlte Zeilen werden auf Vollständigkeit geprüft. Bei ungültigen Daten fällt der gesamte Lauf aus.

## Tageslauf unter Windows

Erst einen eigenen Testordner prüfen, dann je Mandant einen getrennten Betrieb einrichten. Export vollständig abschließen, bevor die Aufgabe startet. Die Datei muss das heutige lokale Änderungsdatum haben. Das Datum belegt allein keine fachliche Aktualität. Keine alte Datei durch Kopieren als heutigen Export verwenden.

Der Planer benötigt Windows PowerShell 5.1 und eine zugelassene Skriptausführung. Verwenden Sie denselben Benutzer und dieselbe Python-Version wie für die Installation. Falls erforderlich, bei jedem Aufruf `-PythonPfad "C:\Pfad\zu\python.exe"` ergänzen. Ein eigener `AGENTKIT_RUNTIME_DIR` muss auch in der Umgebung des Aufgabenbenutzers verfügbar sein.

```powershell
.\scripts\Forderungen-planen.ps1 -Ordner "C:\OP\M01" -Zeit 08:15
.\scripts\Forderungen-planen.ps1 -Ordner "C:\OP\M01" -Jetzt
.\scripts\Forderungen-planen.ps1 -Ordner "C:\OP\M01" -Zeit 08:15 -Einrichten -WhatIf
```

Der erste Aufruf validiert den Export. Der zweite erstellt die heutige Liste `Forderungen-JJJJ-MM-TT.json` im Mandantenordner. Der dritte zeigt die geplante Registrierung. Keiner dieser drei Aufrufe registriert eine Aufgabe. Im Tageslauf gilt immer das heutige lokale Datum. Das Ergebnis kann daher von der Testvorschau abweichen.

Erst nach Prüfung der Aufgabenzeit, der Berechtigungen und der menschlichen Zuständigkeit die tägliche Ausführung ausdrücklich aktivieren.

```powershell
.\scripts\Forderungen-planen.ps1 -Ordner "C:\OP\M01" -Zeit 08:15 -Einrichten
```

Die Aufgabe heißt `AgentKit-OP-` gefolgt von einer aus dem Ordnerpfad berechneten Kennung. Sie läuft täglich mit normalen Rechten des angemeldeten Benutzers. Ein verpasster Termin kann nachgeholt werden. Es wird keine zweite Instanz derselben Aufgabe parallel gestartet. Für einen Zeit- oder Pfadwechsel die bisherige Aufgabe in der Windows-Aufgabenplanung prüfen und deaktivieren. Vor einer Neuanlage unter demselben Namen die bestehende Konfiguration sichern und die bisherige Aufgabe entfernen. Bei einem Versionswechsel die Aufgabe auf den neuen Programmordner und Interpreter prüfen.

## Den Verlauf lesen

Nach jedem erfolgreichen `-Jetzt` oder geplanten Tageslauf legt der Planer zusätzlich `Verlauf-JJJJ-MM-TT.html` neben der Tagesliste ab. Sie können die Datei lokal im Browser öffnen. Sie enthält weder externe Ressourcen noch Skripte und funktioniert offline. Die Übersicht enthält vertrauliche Informationen. Schützen Sie sie wie den Export und die Tagesliste.

Der Vergleich verwendet die jüngste ältere `Forderungen-JJJJ-MM-TT.json` im selben Ordner. Der Planer vergleicht Kunde und Belegnummer gemeinsam. Groß- und Kleinschreibung spielen dabei keine Rolle. Ein anderer Firmenname erzeugt bei gleicher Belegnummer getrennte Einträge. Namensänderungen vor der weiteren Bearbeitung mit dem Stammsatz abgleichen. Am ersten Tag werden alle Posten als neu gekennzeichnet. Bei fehlenden Tagen zeigt die Übersicht eine Lücke an.

| Kennzeichnung | So lesen Sie den Vergleich |
|---|---|
| Neu | Der Posten steht nur in der aktuellen Liste. Am ersten Tag entspricht das dem gesamten Bestand. |
| Geändert | Der Betrag, die Fälligkeit, die vereinbarte Zahlung, die Aktion oder der Grund hat sich geändert. Alte und neue offene Beträge stehen nebeneinander. Änderungen der Zahlungszusage erscheinen mit beiden Terminen. |
| Entfallen | Der Posten fehlt in der aktuellen Liste. Zahlung, Gutschrift, Storno, geänderte Identität oder ein unvollständiger Export müssen fachlich geklärt werden. |
| Unverändert | Der Posten steht mit denselben Prüfdaten in beiden Listen. |

Ein Beispiel über drei Tage. Am Montag sind 1.800 EUR offen. Am Dienstag nennt der Export 1.000 EUR. Die Übersicht zeigt beide Salden. Am Mittwoch fehlt der Posten. Er erscheint mit dem letzten Stand von 1.000 EUR als entfallen. Daraus lässt sich keine Zahlung ableiten. Nur für aktuelle Posten mit der Aktion `nachfassen` können Sie einen neuen Entwurf aufklappen. Frühere Entwürfe werden nicht übernommen.

## Kontrolle und Wiederanlauf

- Legen Sie die leere Datei `STOP` ohne Erweiterung im Mandantenordner an, um den Tageslauf zu sperren. Bereits vorhandene Listen bleiben erhalten. Warten Sie das Ende eines laufenden Prozesses ab. Nach fachlicher Freigabe die Sperre entfernen und mit `-Jetzt` erneut prüfen.
- Der Planer gibt keine Kunden, Belege oder Beträge in der Konsole aus. In der Aufgabenplanung bedeutet Rückgabecode `0` Erfolg, `1` technischer Fehler, `2` ungültige Daten, Installation oder Listenkonflikt, `3` erkannte STOP-Sperre beim Start und `4` fehlender oder veralteter Export. Bei Fehlern keine frühere Liste weiterverwenden.
- Rückgabecode `5` bedeutet, dass der Vergleich nicht abgeschlossen wurde. Eine heutige JSON-Datei kann bereits vorliegen. Prüfen Sie die letzte ältere Liste, deren Summen und den aktuellen Export. Bei einer Abweichung die Ursache klären und fehlende oder beschädigte Daten aus dem geschützten Archiv wiederherstellen. Der Planer überspringt keine fehlerhafte ältere Vergleichsliste. Wiederholen Sie `-Jetzt` nach der Korrektur. Es wird keine abweichende HTML-Übersicht überschrieben.
- Eine unveränderte Wiederholung liefert dieselbe Tagesliste. Eine abweichende Liste wird nicht überschrieben. Vor einem korrigierten Lauf die alte Fassung im geschützten Archiv sichern, ihre Verwendung sperren und den heutigen Export erneut abgleichen. Eine bereits übernommene Erinnerung darf nicht doppelt bearbeitet werden.
- Die JSON-Datei enthält personenbezogene oder vertrauliche Geschäftsdaten und den SHA-256-Wert des Eingabeexports. Zugriff, Sicherung und Löschfristen intern festlegen. Bei der täglichen Sichtprüfung den Stichtag, die Anzahl und beide Summen kontrollieren. Bei Zweifeln die Exportdatei mit `Get-FileHash -LiteralPath 'C:\OP\M01\posten.csv' -Algorithm SHA256` abgleichen.

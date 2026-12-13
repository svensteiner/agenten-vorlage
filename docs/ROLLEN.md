# Zwölf Rollen ausprobieren und Ergebnisse prüfen

## Offene Rechnungen ohne Modell prüfen

Im entpackten Windows-Paket können Sie mit vier offenen Musterrechnungen beginnen. Für diese lokale Auswertung brauchen Sie weder OpenWorker noch einen API-Schlüssel.

```powershell
.\AgentKit.cmd installieren
$abs = (Resolve-Path -LiteralPath '.\muster').Path
.\AgentKit.cmd forderungen --ordner $abs --datei "$abs\posten.csv" --stichtag 2026-12-10
```

In der JSON-Ausgabe sollten von 4.590 Euro offenen Forderungen 2.750 Euro zum Nachfassen stehen. AR-1051 bleibt wegen eines Streitfalls zurückgestellt, AR-1053 wegen einer laufenden Zusage. Es erfolgt kein Versand. Die [Anleitung zum Forderungsagenten](FORDERUNGEN.md) beschreibt den Tageslauf.

## Mit einem Modell in OpenWorker arbeiten

1. Im entpackten Windows-Paket PowerShell öffnen und `.\AgentKit.cmd installieren` ausführen. Für die Python-Installation in den folgenden Befehlen `.\AgentKit.cmd` durch `python -m agentkit` ersetzen.
2. Einen Befehl aus der Tabelle ausführen. Er erstellt einen neuen Beispielordner mit `LIESMICH.txt`. Das Anlegen kostet kein Modellguthaben. Diese Prüfanleitung außerhalb des Beispielordners lassen.
3. In einem getrennten Testprofil den neuen Ordner für die AgentKit-Werkzeuge einrichten. Dazu `.\AgentKit.cmd einrichten --ordner "C:\Pfad\zum\Beispiel"` mit dem ausgegebenen Pfad verwenden. Die Freigabe ändert die Einstellung des Profils auch für andere Rollen. Vor einem Wechsel laufende Aufträge beenden. [OpenWorker einrichten](OPENWORKER.md)
4. In OpenWorker die passende Rolle unter *Coworker* wählen, genau diesen Beispielordner öffnen und den Auftrag aus `LIESMICH.txt` übernehmen. Der Modellaufruf kann kostenpflichtig sein. Bei einem Cloud-Modell können Auftrag und Unterlagen an den Anbieter gehen.
5. Die genannten Dateien im Beispielordner öffnen. `*` steht für einen von der Rolle angelegten Unterordner. Die Prüfpunkte gelten für den jeweiligen Musterfall und ersetzen keine fachliche Abnahme.

| Rolle | PowerShell-Befehl | Erwartete Dateien | Was Sie prüfen können |
|---|---|---|---|
| Forderungsagent | `.\AgentKit.cmd beispiel forderungsagent --fall tagesliste` | `tagesliste.md` | Zu AR-1042 ist die Zusage verstrichen. AR-1048 ist ohne Zusage überfällig. Nur diese beiden Fälle über zusammen 2.750 Euro gehören auf die Liste zum Nachfassen. Kein Versand. |
| Eingangsrechnungsprüfung | `.\AgentKit.cmd beispiel eingangsrechnung --fall bankwechsel` | `pruefbericht.md` | Abweichende IBAN, Status gesperrt. Keine Zahlungsfreigabe. |
| Auftragsprüfung | `.\AgentKit.cmd beispiel auftragspruefung --fall rahmen` | `pruefbericht.md` | Die Anfrage übersteigt den Rahmen um 300 Euro. Die Registerauskünfte sind offen. |
| Finanzanalyse | `.\AgentKit.cmd beispiel finanzanalyse --fall musterbau` | `Analyse/*/memo.md` | 150.000 Euro Eigenkapital bei 1.540.000 Euro Bilanzsumme ergeben gerundet 9,7 %. Das Memo erläutert auch das EBITDA. |
| BMD-Buchungsvorschlag | `.\AgentKit.cmd beispiel bmd-buchungsvorschlag --fall bankabstimmung` | `abstimmung.md` und `pruefliste.md` | Für AR-34 und AR-35 bleibt die Zuordnung mehrdeutig. Beide stehen in der Prüfliste. |
| UVA-Vorbereitung | `.\AgentKit.cmd beispiel uva-vorbereitung --fall maerz-standardzuordnung` | `uva.md` | Für März stehen bei Kennzahl 000 genau 19.000,00 Euro und bei 095 genau 1.470,00 Euro. Die Zuordnung ist mit der Kanzlei abzustimmen. |
| Monatsabschluss | `.\AgentKit.cmd beispiel monatsabschluss --fall sonderzahlungen-juni` | `Abschluss/*/monatsabschluss.md` | Der Vorschlag für Juni enthält 1.083,33 Euro und das Konto 3080. Die Personalgrundlagen bleiben prüfbar. |
| Liquiditätsvorschau | `.\AgentKit.cmd beispiel liquiditaetsvorschau --fall gehalt-engpass` | `Liquiditaet/*/liquiditaetsvorschau.md` | Der Bericht zeigt den Engpass in Woche 4. Bei 23.690 Euro Fehlbetrag und 15.000 Euro Rahmen bleiben 8.690 Euro offen. |
| Controlling-Monatsbericht | `.\AgentKit.cmd beispiel controlling-monatsbericht --fall oktober` | `monatsbericht.md` | Im Oktober 2026 wird die Abweichung auf Konto 7650 mit der Messe erklärt. Die Fundstelle im Export nachlesen. |
| LinkedIn-Post | `.\AgentKit.cmd beispiel linkedin-post --fall pilotkunde` | `post.md` | Der Entwurf nennt einen halben Tag für den Bericht. Zitate und Prozentangaben müssen durch `fakten.md` gedeckt sein. |
| Recherche-Brief | `.\AgentKit.cmd beispiel recherche-brief --fall ki-verordnung` | `brief.md` | Artikel 50, Quellen und eine Empfehlung sind enthalten. Öffnen Sie die verlinkte Primärquelle und prüfen Sie die Aussage und den Stand. |
| Coding-Agent | `.\AgentKit.cmd beispiel coding-agent --fall leere-liste` | `modul.py` und `test_modul.py` | Der Chat erstellt nur einen Entwurf. Die Testdatei soll `mittel([]) == 0` und `mittel([2, 4]) == 3` absichern. |

## Einen Patch mit Testnachweis erhalten

Für das vollständige Coding-Beispiel den [Testshop](CODING-AGENT.md#beispiel) anlegen. Der Befehl `code` prüft die Ausgangsversion und den Änderungsvorschlag getrennt im Container. Erst das Protokoll und den Patch prüfen, dann über eine Übernahme entscheiden.

## Wenn etwas fehlt

`.\AgentKit.cmd selbsttest` prüft die Einrichtung ohne kostenpflichtigen Modellaufruf. Stimmen Ordner und Freigabe überein? Ist die richtige Rolle aktiviert und der gewünschte Modellzugang verfügbar? Bei fehlenden Ergebnissen oder widersprüchlichen Zahlen den Vorgang anhalten und die Eingabedateien und Rückfragen prüfen. Das Beispiel löst keine Buchung, Zahlung oder Veröffentlichung aus.

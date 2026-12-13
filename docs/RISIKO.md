# Eingangsrechnungen, Aufträge und Ausgangsrechnungen prüfen

Die beiden Agenten prüfen österreichische B2B-Fälle. Für wiederkehrende Arbeit kann das Rechnungssystem die lokale Prüfung nach Eingang einer XML-Datei, vor Auftragsannahme oder vor der Fakturierung aufrufen. Das Ergebnis ist JSON. Dafür werden weder OpenWorker noch ein Sprachmodell benötigt. Die beiden OpenWorker-Rollen erläutern die Befunde zusätzlich in `pruefbericht.md`, wenn ein Mensch sie beauftragt. Bei Cloud-Modellen nur freigegebene Daten verwenden.

## Im Windows-Paket ausprobieren

Im entpackten AgentKit-Ordner nach `.\AgentKit.cmd installieren` in PowerShell ausführen. Im Quellordner `python -m agentkit` und `tests\fixtures\risiko` statt des Starters und `muster` verwenden.

```powershell
.\AgentKit.cmd risiko eingang --ordner "$PWD\muster" --datei "$PWD\muster\eingang.xml"
.\AgentKit.cmd risiko auftrag --ordner "$PWD\muster" --datei "$PWD\muster\auftrag.json"
.\AgentKit.cmd risiko auftrag --ordner "$PWD\muster" --datei "$PWD\muster\ausgangsrechnung.json"
```

| Beispiel | Erwartetes Ergebnis ohne externe Dienste |
|---|---|
| XML-Eingang | 500 Euro netto plus 100 Euro Steuer. Der Vergleichsbestand fehlt. Die Registerprüfung ist offen. |
| Auftrag | 2.500 Euro offen, davon 900 Euro strittig und 1.600 Euro überfällig. Mit der Anfrage wären es 4.300 Euro bei 4.000 Euro Rahmen. Interne Sperre zur Klärung. |
| Ausgangsrechnung | 1.100 Euro offen und 600 Euro Anfrage. 2.300 Euro Restspielraum. Die Registerprüfung ist offen. |

**Auswertung**  Exitcode 0 mit `zur_pruefung` bedeutet Vorlage zur menschlichen Prüfung. 2 mit `offen` bedeutet fehlende Auskunft oder Klärungsbedarf. 3 mit `gesperrt` ist ein interner Eskalationshinweis. Bei jedem anderen Ergebnis, fehlendem JSON oder unpassendem Eingabehash den Vorgang manuell prüfen. Auch ein Aufruffehler kann Code 2 liefern. Nie ausschließlich nach dem Exitcode entscheiden. Keiner dieser Zustände autorisiert Zahlung, Buchung, Auftragsannahme oder Ablehnung. Fristen der Rechnungslegung bleiben unberührt.

## Daten aus dem eigenen System

- Nur ein zugriffsgeschützter Ordner je Mandant. Die Übergabe erfolgt nach vollständigem Schreiben, während der Prüfung schreibgeschützt. Die Agenten holen keine Dokumente aus einem Postfach. Der Betreiber verbindet sein Quellsystem über den CLI-Aufruf oder OpenWorker. Eine direkte ERP-Anbindung ist kundenspezifisch.
- Für den Rechnungseingang neben der XML-Datei `lieferant.json` nach Muster ablegen. `kunde` bezeichnet die eigene Firma. `bisher.json` enthält als Liste normalisierte Vorbelege aus `erechnung_lesen` mit Rechnungsnummer, Datum, Kunde, Lieferant und Summen. `[]` bedeutet nachweislich leer. Eine fehlende Datei bedeutet unbekannt. Das Quellsystem muss den Bestand fortschreiben. Änderungen an Zahlungsdaten über eine unabhängig bekannte Telefonnummer klären.
- Unterstützt wird die Vorprüfung strukturierter Rechnungen in EUR. Geprüft werden verfügbare Merkmale, Beträge, Steuergruppen und der Abgleich mit den übergebenen Stammdaten. Bei abweichenden Steuerfällen fachlich prüfen. Die Software belegt keine Identität des Kontoinhabers, Lieferung, Einigung über die elektronische Übermittlung oder Echtheit der Herkunft. Referenzen sind [` 11 UStG](https://ris.bka.gv.at/Dokumente/Bundesnormen/NOR40273699/NOR40273699.html) und [USP zur E-Rechnung](https://www.usp.gv.at/themen/steuern-finanzen/umsatzsteuer-ueberblick/weitere-informationen-zur-umsatzsteuer/vorsteuerabzug-und-rechnung/e-rechnung.html).
- Für Aufträge eine vollständige, abgestimmte JSON-Datei je Firma und Stichtag nach Muster übergeben. Erlaubt sind GmbH, AG, FlexCo und FlexKapG. Keine Privatpersonen. `vorgang` identifiziert den noch nicht verbuchten zusätzlichen Betrag eindeutig. Vorherige Teilrechnungen, Gutschriften, weitere Aufträge und geänderte Fälligkeiten müssen in der Quelldatenaufbereitung berücksichtigt werden. Strittige Posten zählen zum Gesamtrisiko und werden getrennt von unstrittigen Überfälligkeiten ausgewiesen. Es gibt keine Ausfallprognose.

## Externe Auskünfte aktivieren

Die Voreinstellung ist offline. Die mitgelieferten Beispiele dürfen nie gegen echte Register geprüft werden. Der verantwortliche Betreiber stellt nach fachlicher Zuordnung von Firma, UID und Firmenbuchnummer einen geschützten Partnerstamm bereit. Nur ein vertrauenswürdiger lokaler Prozess erhält die nötigen Umgebungsvariablen. Keine Zugangsdaten in der Arbeitsfläche, im Modellkontext, im Bericht oder in Git speichern.

`AGENTKIT_PARTNERDATEI` verweist auf eine JSON-Datei außerhalb des Arbeitsordners. Das Schema unten enthält ausschließlich Platzhalter. `ordner` muss dem aufgelösten absoluten Pfad entsprechen. Jeder Partner muss dem vorgelegten Firmenstamm eindeutig zugeordnet sein. Die Eingangsdaten in `lieferant.json` bzw. der Auftragsdatei um die gleichlautenden Identitätsfelder ergänzen. Auch der Kreditrahmen des Auftrags muss dem Wert im Stamm entsprechen.

```json
{
  "mandant": "MANDANT",
  "ordner": "C:\\Pruefung\\MANDANT",
  "partner": [{
    "name": "FIRMENNAME",
    "rechtsform": "GmbH",
    "firmenbuchnummer": "FN MIT PRUEFBUCHSTABE",
    "uid": "BESTAETIGTE UID",
    "iban": "VERIFIZIERTE IBAN",
    "kunde": {"name": "EIGENE FIRMA", "uid": "EIGENE UID"},
    "kreditrahmen": "4000.00"
  }]
}
```

1. **UID**  Die lokale Prüfziffer sagt nichts über die aktuelle steuerliche Registrierung aus. Der optionale [FinanzOnline-Webservice](https://www.bmf.gv.at/dam/jcr%3Ae6acfe5b-f4a5-44f6-8a57-28256efdb850/BMF_UID_Abfrage_Webservice_2.pdf) verwendet Stufe 2 für österreichische UIDs und vergleicht den Firmennamen. Nur nach Freischaltung `AGENTKIT_FON_AKTIV=1` setzen. Zusätzlich `AGENTKIT_FON_TID`, `AGENTKIT_FON_BENID`, `AGENTKIT_FON_PIN`, `AGENTKIT_FON_HERSTELLERID` und `AGENTKIT_FON_UID` aus einem geschützten Geheimnisspeicher bereitstellen. Rückmeldungen der Databox getrennt sichern. Die Abrufgrenzen des BMF beachten. Wiederholungen je UID bereits im Quellsystem zusammenführen.
2. **Insolvenzdatei**  [BMJ-Informationsweiterverwendung](https://www.bmj.gv.at/service/weiterverwendung-von-informationen.html) gesondert beantragen. Vor Aktivierung den vertraglichen Endpunkt, Authentifizierung, Feldformate, Vollständigkeit und Bedeutung einer leeren Antwort mit dem Anbieter abnehmen. Erst dann `AGENTKIT_IWG_AKTIV=1`, `AGENTKIT_IWG_USER` und `AGENTKIT_IWG_PASSWORD` bereitstellen. Die Zuordnung erfolgt nach Firmenbuchnummer. Nur heutige Anfragen werden live abgefragt. Ein Treffer verlangt Einsicht in die Veröffentlichung. Er beweist kein aktuell offenes Konkursverfahren. Ein fehlender Treffer beweist keine Zahlungsfähigkeit.

Die automatisierten Tests verwenden simulierte Behördenantworten. Zugang, Berechtigungen und tatsächliche Antworten beider Behörden sind für jeden Betrieb vor Nutzung zu prüfen. Bei fehlender Verbindung, fehlenden Rechten oder unklaren Antworten bleibt die Auskunft offen. Die Eingaben und die Ergebnisse sind vom Betreiber nach dem eigenen Berechtigungskonzept aufzubewahren.

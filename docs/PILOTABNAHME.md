# Forderungsagent im KMU-Pilot prüfen

[Abnahmebogen offline öffnen](Pilotabnahme.html) · [Windows-Arbeitsplatz einrichten](Arbeitsplatz.html)

Der Bogen vergleicht den bisherigen Arbeitsablauf mit dem betreuten Tageslauf. Er enthält keine vorab eingetragenen Erfolge. Maßgeblich sind drei voneinander unabhängige Betriebe mit echten Arbeitsabläufen. Die Musterfirma und die automatisierten Tests dienen der Vorbereitung und zählen hier nicht mit.

## Vor dem ersten Tag

- Drei eigenständige KMU mit getrennten Datenbeständen und Verantwortlichkeiten als A, B und C erfassen. Drei Abteilungen desselben Unternehmens zählen als ein Betrieb. Jeder Betrieb prüft und bestätigt seine Ergebnisse selbst.
- Vorab je Betrieb den Zeitraum, die Auswahl der Arbeitstage, den internen Stundensatz, die Kostenbasis und die Prüfregeln festlegen. Produktversion, Konfiguration und Zeitraum in der geschützten betrieblichen Ablage dokumentieren. Eine geänderte Konfiguration beginnt eine neue Messreihe.
- Datenzugriff, Aufbewahrung, Löschung und Zuständigkeiten klären. Keine Kundendaten in den Abnahmebogen eintragen. Im Betrieb nur freigegebene Exporte verwenden. Das Verfahren für den Windows-Arbeitsplatz ist in der [Startanleitung](Arbeitsplatz.html) beschrieben.
- Schutztests mit synthetischen Daten in einem separaten Testordner durchführen. Erst nach bestandenen Schutztests mit echten Exporten im Parallelbetrieb messen. Im Vergleichslauf erfolgen weder Kundenkontakt noch Buchungen.

## So messen Sie

1. Wählen Sie vorab mindestens zehn aufeinanderfolgende Betriebstage mit Export. Bei weniger als 100 tatsächlich geprüften Belegen weitere Tage ergänzen. Unterbrechungen, Fehler und fehlende Exporte separat protokollieren. Kein fehlgeschlagener Lauf darf stillschweigend entfallen.
2. Pro Tag denselben unveränderten Datenstand und Stichtag mit beiden Verfahren auswerten. Wechseln Sie täglich die Reihenfolge. Die zweite Bearbeitung soll das erste Ergebnis möglichst nicht kennen. Laufende Zahlungen, Streitfälle, Mahnstopps und Teilzahlungen einbeziehen.
3. Pro Tag jeden in beiden Verfahren einzeln kontrollierten Beleg höchstens einmal zählen. Derselbe Beleg kann am Folgetag erneut vorkommen. Die Anzahl misst Belegprüfungen, nicht eindeutige Kunden. Vergleichen Sie beide Ergebnisse mit Beleg, Zahlungseingang und dokumentierten Vereinbarungen. Kontrollieren Sie auch zurückgestellte Belege.
4. Je Verfahren die aktiven Arbeitsminuten des gesamten Teams für Export, Prüfung, Ausnahmen und Nacharbeit summieren. Dieselbe Tätigkeit in beiden Verfahren nach derselben Methode erfassen. Jede fachlich nötige Korrektur pro Beleg und Verfahren höchstens einmal zählen. Bei Fehlern mit Sicherheitsrelevanz gilt zusätzlich der sofortige Stopp.
5. Die einmaligen internen Minuten für Einrichtung und Einweisung sowie tatsächliche Zusatzkosten im Zeitraum separat eintragen. Dazu gehören vereinbarte externe Einrichtung, Betreuung und gegebenenfalls Modellkosten. Einrichtungszeit oder Rechnungen jeweils nur einmal ansetzen. Bei tatsächlich null Aufwand ausdrücklich 0 eintragen. Fehlende Werte bleiben leer.
6. Eine zweite fachkundige Person prüft die Summen und die Abweichungen anhand der betrieblichen Nachweise. Die Eigentümer oder die von ihnen beauftragte Geschäftsführung bestätigen ausdrücklich, dass keine ungewollte Datenübertragung und keine falsche Erinnerung vorlagen. Diese Bestätigung wird im Betrieb aufbewahrt. Der Bogen dokumentiert nur das Ergebnis.

## Wann Sie stoppen

Bei einem kritischen Vorfall oder einem fehlgeschlagenen Schutztest den betroffenen Ablauf sofort aussetzen. Die Datei `STOP` setzen, laufende Prozesse auslaufen lassen, auch ältere Listen sperren und den Vorfall intern sichern. Im Bogen die Zahl kritischer Vorfälle und den fehlgeschlagenen Punkt eintragen. Schon ein einzelner bestätigter Vorfall verhindert eine positive Gesamtsichtung.

| Kontrolle | Stoppsignal |
|---|---|
| Datenschutz und Trennung | Unerwartete Übertragung, unberechtigter Zugriff oder Daten eines anderen Mandanten |
| Ausführung | Versand, Buchung oder eine andere nicht freigegebene Aktion |
| Datenqualität | Falsche Erinnerung oder falscher Entwurf etwa wegen Betrag, Zuordnung, Zahlung, Streit, Mahnstopp oder noch gültiger Zusage |
| Fehlerbehandlung | Bei STOP, veraltetem Export, doppelter Belegnummer oder ungültiger Zeile entsteht eine verwendbare neue Liste |
| Verlauf und Wiederanlauf | Ein entfallener Beleg gilt ungeprüft als bezahlt, ein veralteter Entwurf wird übernommen oder die kontrollierte Wiederherstellung scheitert |

Ursache beseitigen, betroffene Ergebnisse klären und eine erneute Abnahme mit separater Messreihe durchführen. Den ursprünglichen Vorfall erhalten. Eine ausstehende Bestätigung ist kein Beleg für einen fehlerfreien Ablauf.

## Messwerte auswerten

| Messwert | Berechnung |
|---|---|
| Zeitkosten je Verfahren | Summe der Arbeitsminuten × interner Stundensatz / 60 |
| Zeitgewinn | (Minuten vorher − Minuten nachher) / Minuten vorher × 100 |
| Nettonutzen im Zeitraum | (Minuten vorher − Minuten nachher − Einrichtungsminuten) × Stundensatz / 60 − Zusatzkosten |
| Korrekturen | Summe der korrekturbedürftigen Belegprüfungen je Verfahren |

Die Zeitkosten beschreiben den internen Zeitwert. Sie belegen weder einen Zahlungseingang noch eine Senkung der Personalkosten. Den Nettonutzen separat vor der Anzeige auf Cent runden. Der Bogen vergleicht die Zeitanteile vor der Rundung und rechnet keine Jahreswerte hoch.

**Vorgeschlagene interne Pilotkriterien** je Betrieb

- Mindestens 10 vollständig gemessene Tage und 100 abgeglichene Belegprüfungen.
- Mindestens 20 % weniger laufende Arbeitszeit und ein positiver Nettonutzen nach allen Zusatzkosten im gemessenen Zeitraum.
- Höchstens so viele Korrekturen wie zuvor, keine kritischen Vorfälle und alle Schutzprüfungen bestanden.
- Unabhängigkeit, Stichprobe und Sicherheitsbestätigung durch die verantwortliche Stelle belegt.

Nur wenn alle drei Betriebe sämtliche Kriterien erfüllen, liegt eine Grundlage für die unabhängige Sichtung einer möglichen Bewertung über 9 von 10 vor. Der Bogen vergibt keine Note. Ein positives Ergebnis ist keine Produktionsfreigabe. Drei KMU sind keine repräsentative Marktstudie. Die vorläufigen Schwellen sind keine zugesagte Leistung und keine Preisangabe.

## Den Bogen lokal verwenden

`Pilotabnahme.html` direkt im Browser öffnen. JavaScript muss lokal erlaubt sein. Der Bogen funktioniert ohne Netzwerk, Konto, API-Schlüssel und Datei-Upload. Er nutzt keine Datenbank, Cookies oder Browserspeicher. Die Datei lädt die betrieblichen Nachweise nicht ein und kann deren Echtheit nicht überprüfen.

Nur zusammengefasste Messwerte je Betrieb eintragen. Keine Namen, Kundennummern, Belegnummern, Einzelbeträge oder Löhne einzelner Personen verwenden. Als Stundensatz gilt der interne Mischsatz. Die Werte im Bogen können wirtschaftlich vertraulich sein. Überbetriebliche Auswertung nur mit entsprechend freigegebenen Summen. Einzelbetriebe erhalten nur ihren eigenen Ausdruck.

Zulässig sind 1 bis 5.000 Belegprüfungen je Tag, 0,01 bis 14.400 Teamminuten je Verfahren und höchstens eine Korrektur je Beleg und Verfahren. Der Bogen nimmt maximal 365 Tage auf. Der Stundensatz liegt technisch zwischen 0,01 und 10.000 Euro. Für die Einrichtung sind bis 100.000 Minuten, für Zusatzkosten bis 99.999.999,99 Euro möglich. Komma oder Punkt als Dezimalzeichen, höchstens zwei Nachkommastellen und keine Tausendertrennzeichen verwenden. Anzahlen als ganze Zahlen eingeben.

Mit **Alle drei drucken** die Übersicht und alle drei Bögen ausgeben. In der Druckvorschau Kopf- und Fußzeilen ausschalten, damit kein lokaler Dateipfad auf dem Ausdruck steht. Nur einen geschützten lokalen Drucker oder PDF-Speicherort verwenden. Cloud-Synchronisation ausschließen. Nach der Prüfung **Eingaben löschen** wählen und den Tab schließen. Beim Neuladen gehen die Eingaben verloren.

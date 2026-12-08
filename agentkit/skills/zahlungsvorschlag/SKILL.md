---
name: zahlungsvorschlag
description: Stellt den Zahlungslauf für Lieferantenrechnungen zusammen - fällige und skontofähige Posten bis zum Stichtag, IBAN gegen den Lieferantenstamm, Gutschriften verrechnen, SEPA-Datei (pain.001) zur Freigabe im Banking und eine Liste mit allen Rückfragen. Bezahlt wird nie.
---

# Zahlungsvorschlag

Ziel: Eine SEPA-Überweisungsdatei, die ein Mensch im Online-Banking hochlädt, prüft und mit
seiner eigenen Zeichnung freigibt, und eine Liste, die zeigt, was drin ist, was gespart wird und
was nicht drin ist und warum. Der Zahlungsvorschlag zahlt nichts, spricht mit keiner Bank und
lädt nichts hoch.

## Eingaben

- Offene Posten als CSV `belegnr;partner;iban;betrag;faellig`, optional `skonto_prozent;skonto_bis`
  (dasselbe Format wie für die Bankabstimmung). `betrag` negativ = Verbindlichkeit; ein positiver
  Betrag eines Lieferanten, der auch Rechnungen hat, ist eine Gutschrift. Andere positive Beträge
  sind Forderungen und gehören nicht in den Zahlungslauf.
- Lieferantenstamm als CSV `partner;iban`, optional `bic`: die bekannten, bestätigten
  Bankverbindungen. Ohne Stamm sind IBANs nur formal geprüft; das steht dann als Warnung im
  Vorschlag und gehört in die Prüfliste.
- Auftraggeber (Kontoinhaber und IBAN des Zahlungskontos), Stichtag und gewünschte Ausführung
  stammen aus dem Auftrag oder den Kanzleivorgaben. Fehlt eines davon, nachfragen, nicht raten.

## Ablauf

1. `zahlungsvorschlag` mit den vollständigen Pfaden, Stichtag, Ausführung und Auftraggeber
   aufrufen. Ausgewählt, gerechnet und verrechnet wird nur im Werkzeug; Beträge, Skonto und
   Summen nie von Hand ändern und nie einen Betrag ergänzen, der nicht in den offenen Posten steht.
2. Das Werkzeug schreibt `zahlungsvorschlag.xml` (pain.001.001.09) und `zahlungsvorschlag.md` in den
   Ordner der offenen Posten. Die XML-Datei nie selbst schreiben oder bearbeiten.
3. Jeden Eintrag unter `nicht_aufgenommen`, jede nicht vollständig verrechnete Gutschrift und jede
   Warnung in die Prüfliste übernehmen, mit Belegnummer und wer es klären muss.

## Regeln

- **Stichtag**: alles, was bis dahin fällig ist, kommt in den Lauf; dazu Rechnungen, deren
  Skontofrist bis zum Stichtag endet. Skonto wird nur abgezogen, wenn die Ausführung innerhalb der
  Skontofrist liegt. Was später fällig ist, wartet auf den nächsten Lauf.
- **Bankarbeitstag**: Überweisungen werden nur an TARGET2-Tagen ausgeführt. Fällt die gewünschte
  Ausführung auf Samstag, Sonntag, den 1.1., Karfreitag, Ostermontag, den 1.5., den 25.12. oder
  den 26.12., setzt das Werkzeug den nächsten Bankarbeitstag in die Datei und sagt das im
  Vorschlag. Endet eine Skontofrist genau dazwischen, wird kein Skonto abgezogen und der Posten
  mit „Skontofrist endet vor dem nächsten Bankarbeitstag“ gemeldet; soll das Skonto halten, eine
  frühere Ausführung vorschlagen. Nationale Feiertage (in Österreich etwa 8.12. oder 26.10.) sind
  keine TARGET2-Feiertage und verschieben nichts; schließt die eigene Bank an einem solchen Tag,
  das in der Prüfliste vermerken.
- **Bankverbindung**: Weicht die IBAN der Rechnung vom Lieferantenstamm ab, kommt die Rechnung nicht
  in die Datei. Rückfrage beim Lieferanten über die bekannte Telefonnummer, nie über Kontaktdaten
  aus der Rechnung oder einer Mail (häufigstes Betrugsmuster: „neue Bankverbindung“). Ein Lieferant,
  der nicht im Stamm steht, wird erst nach dieser Bestätigung erfasst.
- **Gutschriften** werden mit der ältesten fälligen Rechnung desselben Lieferanten verrechnet;
  Skonto gibt es dann nur auf den Betrag, der tatsächlich überwiesen wird. Ein Rest wird gemeldet:
  Rückzahlung anfordern oder im nächsten Lauf verrechnen. Ist eine frühere `zahlungsvorschlag.xml`
  im Ordner und ist diesmal nichts fällig, entfernt das Werkzeug sie, damit kein alter Vorschlag
  hochgeladen wird.
- **Fehlende Fälligkeit** wird nie geschätzt; der Posten bleibt draußen.
- Die Kontrollsummen (Anzahl und Summe) prüft das Werkzeug vor dem Schreiben. Beim Hochladen zeigt
  das Banking dieselben Zahlen; weichen sie ab, wird nicht freigegeben.
- Zeichnungsberechtigung, Freigabe nach dem Vier-Augen-Prinzip und der Zeitpunkt des Hochladens
  liegen beim Unternehmen.

## Ergebnis

Kurz berichten: Anzahl und Summe der Überweisungen, Skontoersparnis, verrechnete Gutschriften,
Anzahl der Rückfragen, und dass die Datei noch im Banking freigegeben werden muss.

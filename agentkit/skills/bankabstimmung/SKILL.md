---
name: bankabstimmung
description: Gleicht den Kontoauszug mit offenen Posten und Buchungsvorschlägen ab - Zuordnung in vier Stufen mit Begründung, Skonto, Teil- und Überzahlung, Sammelzahlung, mehrdeutige Fälle als Rückfrage und die Einordnung jeder offenen Differenz.
---

# Bankabstimmung

Ziel: Zu jeder Bankbewegung ist klar, zu welchem Beleg sie gehört, und jede Differenz zwischen
Bank und Buchhaltung hat eine Kategorie und einen Verantwortlichen. Die Abstimmung ist ein
Vorschlag für die Kanzlei; freigegeben und gebucht wird nur von einem Menschen.

## Ablauf

1. Kontoauszug (camt.053) und offene Posten (CSV der Kanzlei oder Ausgangs- und
   Eingangsrechnungen aus `buchungen.csv`) zum selben Stichtag nehmen.
2. `bank_abgleichen` mit beiden Pfaden und `ausgabe` = abstimmung.md im Arbeitsordner aufrufen.
   Zugeordnet wird nur im Werkzeug; Beträge, Summen und Kandidaten nie von Hand ändern.
3. Saldenprüfung des Auszugs ansehen: stimmt sie nicht, ist die Abstimmung nicht abschließbar
   und das ist die erste Rückfrage an die Bank.
4. Jede Bewegung ohne Posten und jeden mehrdeutigen Fall nach den Kategorien unten einordnen und
   in die Prüfliste übernehmen.

## Stufen der Zuordnung

1. Referenz: Belegnummer im Verwendungszweck oder in der Zahlungsreferenz. Stärkster Beleg; der
   Betrag darf abweichen, die Abweichung wird kategorisiert.
2. IBAN der Gegenpartei und exakter Betrag.
3. Exakter Betrag und ähnlicher Name.
4. Sammelzahlung: genau die Summe von zwei bis fünf offenen Posten desselben Partners.

Kategorien bei Abweichung: **Skonto** (bis 3 % unter dem Rechnungsbetrag; prüfen, ob die
Zahlungsbedingungen Skonto vorsehen und die Frist eingehalten ist), **Teilzahlung** (Rest bleibt
offen), **Überzahlung** (Guthaben des Kunden oder Fehlüberweisung klären).

Skonto mindert das Entgelt: Kundenskonto ist eine Erlösschmälerung mit Berichtigung der
Umsatzsteuer, Lieferantenskonto mindert den Aufwand und die Vorsteuer (§ 16 UStG), jeweils mit dem
Steuersatz der Rechnung. Gewährtes und erhaltenes Skonto stehen in der Abstimmung getrennt und
werden nie miteinander verrechnet.

**Mehrdeutig heißt Rückfrage.** Passen zwei Posten gleich gut, wird nicht geraten, auch nicht
"der ältere zuerst". Die Kandidaten kommen mit Betrag und Partner in die Prüfliste.

## Differenzen einordnen

- **Zeitliche Differenz**: Zahlung gebucht, Bank noch nicht (oder umgekehrt), klärt sich
  binnen weniger Bankarbeitstage. Keine Buchung, nur beobachten.
- **Buchung fehlt**: Spesen, Zinsen, Kontoführung, Lastschriften, Rückbuchungen ohne Beleg.
  Bankbeleg anfordern und Buchungsvorschlag (z. B. Spesen des Geldverkehrs) machen.
- **Klärung nötig**: unbekannte Gegenpartei, mehrdeutige Zuordnung, Überzahlung, doppelt
  bezahlte Rechnung, Zahlung in falscher Richtung. Wer klärt (Mandant, Bank, Kanzlei) dazuschreiben.

## Alter offener Posten

| Alter | Status | Schritt |
|---|---|---|
| bis 30 Tage | laufend | beobachten |
| 31–60 Tage | überfällig | beim Mandanten nachfragen |
| 61–90 Tage | stark überfällig | Mahnung oder Klärung dokumentieren |
| über 90 Tage | alt | Wertberichtigung oder Ausbuchung mit der Kanzlei besprechen |

Die Grenzen sind Beispiele; gelten in der Kanzlei andere Grenzen, gehen diese vor.

## Gute Praxis

- Eine Differenz ohne Erklärung ist kein Abschluss: offen lassen und benennen.
- Jede Abstimmung nennt Stichtag, Ersteller, Datum und wer sie prüft.
- Posten nicht Monat für Monat unverändert weitertragen; was wiederkehrt (z. B. immer dieselben
  Spesen ohne Beleg), ist ein Prozessfehler und gehört als Hinweis in die Prüfliste.
- Wer abstimmt, gibt keine Zahlungen frei und bucht nicht selbst in BMD.

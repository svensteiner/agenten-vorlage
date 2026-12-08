---
name: bookkeeping-review
description: Prüft österreichische Buchungsvorschläge vor der Übergabe auf Belegkette, Periode, Kontierung, Steuer, Summen, Dubletten und Abgrenzungen, mit Prüfliste und typischen Buchungsfehlern.
metadata:
  version: "0.2.0"
---

# Buchungen prüfen

Jede Buchung braucht sieben Angaben, sonst ist sie nicht übergabefähig:
1. Buchungstext: was gebucht wird und warum, konkret (Lieferant + Leistung).
2. Rechenweg: wie der Betrag entsteht (Beleg, Formel, Aufstellung).
3. Beleg: Belegnummer, Rechnung, Vertrag oder Lohnkonto, auf das sich die Buchung stützt.
4. Periode: Monat bzw. Wirtschaftsjahr, in das die Buchung gehört.
5. Ersteller und Datum des Vorschlags.
6. Freigabe: wer prüft und einliest (die Kanzlei, nie du selbst).
7. Auflösung: ob eine Abgrenzung im Folgemonat aufgelöst wird, und wann.

## Prüfliste

- Soll = Haben; Brutto, Steuer und Steuersatz passen zueinander (`bmd_import_pruefen` rechnet nach).
- Periode stimmt und ist nicht schon abgeschlossen; Leistungsdatum und Rechnungsdatum beachten.
- Konto und Gegenkonto existieren im Kontenplan der Kanzlei und passen zum Geschäftsfall.
- Steuercode und Buchungssymbol stammen aus der Kanzleivorgabe, nicht aus einem ähnlichen Fall.
- Kostenstelle oder Projekt, falls die Kanzlei sie verlangt.
- Gleiche Behandlung wie in den Vormonaten; eine Abweichung begründen.
- Keine Dublette: gleiche Belegnummer, oder gleicher Lieferant, Betrag und Datum binnen 5 Tagen.
- Bank, Kassa, Debitoren, Kreditoren und USt-Konten gegen gelieferte Summen abstimmen.
- Auffällige, große oder glatte Beträge erklärt.

## Häufige Fehler

- Soll und Haben vertauscht, falsches Vorzeichen, ähnliche Kontonummer verwechselt.
- Falsche Periode: Erträge erst bei erbrachter Leistung, Verluste und Risiken schon bei
  Kenntnis (Realisations- und Imparitätsprinzip, § 201 Abs 2 Z 4 UGB).
- Doppelt erfasst: dieselbe Rechnung per Mail und über den Kontoauszug.
- Abgrenzung nicht aufgelöst oder veraltet weitergeführt; Schätzung ohne Grundlage.
- Fremdwährung mit falschem Kurs oder Stichtag.
- Aktivierungspflichtiges als Aufwand gebucht oder umgekehrt.
- Lohnnebenkosten vergessen: Dienstgeberbeitrag (DB), Zuschlag zum DB (DZ), Kommunalsteuer
  (KommSt) und Sozialversicherung (ÖGK) gehören zur Lohnbuchung des Monats.
- Private oder gemischte Aufwendungen, Reverse Charge und Auslandsfälle ohne Kennzeichen.

Ein plausibler Buchungssatz ist kein Nachweis der steuerlichen Zulässigkeit: Rechtsfragen als
offene Steuerfrage in die Prüfliste, vom Steuerberater klären lassen. Nichts wird verbucht.

Nach dem Skill journal-entry-prep aus anthropics/knowledge-work-plugins (Apache-2.0), übersetzt,
gekürzt und an UGB und österreichische Lohnabgaben angepasst; siehe UPSTREAM.json.

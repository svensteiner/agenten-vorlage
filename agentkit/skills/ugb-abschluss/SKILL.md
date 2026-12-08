---
name: ugb-abschluss
description: Monats- oder Jahresabschluss nach österreichischem UGB aus einer Saldenliste aufbauen oder prüfen - Bilanz nach § 224, GuV nach § 231, Abstimmungen und offene Punkte.
metadata:
  version: "0.1.0"
---

# UGB-Abschluss

Für Aufgaben, die über eine einzelne Buchung hinausgehen: Saldenliste zu Bilanz und GuV,
Prüfung eines Abschlussentwurfs, Abschlussfragen (Rückstellung, Abgrenzung, Bewertung).

## Eingang

Saldenliste oder Kontenliste mit Salden, Entwurf von Bilanz/GuV, Belege oder Sachverhalt mit
Stichtag. Fehlt etwas für den fertigen Abschluss, benenne es und arbeite als Entwurf weiter.

## Ablauf

1. Stichtag bzw. Periode und Rechtsform festhalten (Kapitalgesellschaft, Personengesellschaft,
   Einzelunternehmen); Rechnungslegungspflicht nach § 189 UGB nur aus belegten Zahlen ableiten.
2. Konten über `ekr-kontenrahmen` den Posten zuordnen; Zuordnung und Unsicherheiten getrennt zeigen.
3. Bilanz nach § 224 UGB gliedern: Aktiva A Anlagevermögen, B Umlaufvermögen,
   C Rechnungsabgrenzungsposten, D aktive latente Steuern; Passiva A Eigenkapital,
   B Rückstellungen, C Verbindlichkeiten, D Rechnungsabgrenzungsposten.
4. GuV nach § 231 UGB, Gesamtkostenverfahren (Abs. 2) oder Umsatzkostenverfahren (Abs. 3) -
   das Verfahren des Mandanten beibehalten. Zwischensummen: Betriebserfolg, Finanzerfolg,
   Ergebnis vor Steuern, Ergebnis nach Steuern, Jahresüberschuss/-fehlbetrag.
5. Abstimmungen ausdrücklich zeigen: Summe Aktiva = Summe Passiva; GuV-Zwischensummen
   nachgerechnet; Jahresergebnis der GuV = Veränderung im Eigenkapital (ohne Einlagen/Entnahmen).
6. Offene Punkte getrennt von fertigen Zuordnungen ausweisen.

## Abschlussfragen

- Grundsätze § 201 UGB: Vorsicht, Realisationsprinzip, Imparität, Einzelbewertung, Stetigkeit.
- Rückstellungen § 198 Abs. 8 UGB: für ungewisse Verbindlichkeiten und drohende Verluste aus
  schwebenden Geschäften verpflichtend; Bewertung nach § 211 UGB mit dem bestmöglich
  geschätzten Erfüllungsbetrag. Schätzung und Grundlage offenlegen.
- Abschreibung Anlagevermögen §§ 203, 204 UGB; Umlaufvermögen § 207 UGB (strenges Niederstwertprinzip).
- Aufbewahrung § 212 UGB; Offenlegung beim Firmenbuch § 277 UGB.

Größenklassen (§ 221 UGB), Fristen und Schwellenwerte ändern sich: nie aus dem Gedächtnis
nennen, sondern mit Fassung und Abrufdatum im RIS (ris.bka.gv.at) belegen oder als offen markieren.

## Grenzen

- Keine Salden, Kontonummern oder Abschlussbuchungen erfinden.
- UGB-Darstellung getrennt halten von Steuerrecht (EStG/KStG) und Umsatzsteuer; Steuerfragen
  als offene Steuerfrage in die Prüfliste, vom Steuerberater klären lassen.
- Hängt eine Zuordnung von Absicht oder Laufzeit ab, die Annahme nennen.
- Ergebnis ist ein Entwurf für Steuerberater oder Bilanzbuchhalter, kein testierter Abschluss.

Aufbau nach dem Muster der HGB-Skills aus kjgarza/marketplace-claude (finanz-pilot, MIT);
Text für das UGB eigenständig geschrieben.

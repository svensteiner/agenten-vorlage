---
name: ekr-kontenrahmen
description: Konten nach dem österreichischen Einheitskontenrahmen (EKR) zuordnen, Gegenkonto finden und Konten den UGB-Posten in Bilanz und GuV zuweisen.
metadata:
  version: "0.1.0"
---

# EKR-Kontenrahmen

Damit Kontierungen auf einem Kontenrahmen beruhen statt auf freien Vermutungen.

## Quelle

Zuerst den Kontenplan des Mandanten im Workspace lesen (BMD-Kontenplan, Saldenliste). Er geht
vor. Ohne Kontenplan `ekr-ugb-zuordnung.md` neben dieser Datei verwenden; sie enthält nur
Klassen und übliche Kontengruppen, keine vollständige Kontenliste.

## Ablauf

1. Geschäftsfall in einem Satz benennen (was, wofür, betrieblich oder privat, Umsatzsteuer).
2. Klasse bestimmen, dann die genaueste passende Gruppe bzw. das Mandantenkonto.
3. Bei mehreren plausiblen Konten die zwei besten nennen und das entscheidende Merkmal
   (Aktivierung oder Aufwand, Laufzeit, Steuersatz, Personalbezug).
4. Kontonummer und Kontobezeichnung immer gemeinsam angeben; bei Abschlussarbeiten auch den
   UGB-Posten aus der Zuordnungstabelle.

## Ausgabe

- Buchung: `Soll 7600 Büromaterial / Haben 2800 Bank`, Steuercode und Betrag getrennt.
- Nachschlagen: `7600 Büromaterial - übliches Konto für Bürobedarf (Klasse 7)`.

Kontonummern ohne Mandantenkontenplan als "übliche EKR-Nummer, im Kontenplan prüfen" markieren.

## Grenzen

- Fehlt das Konto im Kontenplan, sag das und nenne die nächstpassende Klasse.
- Keine Sicherheit vortäuschen, wenn mehrere übliche Zuordnungen bestehen.
- Kontierung ist kein Nachweis der steuerlichen Zulässigkeit; steuerliche Fragen als offene
  Steuerfrage in die Prüfliste, vom Steuerberater klären lassen.

Aufbau nach dem Muster des SKR04-Skills aus kjgarza/marketplace-claude (finanz-pilot, MIT);
Inhalt für den österreichischen EKR eigenständig geschrieben.

---
name: mahnwesen
description: Stellt den Mahnlauf für überfällige Kundenrechnungen zusammen - Mahnstufe je Rechnung, Verzugszinsen nach UGB bzw. ABGB, 40-EUR-Pauschale, gesperrte Posten und Gutschriften als Rückfrage - und schreibt die Mahnschreiben nur als Entwurf. Verschickt wird nie.
---

# Mahnwesen

Ziel: ein Mahnvorschlag, der je Kunde zeigt, welche Rechnungen in welcher Mahnstufe gemahnt
werden, mit exakt gerechneten Verzugszinsen und Pauschale, und Mahnschreiben als Entwurf, die ein
Mensch prüft und selbst versendet. Gerechnet wird nur im Werkzeug.

## Eingaben

- Offene Kundenrechnungen als CSV `belegnr;kunde;betrag;faellig`, optional
  `letzte_mahnstufe;gesperrt;kundentyp` (dasselbe Format wie für die Bankabstimmung; statt `kunde`
  geht `partner`, eine Spalte `iban` wird ignoriert). Negativer Betrag = Gutschrift.
- `kundentyp` je Posten: `unternehmer` oder `verbraucher` (auch `U`/`V`, Groß/Klein egal). So
  geht eine gemischte Kundenliste in einem Lauf. Leer oder ohne Spalte gilt
  `kunde_ist_unternehmer`. Den Typ nie raten: steht er weder in der Liste noch im Auftrag oder in
  den Kanzleivorgaben, nachfragen.
- Stichtag aus dem Auftrag.
- **Basiszinssatz**: immer eine Eingabe, nie geraten und nie aus dem Gedächtnis. Den aktuellen
  Wert auf oenb.at nachsehen (Basiszinssatz der Oesterreichischen Nationalbank). Maßgebend ist
  der Satz am ersten Kalendertag des Halbjahres (1. Jänner bzw. 1. Juli) für das ganze Halbjahr.
  Reichen die Zinszeiträume über mehrere Halbjahre, je Halbjahr angeben:
  `01.01.2030=2,03; 01.07.2030=1,53`. Fehlt ein Halbjahr, bricht das Werkzeug ab; dann
  nachfragen. Steht der Basiszinssatz weder im Auftrag noch in den Kanzleivorgaben: nachfragen.
- Mahnstufen in Tagen über Fälligkeit (Standard `7,14,30`) und ob die Kunden Unternehmer sind
  (Standard ja), aus dem Auftrag oder den Kanzleivorgaben.

## Rechtsgrundlagen (RIS, Fassung geprüft am 08.12.2026)

- § 455 UGB: Der Abschnitt über den Zahlungsverzug gilt für Rechtsgeschäfte zwischen
  Unternehmern sowie zwischen Unternehmern und juristischen Personen des öffentlichen Rechts.
- § 456 UGB (Fassung BGBl. I Nr. 50/2013): gesetzlicher Zinssatz bei Zahlungsverzug
  **9,2 Prozentpunkte über dem Basiszinssatz**; der Basiszinssatz am ersten Kalendertag eines
  Halbjahres gilt für dieses Halbjahr. Ist der Schuldner für die Verzögerung nicht verantwortlich,
  schuldet er nur die Zinsen nach § 1000 Abs. 1 ABGB – das kann nur ein Mensch beurteilen; das
  Werkzeug rechnet immer den Unternehmersatz, solche Fälle gehören in die Prüfliste.
- § 458 UGB (Fassung BGBl. I Nr. 50/2013): **Pauschalbetrag von 40 Euro** als Entschädigung für
  etwaige Betreibungskosten; höhere Betreibungskosten nach § 1333 Abs. 2 ABGB (nicht Teil des
  Werkzeugs).
- § 1333 Abs. 1 ABGB mit § 1000 Abs. 1 ABGB: sonst gesetzliche Zinsen von **4 % pro Jahr**
  („vier vom Hundert auf ein Jahr“), z. B. gegenüber Verbrauchern.
- Vertraglich vereinbarte Verzugszinsen und Mahnspesen kennt das Werkzeug nicht; gibt es solche
  Vereinbarungen, in die Prüfliste.

## Was das Werkzeug rechnet

- **Mahnstufe**: die Stufe, die die Tage über Fälligkeit erreichen, aber nie mehr als eine Stufe
  über `letzte_mahnstufe` (Stufen werden nicht übersprungen). Ist die Stufe schon verschickt oder
  die höchste erreicht, kommt der Posten nicht in den Vorschlag (höchste Stufe: Inkasso oder Klage
  entscheidet die Kanzlei).
- **Verzugszinsen** für jeden Tag nach der Fälligkeit bis einschließlich Stichtag, Tage/365 (auch
  im Schaltjahr; Konvention, mit der Kanzlei abstimmen), je Halbjahr mit dessen Satz, je Rechnung
  kaufmännisch auf Cent gerundet.
- **Pauschale** 40 EUR nur zwischen Unternehmern und nur einmal je Forderung, mit der ersten
  Mahnung (`letzte_mahnstufe` leer oder 0).
- **Nicht aufgenommen**, jeweils mit Grund: Mahnsperre (`gesperrt` = ja), Gutschriften, nicht
  fällige Posten, Posten unter der ersten Mahnstufe, fehlende Fälligkeit (nie geschätzt), fehlender
  Kunde, doppelte Belegnummern, unbekannter `kundentyp` und alle Posten eines Kunden, der in der
  Liste sowohl als Unternehmer als auch als Verbraucher steht (eine leere Zelle zählt dabei als
  `kunde_ist_unternehmer`).
- **Stichtag ohne Bankarbeitstag** (Wochenende oder TARGET2-Feiertag; nationale Feiertage wie der
  8. Dezember zählen nicht): ein Satz im Bericht. Gerechnet wird trotzdem bis einschließlich
  Stichtag. Ob die Kanzlei einen anderen Stichtag will, gehört in die Prüfliste.

## Ablauf

1. `mahnvorschlag` mit dem vollständigen Pfad der offenen Posten, Stichtag, Basiszinssatz,
   Mahnstufen und `kunde_ist_unternehmer` aufrufen. Das Werkzeug schreibt `mahnvorschlag.md` in den
   Ordner der offenen Posten. Beträge, Zinsen, Pauschalen und Summen nie selbst rechnen oder
   ändern und nie einen Betrag ergänzen, der nicht im Ergebnis steht.
2. Je Kunde unter `kunden` ein Mahnschreiben als **Entwurf** in `mahntexte.md`: Ton nach der
   Mahnstufe des Kunden (Stufe 1 freundliche Zahlungserinnerung, Stufe 2 Mahnung, Stufe 3 letzte
   Mahnung mit Hinweis auf weitere Schritte), alle Rechnungen des Kunden mit Betrag, Zinsen und
   Pauschale aus dem Ergebnis und die Gesamtsumme des Kunden. `mahntexte.md` geht an Kunden und
   enthält nur die Schreiben: Posten unter `nicht_aufgenommen` und Kunden ohne Schreiben stehen
   dort nicht, auch nicht als Hinweis, sondern nur in der Prüfliste.
3. In die Prüfliste: jeden Posten unter `nicht_aufgenommen`, der eine Entscheidung braucht
   (Gutschrift, Mahnsperre, höchste Mahnstufe, fehlende Angaben, unklarer Kundentyp), mit
   Belegnummer und wer es klären muss, jede Warnung und einen `stichtag_hinweis`.

## Ergebnis

Kurz berichten: Anzahl Kunden und Rechnungen im Mahnlauf, Gesamtsumme mit Zinsen und
Pauschalen, Anzahl der Rückfragen, und dass nichts verschickt ist.

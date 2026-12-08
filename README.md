# AgentKit: Fachspezialisten für OpenWorker

AgentKit macht aus [OpenWorker](https://github.com/andrewyng/openworker) eine Assistenz für
Buchhaltung und Controlling. Sie legen Ihre Unterlagen in einen Ordner, wählen einen Spezialisten
und schreiben den Auftrag in eigenen Worten. Heraus kommen Buchungsvorschläge, UVA,
Monatsabschluss, Liquiditätsvorschau oder ein Memo. Die Zahlen rechnet das Programm, nicht die KI.

## In drei Schritten loslegen

1. [OpenWorker](https://github.com/andrewyng/openworker) installieren und unter *Einstellungen*
   den Modellschlüssel eintragen (z. B. Anthropic).
2. **`AgentKit-installieren.cmd` doppelklicken.** Oder in PowerShell:

   ```powershell
   irm https://raw.githubusercontent.com/svensteiner/agenten-vorlage/main/installieren.ps1 | iex
   ```

3. In OpenWorker links unter *Coworker* einen Spezialisten wählen, den Ordner mit den Unterlagen
   öffnen und den Auftrag schreiben, z. B. „Buchungsvorschläge für Oktober aus den Belegen“.

Schritt 2 installiert bei Bedarf Python und richtet alle Spezialisten ein, auch wenn OpenWorker
gerade läuft. Zum Schluss zeigt ein Selbsttest, ob alles bereit ist. Für ein Update führen Sie
denselben Schritt noch einmal aus.

**Erst ausprobieren?** `python -m agentkit beispiel` zeigt jeden Spezialisten mit einem Beispielauftrag.
`python -m agentkit beispiel finanzanalyse` legt erfundene Beispielunterlagen in einen neuen Ordner unter
*Dokumente\AgentKit-Beispiele* (auch wenn OneDrive die Dokumente umleitet) und schreibt den passenden Auftrag in `LIESMICH.txt`. Diesen Ordner in
OpenWorker öffnen, den Auftrag einfügen, fertig.

## Die Spezialisten

| Spezialist | Was Sie bekommen |
|---|---|
| BMD-Buchungsvorschlag | `buchungen.csv` für den Import in BMD NTCS (geprüft), Prüfliste mit Rückfragen, auf Wunsch Bankabstimmung mit dem Kontoauszug, Zahlungsvorschlag als SEPA-Datei zur Freigabe im Online-Banking, Mahnvorschlag mit Verzugszinsen und Reisekosten im In- und Ausland (Taggeld, Nächtigungs- und Kilometergeld); zahlt und verschickt nichts |
| UVA-Vorbereitung | alle Kennzahlen der Umsatzsteuervoranmeldung (U 30), Zahllast oder Gutschrift, Fälligkeit und offene Punkte; keine Abgabe über FinanzOnline |
| Monatsabschluss | Buchungsvorschläge für anteilige Sonderzahlungen, Urlaubsrückstellung, Rechnungsabgrenzung und AfA |
| Liquiditätsvorschau | 13 Wochen Liquidität mit tiefstem Stand, Schwankungsband und Risiken |
| Controlling-Monatsbericht | Soll/Ist-Bericht mit erklärten Abweichungen, jede Zahl mit Datei und Zelle belegt |
| Finanzanalyse | Memo zum Jahresabschluss an die Geschäftsführung ([Format](docs/FINANZANALYSE.md)) |
| LinkedIn-Post | Post-Entwurf auf Deutsch, nur aus belegten Fakten |
| Recherche-Brief | Entscheidungsvorlage auf einer Seite, mit Quellen |

Die Spezialisten buchen nichts, zahlen nichts, versenden nichts und ändern keine Belege.

## Warum Sie den Zahlen trauen können

- **Das Programm rechnet, nicht die KI.** Kennzahlen, UVA, Abgrenzungen, Liquidität,
  Bankabstimmung, Zahlungs- und Mahnvorschlag und Reisekosten rechnet Python-Code. Die KI schreibt nur den Text. In Memo,
  UVA, Monatsabschluss und Liquiditätsvorschau wird jede Zahl gegen die Rechnung geprüft.
- **Echte Belege.** PDF, Excel und Word werden mit Fundstelle gelesen (z. B. `Saldenliste!C5`
  oder `Seite 2, Zeile 14`). E-Rechnungen (ebInterface, ZUGFeRD/Factur-X, XRechnung) werden
  exakt gelesen und auf Summen, UID, IBAN und die Pflichtangaben nach § 11 UStG geprüft.
- **Nichts wird geraten.** Unklares (unbekannter Steuercode, mehrdeutige Zahlung, abweichende
  Bankverbindung) wird ein offener Punkt oder eine Rückfrage.

## Selbsttest

Die Befehle hier lauten `python -m agentkit …`. Funktioniert `python` auf Ihrem Rechner nicht, nehmen Sie
den Startbefehl, den das Installationsprogramm am Ende anzeigt (z. B. `py -3 -m agentkit`).

```powershell
python -m agentkit selbsttest
```

Zeigt mit Ampel, ob Python, OpenWorker, die Spezialisten, die Werkzeug-Server und der
Modellschlüssel bereit sind. Vom Schlüssel wird nur angezeigt, wo er eingetragen ist. Rote Punkte
nennen die nötige Handlung, gelbe sind optional. Mit `--mit-modell` läuft zusätzlich ein kleiner
Auftrag (kostet wenige Cent).

Zeigt der Selbsttest „OpenWorker wurde mit diesem Benutzerkonto noch nie gestartet“: OpenWorker einmal
starten. Die Spezialisten sind dann schon da, die Installation muss nicht wiederholt werden. Meldet die
Installation „Der Ordnerpfad ist für Windows zu lang“: PowerShell als Administrator öffnen, diesen Befehl
ausführen und die Installation wiederholen:

```powershell
Set-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem LongPathsEnabled 1
```

## Ohne Aufsicht arbeiten

```powershell
python -m agentkit lauf bmd-buchungsvorschlag --ordner "C:\Mandanten\Huber" --auftrag "Buchungsvorschläge Oktober 2026 nach buchungen.csv, Rückfragen nach pruefliste.md"
```

Der Lauf arbeitet ohne Rückfragen und ohne Freigabe-Dialoge. Die Werkzeuge dürfen nur im
angegebenen Ordner arbeiten. Das Protokoll liegt unter `%APPDATA%\coworker\agentkit-laeufe`.
Am Ende zeigt der Lauf Ergebnis, Dauer, Kosten, die geschriebenen Dateien mit Pfad und
gegebenenfalls den Fehler in einem Satz. Für Zeitpläne und Skripte gibt `--json` das Ergebnis als
JSON aus (`ergebnis`, `fehler`, `protokoll`, `sekunden`, `kosten_usd`, `dateiliste_vollstaendig`).
Mehrere Läufe dürfen gleichzeitig laufen; Strg+C bricht sauber ab. Für wiederkehrende Arbeit
sagen Sie im Spezialisten „Mach das jeden Monat“. Wählen Sie bei einer Werkzeugfreigabe
„Immer erlauben“, fragt er dafür nicht mehr nach.

## Ohne KI

```powershell
python -m agentkit kennzahlen "C:\Mandanten\Musterbau GmbH" --unternehmen "Musterbau GmbH" --jahr 2026
python -m agentkit bmd-pruefen "C:\Mandanten\Huber\buchungen.csv" --zuordnung "C:\Mandanten\Huber\zuordnung.csv"
```

`--zuordnung` ist die Kanzleivorgabe, welcher Steuercode zu welcher Kennzahl gehört (wie bei der
Umsatzsteuervoranmeldung); ohne die Angabe gilt die Standardzuordnung, und die Ausgabe nennt, welche
Zuordnung verwendet wurde. Die Standardzuordnung ist keine BMD-Codeliste: Steuercode 3 ist dort die
innergemeinschaftliche Lieferung, in BMD meist nicht abzugsfähige Vorsteuer, auch 4, 5 und 7 weichen ab.
Die Steuercodes deshalb vor der ersten Weitergabe mit der Kanzlei abgleichen.

`python -m agentkit --help` zeigt alle Befehle.

## Für Entwickler

- Neue Skills, Spezialisten und Werkzeuge: [docs/BAUKASTEN.md](docs/BAUKASTEN.md).
- OpenWorker aus dem Quellstand und bekannte Lücken: [docs/OPENWORKER.md](docs/OPENWORKER.md).
- Prüffälle aller Spezialisten (braucht `ANTHROPIC_API_KEY`):

  ```powershell
  $env:ANTHROPIC_API_KEY = "<Schlüssel>"; python -m agentkit pruefen
  ```

  Jeder Prüffall läuft isoliert und wird maschinell bewertet. `python -m agentkit pruefen
  linkedin-post --fall pilotkunde` prüft einen einzelnen Fall. Mit `--wiederholungen 3` ist ein
  Fall nur bei `OK 3/3` bestanden. `--verlauf` zeigt den letzten Stand je Fall mit `REGRESSION`
  und `NEU`. `--kalibrieren` prüft, ob das Bewertungsmodell (Claude Haiku 5.5) `beispiel_gut`
  annimmt und `beispiel_schlecht` ablehnt.

Die frühere eigene Agenten-Engine liegt im Git-Tag `archive/agentkit-eigene-engine-2026-12-06`.

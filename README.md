# AgentKit — Fachspezialisten für OpenWorker

[OpenWorker](https://github.com/andrewyng/openworker) (MIT) ist die Arbeitsumgebung: Desktop-App,
Modellwahl, Freigaben, Audit-Protokoll, Sandbox, Zeitpläne. AgentKit liefert die Spezialisten
dafür, und zwar so, dass ihre Ergebnisse nachprüfbar sind:

- **Exakte Werkzeuge statt Rechnen im Modell.** Kennzahlen, URG-Prüfung, BMD-Importprüfung,
  Bankabstimmung, Monatsabschluss und UVA rechnet Python-Code (MCP-Server `agentkit-finanzanalyse`,
  `agentkit-bmd`, `agentkit-dokumente`, `agentkit-abschluss`). Das Modell schreibt nur den Text;
  jede Zahl in Memo, Liquiditätsvorschau und Monatsabschluss wird gegen die Rechnung geprüft.
- **Echte Belege lesen.** `agentkit-dokumente` liest PDF, Excel (.xlsx) und Word (.docx) mit Anker
  je Zeile oder Zelle (`Saldenliste!C5;118350`, `Seite 2, Zeile 14`). Zahlen bleiben exakt; eine
  Formel ohne berechneten Wert wird gemeldet statt als 0 gelesen.
- **E-Rechnungen exakt lesen.** `erechnung_lesen` liest ebInterface 6.x, ZUGFeRD/Factur-X und
  XRechnung (CII und UBL), als .xml oder eingebettet im PDF: Nummer, Daten, Lieferant und Kunde
  mit UID und IBAN, Positionen und Summen je Steuersatz. Es prüft Summen, UID (AT/DE mit
  Prüfziffer) und IBAN und listet fehlende Angaben nach § 11 UStG (ohne Rechtsurteil). Bei
  Steuerbefreiung und Reverse Charge (Kategorien O, E, AE, K, G) prüft es den Hinweis darauf und
  bei AE und K die UID des Kunden.
- **Bankabstimmung.** `bank_abgleichen` gleicht einen camt-Kontoauszug mit offenen Posten ab
  (CSV `belegnr;partner;iban;betrag;faellig` und/oder `buchungen.csv`): über Belegnummer, IBAN
  und Betrag, Betrag und Name oder als Sammelzahlung; Skonto bis 3 %, Teil- und Überzahlung.
  Mehrdeutiges wird nie still zugeordnet, sondern als Rückfrage mit Kandidaten gemeldet.
- **UVA-Vorbereitung.** `uva_berechnen` rechnet die Umsatzsteuervoranmeldung (U 30) eines Monats
  oder Quartals aus `buchungen.csv`: jede Kennzahl, Zahllast oder Gutschrift und die Fälligkeit.
  Buchungen mit unbekanntem Steuercode werden offene Punkte, nie geschätzt. Keine Abgabe über
  FinanzOnline.
- **Fachwissen als Skills** (UGB-Abschluss, EKR-Kontenrahmen, BMD-Importformat, Monatsbericht …),
  gemeinsam genutzt von allen Spezialisten.
- **Autonome Prüffälle.** Jeder Spezialist hat Beispielfälle; `agentkit pruefen` lässt sie
  unbeaufsichtigt in OpenWorker laufen und prüft das Ergebnis maschinell.

| Spezialist | Ergebnis |
|---|---|
| `finanzanalyse` | Memo zum Jahresabschluss, jede Zahl belegt ([Format](docs/FINANZANALYSE.md)) |
| `bmd-buchungsvorschlag` | `buchungen.csv` für BMD NTCS (geprüft) und Prüfliste für Rückfragen, mit Dubletten-Warnung, camt.053-Kontoauszug samt Saldenprobe und IBAN-Prüfung, E-Rechnungen und Bankabstimmung (`abstimmung.md`) |
| `controlling-monatsbericht` | Soll/Ist-Bericht mit Vorjahresvergleich aus CSV, Excel, PDF und Word, jede Zahl mit Zellanker, UGB-Abschlussfragen |
| `liquiditaetsvorschau` | 13-Wochen-Liquiditätsvorschau mit tiefstem Stand, Band und benannten Risiken, jede Zahl geprüft (Planungshilfe) |
| `uva-vorbereitung` | `uva.md` mit allen Kennzahlen der UVA (U 30), Zahllast oder Gutschrift, Fälligkeit und offenen Punkten; Zuordnung Steuercode → Kennzahl aus der Kanzleivorgabe `zuordnung.csv`, sonst Standardzuordnung (üblich, mit der Kanzlei abstimmen); jede Zahl wird geprüft, keine Abgabe |
| `monatsabschluss` | Buchungsvorschläge mit Fortschreibung für anteilige Sonderzahlungen samt Lohnnebenkosten, Urlaubsrückstellung, aktive und passive Rechnungsabgrenzung und AfA; das Programm rechnet, jede Zahl im Bericht wird geprüft |
| `linkedin-post` | Post-Entwurf auf Deutsch, nur aus belegten Fakten |
| `recherche-brief` | Entscheidungsvorlage auf einer Seite mit Quellen |

## Einrichten (für Kunden)

1. [OpenWorker](https://github.com/andrewyng/openworker) installieren und den Modellschlüssel
   unter Einstellungen eintragen.
2. `AgentKit-installieren.cmd` doppelklicken, oder in PowerShell:

   ```powershell
   irm https://raw.githubusercontent.com/svensteiner/agenten-vorlage/main/installieren.ps1 | iex
   ```

3. OpenWorker starten, links unter *Coworker* einen Spezialisten wählen, den Ordner mit den
   Unterlagen öffnen und den Auftrag in eigenen Worten schreiben.

Schritt 2 installiert bei Bedarf Python, holt AgentKit (ohne Git), installiert alle Spezialisten
samt Skills in OpenWorker, gibt sie frei und trägt die Werkzeug-Server ein, egal ob OpenWorker
gerade läuft. Zum Schluss zeigt der Selbsttest, ob alles bereit ist. Derselbe Schritt bringt
später Updates.

### Selbsttest

```powershell
python -m agentkit selbsttest
```

Geprüft werden Python, der OpenWorker-Einstellungsordner, ob alle Spezialisten installiert und
freigegeben sind (mit Skills), ob die AgentKit-Werkzeug-Server starten und ihre Werkzeuge melden,
ob das OpenWorker-Programm gefunden wird und ob ein Modellschlüssel eingetragen ist. Vom Schlüssel
wird nur angezeigt, wo er steht, nie der Schlüssel selbst. Rote Punkte nennen die nötige
Handlung, gelbe sind optional. `python -m agentkit selbsttest --mit-modell` lässt zusätzlich einen
kleinen LinkedIn-Post-Auftrag laufen und zeigt die Kosten (wenige Cent).

## Autonom arbeiten

```powershell
agentkit lauf bmd-buchungsvorschlag --ordner "C:\Mandanten\Huber" --auftrag "Buchungsvorschläge Oktober 2026 nach buchungen.csv, Rückfragen nach pruefliste.md"
```

Der Lauf nutzt OpenWorker ohne Rückfragen und ohne Freigabe-Dialoge; die Werkzeug-Server dürfen
nur im angegebenen Ordner arbeiten. Das Protokoll liegt unter
`%APPDATA%\coworker\agentkit-laeufe`. Mehrere Läufe dürfen gleichzeitig laufen. Zeitgesteuert geht dasselbe über OpenWorkers Zeitpläne.
Wird ein Lauf hart beendet (Absturz, Fenster geschlossen), räumt der nächste Lauf die
ausgeliehenen Skill-Ordner auf. Strg+C gibt sie sofort zurück und meldet „abgebrochen“.

Wiederkehrende Arbeit: im Spezialisten sagen „Mach das jeden Monat“. Bei Werkzeugfreigaben
„Immer erlauben“ wählen, dann fragt er dafür nicht mehr nach.

## Prüfen

```powershell
$env:ANTHROPIC_API_KEY = "<Schlüssel>"; agentkit pruefen
```

Läuft jeden Prüffall aller Spezialisten isoliert (eigener Arbeitsordner, eigener OpenWorker-Zustand,
keine Web-Werkzeuge) und meldet je Fall bestanden oder die konkreten Abweichungen, mit Dauer und
Kosten. `agentkit pruefen linkedin-post --fall pilotkunde` prüft einen einzelnen Fall.

`agentkit pruefen finanzanalyse --wiederholungen 3` lässt jeden Fall dreimal laufen und meldet
`OK 3/3`, `WACKELIG 2/3` oder `FEHLER 0/3`; bestanden ist ein Fall nur bei 3/3. Geprüft werden
auch die Werkzeugaufrufe (z. B. dass das Memo wirklich mit `kennzahlen_berechnen` entstanden ist).
Jeder Lauf landet in `%APPDATA%\coworker\agentkit-pruefung\verlauf.jsonl`; `agentkit pruefen
--verlauf` zeigt den letzten Stand je Fall und markiert `REGRESSION` und `NEU`. Fälle mit Rubrik
bewertet zusätzlich ein Richtermodell (Claude Haiku 5.5); `--kalibrieren` prüft, ob der Richter
`beispiel_gut` annimmt und `beispiel_schlecht` ablehnt.

## Erweitern

Neue Skills, Spezialisten und Werkzeuge: [docs/BAUKASTEN.md](docs/BAUKASTEN.md).

## Ohne Modell

```powershell
agentkit kennzahlen "C:\Mandanten\Musterbau GmbH" --unternehmen "Musterbau GmbH" --jahr 2026
```

```powershell
agentkit bmd-pruefen "C:\Mandanten\Huber\buchungen.csv"
```

Die alte eigene Agenten-Engine (Cockpit, Backends, Workflow) liegt im Git-Tag
`archive/agentkit-eigene-engine-2026-12-06`.

# BMD-Buchungsvorschlag — Produktblatt

Stand 2026-11-29. Für Steuerberatungskanzleien und Buchhaltungsbüros in Österreich, die mit
BMD NTCS arbeiten.

## Was es macht

Belege eines Mandanten rein, eine geprüfte BMD-Importdatei raus. Der Agent arbeitet wie eine
Buchhaltungskraft im ersten Durchgang: Er liest jeden Beleg, kontiert nach dem Kontenplan der
Kanzlei (EKR), rechnet die Steuer nach und schreibt

- `buchungen.csv` im BMD-Importformat, nur mit Belegen, die eindeutig sind,
- `pruefliste.md` mit allem, was eine Rückfrage braucht: Beleg, was fehlt, wer es liefern muss.

Ein Mensch prüft und liest die Datei in BMD ein. Der Agent bucht nicht selbst in BMD und meldet
sich dort nicht an.

## Warum das verkaufbar ist

- **Prüfung im Code:** `agentkit bmd check` prüft die Datei vor dem Import ohne KI.
  Geprüft werden Pflichtspalten, Datum, Dezimalkomma, Soll/Haben, Steuersatz, Steuer zum
  Bruttobetrag und Doppelbuchungen. Der Agent führt dieselbe Prüfung schon im Lauf selbst aus
  und korrigiert, bis sie besteht. Ein Rechenfehler des Modells kommt so nicht in die Buchhaltung.
- **Unklare Belege werden nicht gebucht:** Ein Beleg ohne Leistung, Datum oder Steuerausweis
  landet auf der Prüfliste und nicht in der Importdatei. Das prüft der Eval-Fall `oktober-pruefliste`.
- **Kanzleivorgaben gehen vor:** Kontenplan, Steuercodes und Buchungssymbole kommen aus
  der Kanzlei. Was fehlt, wird erfragt und nicht geraten.
- **Fachliche Grundlage:** UGB-Abschluss (§§ 198, 201, 211, 224, 231) und EKR-Zuordnung als
  eigene Skills, getrennt von Steuerrecht.

## Ablauf in der Kanzlei

Für Kanzleien gibt es ein eigenes Paket mit Installer und Desktop-Verknüpfung, siehe
[Kurzanleitung](../kanzlei/ANLEITUNG.md). Belege kommen in `<Mandant>\Belege`, dann:

```powershell
agentkit kanzlei C:\Daten\Mandant --mandant "Tischlerei Huber e.U." --periode 2026-10
```

Ohne Paket, direkt mit dem Plugin:

```powershell
agentkit use bmd-buchungsvorschlag --job belege --param mandant="Tischlerei Huber e.U." --param periode=2026-10 --workspace C:\Daten\Mandant
```

```powershell
agentkit bmd check C:\Daten\Mandant\buchungen.csv
```

Danach liest der Sachbearbeiter die Datei über die Importdefinition der Kanzlei in BMD ein.

## Was es nicht macht

- Es bucht nicht direkt in BMD, ändert keine Stammdaten und übermittelt nichts an
  FinanzOnline. Ein Adapter dafür (`agents/bmd-tax-advisor/references/bmd-adapter-contract.md`)
  wäre ein eigener, freizugebender Schritt.
- Es ist keine steuerliche Freigabe. Die Verantwortung bleibt bei der Kanzlei.
- Steuercodes und Buchungssymbole hängen von der BMD-Installation ab. Das Importformat folgt der
  verbreiteten Semikolon-Definition (Quellen unten); die Importdefinition der Pilotkanzlei geht vor.

## Datenschutz und Verschwiegenheit

Belege enthalten Mandantendaten, und für Kanzleien gilt die berufsrechtliche Verschwiegenheit.
Für den Echtbetrieb gibt es zwei Wege:

- **Lokales Modell** über das `ollama`-Backend: Die Daten verlassen den Rechner nicht.
- **Anbieter mit Auftragsverarbeitungsvertrag** und EU-Verarbeitung.

Das muss die Kanzlei vor dem ersten echten Mandanten entscheiden.

## Stand der Prüfung

- Eval mit erfundenen Belegen (Eingangsrechnung, Ausgangsrechnung, Bankspesen, unklare
  Quittung): siehe `STATUS.md`.
- Noch nicht geprüft: echte, anonymisierte Belege aus einer Kanzlei, PDF- und Scan-Belege, die
  Importdefinition einer echten BMD-Installation.

## Nächste Schritte zum Verkauf

1. Eine Pilotkanzlei: deren BMD-Importdefinition und 20 bis 50 anonymisierte Belege.
2. Daraus Eval-Fälle machen und die Trefferquote messen: gebucht und richtig, auf der Prüfliste,
   falsch gebucht. Erst mit dieser Zahl ein Angebot formulieren.
3. Probeimport in eine BMD-Testmandantin der Pilotkanzlei.

## Quellen zum Importformat

Herstellernahe Beschreibungen, nicht die offizielle BMD-Schnittstellendoku. Vor dem Einsatz gegen
die Installation prüfen:
[fin-hero: BMD-Buchungsimport](https://fin-hero.de/knowledge/bmd-ntcs-buchungsimport/),
[StaffSupply: BMD NTCS](https://staffsupply.at/H_DA_BMD_NTCS.htm),
[BMD-Hilfe PR08 (simplesoft)](https://www.simplesoft.at/BMD_Hilfe_Wiki/BMD_5_5/pr08_pr08a_Beschreibung.pdf).

# Der Baukasten: Skills, Spezialisten, Werkzeuge

```
agentkit/
  skills/<name>/SKILL.md            Fachwissen, von mehreren Spezialisten nutzbar
  spezialisten/<id>/manifest.md     OpenWorker-Persona: Front matter + Prompt
  spezialisten/<id>/evals/<fall>/   Prüffall: eval.yaml + Eingabedateien
  finanzanalyse.py, bmd.py,         MCP-Server (agentkit-finanzanalyse, agentkit-bmd,
  dokumente.py, abschluss.py        agentkit-dokumente, agentkit-abschluss)
  kennzahlen.py, liquiditaet.py     Rechenkern hinter agentkit-finanzanalyse
  camt.py, abstimmung.py            Kontoauszug lesen, Bankabstimmung (agentkit-bmd)
  uva.py                            UVA (U 30) rechnen (agentkit-bmd)
  zahlungen.py                      Zahlungsvorschlag: Auswahl, Skonto, Verrechnung, Bericht (agentkit-bmd)
  zahlungen_pain.py                 SEPA pain.001.001.09 schreiben und prüfen (zu zahlungen)
  mahnung.py                        Mahnvorschlag mit Verzugszinsen und Pauschale (agentkit-bmd)
  reisekosten.py                    Reisekosten: Taggeld, Nächtigungs- und Kilometergeld (agentkit-bmd)
  reisekosten_saetze.py,            Inlands- und Auslandssätze; Bericht reisekosten.md und
  reisekosten_ausgabe.py            Buchungsvorschlag
  beispiel.py                       Beispielordner zum Ausprobieren (agentkit beispiel)
  erechnung.py                      E-Rechnungen lesen: Prüfungen, PDF-Anhang (agentkit-dokumente)
  erechnung_xml.py                  E-Rechnungs-XML sicher parsen, ebInterface/CII/UBL abbilden
  tabellen.py                       gemeinsame Helfer: CSV, Datum, Beträge, Dateien, Ergebnisordner
  selbsttest.py                     agentkit selbsttest
  startbefehl.py                    Startbefehl dieses Rechners für alle Hinweise (agentkit, python -m, py -3)
  pruefung.py                       agentkit pruefen/lauf: OpenWorker-Lauf, pass^k, Kalibrierung
  pruefung_fall.py                  eval.yaml laden, gelieferte Dateien und Werkzeugaufrufe prüfen
  pruefung_verlauf.py               Verlauf der Prüfläufe (REGRESSION/NEU)
  pruefung_ausleihe.py              Skills für agentkit lauf ausleihen (Sperre, Zähler, Selbstheilung)
scripts/fixture_erechnung.py        E-Rechnungen des Prüffalls bmd-buchungsvorschlag/erechnung
```

Gemeinsame Helfer für Eingabedateien und Ergebnisordner (CSV mit Datei und Zeile in jeder Meldung,
Datum, Beträge, Dateigröße, Ergebnisordner anlegen, Text schreiben) liegen in `agentkit/tabellen.py`.
Neue Werkzeugmodule nutzen sie, statt eigene zu schreiben oder private Helfer anderer Module zu
importieren. Eine Zeile mit mehr nicht-leeren Zellen als die Kopfzeile wird nie still gekürzt: `read_table`
meldet „Zeile N hat mehr Spalten als die Kopfzeile – ist ein Semikolon im Text oder eine Spalte
verschoben?“; leere Zellen am Zeilenende (Excel-Export) sind erlaubt, Text mit Semikolon gehört in
Anführungszeichen. `tests/test_csv_mitgeliefert.py` lädt jede mitgelieferte CSV durch ihr Werkzeug.
`scripts/fixture_erechnung.py` schreibt die E-Rechnungen des Prüffalls
`bmd-buchungsvorschlag/erechnung` (ebInterface-XML und PDF mit Factur-X) deterministisch neu;
`tests/test_erechnung.py` vergleicht sie Byte für Byte.

Kein Modul in `agentkit/` hat 600 Zeilen oder mehr; `tests/test_modulgroesse.py` prüft das. Wächst ein
Modul darüber, nach Zuständigkeit aufteilen und die öffentlichen Namen aus dem alten Modul weiter anbieten.

Feindliche Eingaben: `tests/test_feindliche_eingaben.py` ruft jedes Werkzeug jedes Servers mit fehlenden,
leeren, falsch kodierten, komma-getrennten, übergroßen und manipulierten Dateien (DOCTYPE, ZIP-Bombe)
sowie Beträgen und Datumsangaben in allen üblichen Schreibweisen auf. Erlaubt ist nur ein richtiges
Ergebnis oder ein deutscher `Fehler`; ein neues Werkzeug braucht einen Eintrag in `SPECS`.
`python -m tests.test_feindliche_eingaben` zeigt die Matrix. CSV-Dateien sind mit Semikolon getrennt
(eine Komma-Datei wird mit Hinweis abgelehnt; `bank_abgleichen` erkennt das Trennzeichen selbst) und
höchstens 5 MB groß (`tabellen.MAX_TABLE_BYTES`). Eine unerwartete Exception beendet den Server nicht:
das Modell bekommt „Interner Fehler im Werkzeug …“, der Traceback steht auf stderr.

Hinweise an Kunden, die einen Terminalbefehl nennen, nehmen `agentkit.startbefehl.befehl()` und nie ein
fest eingetragenes `python -m agentkit`. Im Parser (Hilfetext, `prog`) `befehl()` nicht aufrufen: die
Prüfung kann `py -3` starten und würde jeden Aufruf verzögern.

## Werkzeug-Server

| Server | Werkzeuge |
|---|---|
| `agentkit-finanzanalyse` | `kennzahlen_berechnen`, `memo_schreiben`, `liquiditaet_berechnen`, `vorschau_schreiben` |

`liquiditaet_berechnen` bucht Zahlungen nur an TARGET2-Bankarbeitstagen. Eingänge, Lieferanten und
Fixkosten gehen auf den nächsten Bankarbeitstag, Termine aus `termine.csv` (Steuern, Abgaben, Gehälter)
vorsichtig auf den vorherigen. Jede Verschiebung steht unter „Verschoben auf Bankarbeitstage“; liegen alle
Daten schon auf Bankarbeitstagen, bleibt die Tabelle unverändert.
| `agentkit-bmd` | `bmd_import_pruefen`, `kontoauszug_lesen`, `iban_pruefen`, `bank_abgleichen`, `uva_berechnen`, `zahlungsvorschlag`, `mahnvorschlag`, `reisekosten_berechnen` |
| `agentkit-dokumente` | `dokument_lesen`, `erechnung_lesen` |
| `agentkit-abschluss` | `abgrenzungen_berechnen`, `abschluss_schreiben` |

OpenWorker zeigt dem Modell jedes Werkzeug als `mcp__<server>__<werkzeug>` (z. B.
`mcp__agentkit-dokumente__dokument_lesen`). Nennt ein Prompt ein Werkzeug zusammen mit seinem
Server, dann mit diesem vollen Namen. `tests/test_spezialisten.py` prüft jede Werkzeugnennung in
Manifesten und ihren Skills gegen die `TOOLS` der Server (Tippfehler, falscher Server, Server fehlt
unter `mcp:`).

- `bmd_import_pruefen(datei, zuordnung?)` prüft `buchungen.csv` im BMD-Importformat. `zuordnung`
  ist dieselbe Kanzleivorgabe wie bei `uva_berechnen` (sonst die Standardzuordnung); im Ergebnis
  steht unter `zuordnung`, welche verwendet wurde. Steuercodes, die laut Zuordnung bei Übergang der
  Steuerschuld oder innergemeinschaftlichem Erwerb gelten, werden netto geprüft
  (`steuer` = `betrag` × Satz / 100). 4,9 % ist für Belege ab 01.07.2026 erlaubt (KZ 124/125,
  BGBl. I Nr. 37/2026).
  Ohne Kanzleivorgabe steht im Ergebnis `standardzuordnung: true` und der Satz „Standardzuordnung
  verwendet …“, der in die Prüfliste gehört.
  Der Skill `bmd-import` hat die Referenz `ntcs-import.md` (Feldgrenzen der Importdatei, Bedeutung der
  Steuercodes in NTCS und BMD 5.5, Checkliste für den ersten Testimport bei der Kanzlei; aus
  apaleo-bmd-export, MIT). `tests/test_upstream.py` prüft, dass jeder übernommene Skill `LICENSE.txt` und
  eine `UPSTREAM.json` mit festem Commit und freizügiger Lizenz hat.
- `erechnung_lesen(datei)` liest eine E-Rechnung (.xml oder PDF mit eingebettetem
  `factur-x.xml`/`zugferd-invoice.xml`/`xrechnung.xml`) einheitlich: Format und Profil, Nummer,
  Daten, Lieferant und Kunde mit UID und IBAN, Positionen, Summen je Steuersatz, Zahlbetrag; alle
  Beträge exakt. Unter `pruefungen` stehen Summenprobe, UID (AT/DE mit Prüfziffer, sonst „nicht
  geprüft“), IBAN und fehlende Angaben nach § 11 UStG (auch Kleinbetragsrechnung bis 400 €).
  Steuerkategorien ohne Steuer (O, E, AE, K, G nach UNCL5305) brauchen keinen Steuersatz, aber den
  Hinweis auf Steuerbefreiung bzw. Übergang der Steuerschuld (CII `ExemptionReason`, UBL
  `TaxExemptionReason`, ebInterface `TaxExemption` oder `Comment` am `TaxItem`); bei AE und K ist
  die UID des Kunden Pflicht, eine Kleinbetragsrechnung gibt es dann nicht. Weist eine solche
  Kategorie trotzdem Umsatzsteuer aus, schlägt die Summenprobe an. Jede Steuerzeile zeigt
  `kategorie` und `befreiungsgrund`.
  Unterstützt: ebInterface 6.0/6.1, CII (ZUGFeRD/Factur-X, XRechnung), UBL Invoice/CreditNote;
  nicht unterstützt: ZUGFeRD 1.0, ebInterface bis 5.x. `dokument_lesen` weist bei PDFs mit
  eingebetteter E-Rechnung darauf hin und schickt .xml-Dateien zu `erechnung_lesen`.
- `bank_abgleichen(kontoauszug, offene_posten?, buchungen?, ausgabe?)` gleicht einen
  camt-Kontoauszug mit offenen Posten (CSV `belegnr;partner;iban;betrag;faellig`) und/oder
  `buchungen.csv` ab. Stufen: 1 Belegnummer in Verwendungszweck/Referenz (nie aus einem Betrag
  oder Datum gelesen), 2 IBAN + exakter Betrag, 3 exakter Betrag + ähnlicher Name,
  4 Sammelzahlung aus 2–5 Posten desselben Partners; jede Stufe läuft über alle Bewegungen, bevor
  die nächste beginnt. Kategorien: vollständig, Skonto (≤ 3 %), Teilzahlung, Überzahlung;
  Mehrdeutiges kommt mit Kandidaten unter `mehrdeutig` statt still zugeordnet. Summen trennen
  Forderungen und Verbindlichkeiten sowie gewährtes und erhaltenes Skonto. Optional
  `abstimmung.md`. Skill `bankabstimmung`, Spezialist `bmd-buchungsvorschlag`.
- `uva_berechnen(buchungen, zeitraum, zuordnung?, bericht?)` rechnet die Umsatzsteuervoranmeldung
  (U 30) für einen Monat (`MM.JJJJ`) oder ein Quartal (`Q1.JJJJ`) aus `buchungen.csv`
  (BMD-Importformat, Zeitpunkt = Belegdatum). Ergebnis: alle Kennzahlen mit Bemessungsgrundlage
  und Steuer, KZ 095 als Zahllast oder Gutschrift, Fälligkeit (15. des zweitfolgenden Monats),
  `unzugeordnet` (nie geschätzt), `minderungen` (Gutschriften und Stornos mit Beleg und Kennzahl), `plausibilitaet` (Steuer = Basis × Satz ± 0,01 je Zeile;
  BMF-Prüfregeln des Formulars), `offene_punkte`, `tabelle_md`. Eine rechnerisch negative Kennzahl
  wird laut BMF („Entgeltsänderungen in der UVA“) mit 0 eingetragen, KZ 000/070 enthält den
  negativen Teil nicht; Umsatzsteuer wird über KZ 090, Vorsteuer über KZ 067 berichtigt
  (Vorzeichen = Wirkung auf die Zahllast). `betrag` ist brutto, außer bei Übergang der
  Steuerschuld und innergemeinschaftlichem Erwerb (dort netto, `steuer` = selbst berechnete
  Steuer). Die Kanzleivorgabe `zuordnung.csv` hat die Spalten
  `steuercode;prozent;bemessung;steuer;vorsteuer;bezeichnung` (`prozent` `*` = jeder Satz,
  Die Standardzuordnung ist eine eigene Nummerierung, keine BMD-Codeliste (BMD veröffentlicht keine):
  Code 3 ist hier die ig. Lieferung (KZ 017), in BMD laut Handbuch-Auszügen nicht abzugsfähige
  Vorsteuer (KZ 062); auch 4, 5 und 7 weichen ab. Ohne Kanzleivorgabe liefert das Werkzeug
  `standardzuordnung: true` und als ersten Hinweis „Standardzuordnung verwendet …“; der Skill verlangt
  beim ersten Lauf die Bestätigung, sonst entsteht ein offener Punkt.
  mehrere Kennzahlen in `bemessung` mit `+`); ohne sie gilt
  `skills/uva-vorbereitung/standardzuordnung.csv` (üblich, mit der Kanzlei abstimmen). Mit
  `bericht` wird jede Zahl in `uva.md` gegen das Ergebnis geprüft (`bericht_pruefung`). Skill
  `uva-vorbereitung`, Spezialist `uva-vorbereitung`.
- `zahlungsvorschlag(offene_posten, stichtag, auftraggeber_iban, auftraggeber_name,
  auftraggeber_bic?, ausfuehrung?, skonto_nutzen?, lieferantenstamm?)` stellt den Zahlungslauf
  zusammen. Die offenen Posten haben dasselbe CSV-Format wie bei `bank_abgleichen`
  (`belegnr;partner;iban;betrag;faellig`, optional `skonto_prozent;skonto_bis`; `betrag` negativ =
  Verbindlichkeit). In den Lauf kommt, was bis zum Stichtag fällig ist oder dessen Skontofrist bis
  dahin endet. Skonto wird nur abgezogen, wenn die Ausführung (Standard: Stichtag) in der Frist
  liegt, kaufmännisch gerundet und nach einer Gutschrift nur auf den tatsächlich überwiesenen
  Betrag. IBANs werden mod 97 geprüft und mit dem Lieferantenstamm `partner;iban`, optional `bic`,
  abgeglichen. Eine abweichende IBAN, ein Lieferant ohne Stammeintrag, eine fehlende Fälligkeit,
  eine doppelte oder als SEPA-Referenz ungeeignete Belegnummer kommt nicht in die Datei, sondern
  unter `nicht_aufgenommen` (Rückfrage). Gutschriften eines Lieferanten mit Rechnungen werden mit
  dessen vorgeschlagenen Rechnungen verrechnet, die früheste Fälligkeit zuerst; ein Rest wird
  gemeldet. Ergebnis im Ordner der offenen Posten: `zahlungsvorschlag.xml` (ISO 20022
  pain.001.001.09, ein Batch, NbOfTxs und CtrlSum auf Kopf- und Batch-Ebene, EndToEndId =
  Belegnummer, MsgId aus dem Inhalt abgeleitet; vor dem Schreiben auf Pflichtfelder, IBANs und
  Kontrollsummen geprüft; ohne Überweisung keine XML-Datei, eine ältere aus einem früheren Lauf
  wird entfernt) und `zahlungsvorschlag.md`. Das Werkzeug zahlt nie und spricht mit keiner Bank.
  Ausführung nur an TARGET2-Bankarbeitstagen: Wochenende, 1.1., Karfreitag, Ostermontag, 1.5. und
  25./26.12. verschieben den Ausführungstag auf den nächsten Bankarbeitstag (nationale Feiertage
  nicht). Endet eine Skontofrist dazwischen, wird das Skonto nicht abgezogen, sondern gemeldet.
  Skill `zahlungsvorschlag`, Spezialist `bmd-buchungsvorschlag`.
- `mahnvorschlag(offene_posten, stichtag, basiszinssatz, mahnstufen?, kunde_ist_unternehmer?)` stellt den
  Mahnlauf für überfällige Kundenrechnungen zusammen. Offene Posten im CSV-Format von `bank_abgleichen`
  (`belegnr;kunde;betrag;faellig`, statt `kunde` auch `partner`, optional `letzte_mahnstufe;gesperrt`;
  negativer Betrag = Gutschrift). Mahnstufe nach Tagen über Fälligkeit (Standard `7,14,30`), nie mehr als
  eine Stufe über der letzten Mahnung. Verzugszinsen für jeden Tag nach der Fälligkeit bis einschließlich
  Stichtag, Tage/365, je Rechnung kaufmännisch auf Cent: zwischen Unternehmern Basiszinssatz + 9,2
  Prozentpunkte, wobei der Basiszinssatz am ersten Kalendertag des Halbjahres für das ganze Halbjahr gilt
  (§ 455, § 456 UGB); sonst 4 % (§ 1333 Abs. 1, § 1000 Abs. 1 ABGB). Pauschale 40 EUR (§ 458 UGB) nur
  zwischen Unternehmern und nur mit der ersten Mahnung. Der Basiszinssatz ist immer eine Eingabe (ein Wert
  oder je Halbjahr `01.01.2030=2,03; 01.07.2030=1,53`); fehlt ein benötigtes Halbjahr, bricht das Werkzeug
  ab. Gesperrte Posten, Gutschriften, nicht fällige Posten und Posten ohne Fälligkeit kommen mit Grund
  unter `nicht_aufgenommen`. Ergebnis `mahnvorschlag.md` im Ordner der offenen Posten, je Kunde gruppiert.
  Optionale Spalte `kundentyp` (unternehmer/verbraucher bzw. U/V) gilt je Posten; leer oder ohne Spalte gilt
  `kunde_ist_unternehmer`. Unbekannter Wert: Posten mit Grund zurückgestellt; widersprüchlicher Typ für
  denselben Kunden: alle seine Posten zurückgestellt. Liegt der Stichtag auf keinem Bankarbeitstag, steht
  ein Satz im Bericht (`stichtag_hinweis`); gerechnet wird trotzdem bis einschließlich Stichtag.
  Das Werkzeug verschickt nichts; die Mahnschreiben schreibt die KI nur als Entwurf. Skill `mahnwesen`,
  Spezialist `bmd-buchungsvorschlag`.
- `reisekosten_berechnen(reisen, jahr?, abrechnung?, konten?)` rechnet Reisekosten von Dienstnehmern für
  Inlands- und Auslandsreisen aus einer CSV `person;beginn;ende;ziel` (mit Uhrzeit), optional
  `km;mitfahrer;naechtigung_belegt;mahlzeiten_gestellt;land;belegnr;grenze_hin;grenze_zurueck;grenzort`. Taggeld nach § 26 Z 4 lit b EStG (über
  3 Stunden, ein Zwölftel je angefangene Stunde, volles Taggeld je 24 Stunden oder mit `abrechnung=kalendertag`
  je Kalendertag, Kürzung je bezahltem Mittag- oder Abendessen, nie unter null), Nächtigungsgeld pauschal nur
  ohne Beleg, Kilometergeld PKW mit Mitfahrerzuschlag; die Jahresgrenze gilt in Euro (30.000 km × PKW-Satz,
  LStR Rz 711/712), Mitfahrerzuschläge erhöhen sie nicht. Auslandsreisen: ab dem Grenzübertritt
  (`grenze_hin`/`grenze_zurueck`, bei Flügen Abflug und Ankunft in Österreich) Taggeld und Nächtigungsgeld des
  Ziellandes aus `agentkit/skills/reisekosten/auslandssaetze.csv` (VO BGBl. II Nr. 434/2001, jede Zeile mit
  Fundstelle), nur bei mehr als 3 Stunden im Ausland, die übrigen Zwölftel zum Inlandssatz (LStR Rz 725–729).
  Für DE, IT, CH, CZ, SI und HU ist `grenzort` (ja/nein) Pflicht. Sätze als Tabelle
  `SAETZE` mit Gültigkeitsbeginn, maßgebend ist der Reisebeginn. Fehlende Uhrzeit, Reise über eine
  Satzänderung, fehlender Grenzübertritt, ein Land ohne Tabellensatz und sich überschneidende Reisen kommen unter `offene_punkte`, nie geschätzt.
  Ergebnis `reisekosten.md` und mit `konten` (nie geraten) `reisebuchungen.csv` im BMD-Importformat, geprüft
  wie `bmd_import_pruefen`. Zahlt nie etwas aus. Skill `reisekosten`, Spezialist `bmd-buchungsvorschlag`.
- `abgrenzungen_berechnen(ordner, unternehmen, monat, lohnnebenkosten_prozent?)` und
  `abschluss_schreiben(ergebnisordner, text)`: siehe [Monatsabschluss](#monatsabschluss).

## Monatsabschluss

Eingaben im Mandantenordner (Strichpunkt, Dezimalkomma, TT.MM.JJJJ); mindestens eine von
`personal.csv`, `vorauszahlungen.csv` oder `anlagen.csv`:

- `personal.csv` `name;brutto;sonderzahlungen;eintritt`, optional `austritt;sz_ausgezahlt;urlaub_offen;urlaub_teiler`
- `lohnnebenkosten.csv` `bestandteil;satz` (oder Gesamtsatz als Argument `lohnnebenkosten_prozent`)
- `vorauszahlungen.csv` `art;bezeichnung;betrag;von;bis;konto` (`art` aktiv oder passiv, taggenau aufgelöst)
- `anlagen.csv` `bezeichnung;ak;nutzungsdauer;inbetriebnahme;konto`, optional `halbjahresregel`
  (Wirtschaftsjahr = Kalenderjahr)
- `vormonat.csv` `position;bestand` (sonderzahlungen, urlaub); `konten.csv` `position;konto;bezeichnung`

Sätze, Anzahl der Sonderzahlungen und Vormonatsbestände sind immer Eingaben; Fehlendes wird ein
offener Punkt, geschätzt wird nichts. Der Verbrauch der Sonderzahlungsrückstellung ist kein
Buchungsvorschlag, sondern ein Hinweis. `abschluss_schreiben` prüft jede Zahl im Bericht gegen das
Rechenergebnis. Ergebnis unter `Abschluss/<JJJJMM>_<Zeitstempel>/` (`abschluss_tabelle.md`,
`monatsabschluss.md`).

## Befehle

Die Befehle stehen hier als `python -m agentkit …`. Welcher Startbefehl auf einem Rechner sicher
funktioniert (`agentkit`, `python -m agentkit` oder `py -3 -m agentkit`), zeigt das Installationsprogramm
am Ende und jeder Hinweis von AgentKit selbst. `python -m agentkit --help` und `python -m agentkit <befehl> --help`
zeigen alle Angaben auf Deutsch.

- `python -m agentkit einrichten --ordner <Testordner>`: Spezialisten in OpenWorker installieren und freigeben, Server in
  `mcp.json` eintragen.
- `python -m agentkit selbsttest [--mit-modell] [--modell M]`: prüft die Installation mit Ampel
  (grün/gelb/rot) und deutscher Handlungsanweisung: Python ≥ 3.11, OpenWorker-Zustandsordner,
  `personas.json` und `personas-installed/<id>` mit Skills, `mcp.json` mit jedem
  `agentkit-…`-Server (im Bericht „Werkzeug-Server agentkit-…“; Start und `tools/list`, Timeout 20 s), OpenWorker-Programm (gelb) und
  Modellschlüssel nur nach Vorhandensein (gelb; `${VAR}`-Verweise werden wie in OpenWorker gegen
  Umgebung und `.env` aufgelöst). Exit 1 nur bei Rot. `--mit-modell` führt
  `linkedin-post/kmu-controlling` in einem temporären Ordner aus. `installieren.ps1` ruft den
  Selbsttest ohne Modell auf und lässt die Installation nie daran scheitern.
- `python -m agentkit lauf <id> --ordner … --auftrag … [--modell M] [--json]`: ein Auftrag im ausdrücklich mit AGENTKIT_LAUFORDNER freigegebenen Testordner. Am Ende stehen auf Deutsch Ergebnis, Dauer, Kosten, die geschriebenen Dateien mit Pfad
  (Dateien im Ordner vor und nach dem Lauf verglichen, versteckte Ordner wie `.coworker` ausgenommen;
  bei mehr als 20 000 Dateien steht „Dateiliste unvollständig“),
  der Fehler in einem Satz und der Protokollordner; Exit 0 nur bei „erledigt“. `--json` gibt
  stattdessen das Ergebnis als JSON aus (`ergebnis`, `fehler`, `protokoll`, `sekunden`,
  `kosten_usd`, `dateiliste_vollstaendig`), für Zeitpläne und Skripte. Mehrere Läufe dürfen gleichzeitig laufen.
  Ausgeliehene Skills werden in `<OpenWorker-Zustand>/skills/.agentkit-lauf.json` gezählt, die
  Sperrdatei `.agentkit-lauf.lock` schützt die Zählerdatei (Sperren älter als 2 h werden übernommen). Ein Skill-Ordner wird erst
  entfernt, wenn der letzte Lauf, der ihn nutzt, fertig ist; eigene Skill-Ordner bleiben immer
  unangetastet, ebenso Ordner, deren Zählerstand verloren ging. Die Zählerdatei führt je Skill
  die Liste seiner Besitzer `{id, pid, start}`. Besitzer, deren Prozess beendet ist (POSIX
  `os.kill(pid, 0)`, Windows `OpenProcess`/`GetExitCodeProcess`) oder die älter als 6 h sind,
  fallen beim nächsten Ausleihen oder Zurückgeben weg; ohne Besitzer verschwindet der Ordner. Ein
  Zählerstand älterer Versionen (nur eine Zahl) zählt als ein unbekannter Besitzer und läuft 6 h
  nach der Dateizeit ab. Eine Sperre, deren Prozess beendet ist, wird sofort übernommen. Strg+C
  während des Laufs: `lauf` gibt die Skills zurück und meldet „Ergebnis: abgebrochen“ (mit `--json`:
  `ergebnis` „abgebrochen“). Kommt Strg+C erst, nachdem OpenWorker fertig ist, bleibt das echte
  Ergebnis stehen und die Zusammenfassung meldet „Dateiliste nach Strg+C unvollständig“
  (`dateiliste_vollstaendig` `false`). `pruefen` startet keinen weiteren Lauf und endet mit einer Meldung.
- `python -m agentkit pruefen [<id>] [--fall …] [--wiederholungen N] [--verlauf] [--kalibrieren]`: Prüffälle.
  Kann `verlauf.jsonl` nicht geschrieben werden, gibt es eine Warnung, die Ergebnisse kommen
  trotzdem.
- `python -m agentkit bmd-pruefen buchungen.csv [--zuordnung zuordnung.csv]`: dieselbe Prüfung wie
  `bmd_import_pruefen`, ohne KI; ohne `--zuordnung` mit der Standardzuordnung, die Ausgabe nennt die
  verwendete Zuordnung. Exit 0 nur bei „Importierbar.“
- `python -m agentkit beispiel [<id>] [--fall …] [--ziel ORDNER]`: ohne Angabe die Spezialisten mit
  Beispielauftrag; mit Angabe kopiert es die Eingabedateien eines Prüffalls (ohne `eval.yaml`,
  `beispiel_gut`/`beispiel_schlecht`, `referenz`) samt `LIESMICH.txt` in einen neuen Ordner (Standard
  `Dokumente/AgentKit-Beispiele/<id>`, belegt: `-2`, `-3`). Neue Prüffälle werden so automatisch zu Beispielen.
- `python -m agentkit neu`, `… kennzahlen`, `… spezialisten`.

## Einen Skill hinzufügen

1. Ordner `agentkit/skills/<name>/` mit `SKILL.md` anlegen:

   ```markdown
   ---
   name: angebotsvergleich
   description: Wann der Skill gilt, in einem Satz (das Modell entscheidet danach, ob es ihn lädt).
   ---
   Regeln, Schwellen, Aufbau, Beispiele.
   ```

2. Im Manifest des Spezialisten eintragen: `skills: [..., angebotsvergleich]`.
3. Übernommene Skills behalten `LICENSE.txt` und `UPSTREAM.json` (Quelle, Commit, Lizenz).

Ein Skill, den kein Spezialist nutzt, lässt der Test `test_every_skill_is_used_and_well_formed`
durchfallen: ungenutzte Skills werden gelöscht, nicht gesammelt.

Skills aus anderen Quellen (z. B. [anthropics/skills](https://github.com/anthropics/skills))
funktionieren unverändert, solange sie das Format `SKILL.md` mit `name` und `description` haben.

## Einen Spezialisten hinzufügen

```powershell
python -m agentkit neu angebot-pruefen --name "Angebot prüfen" --beschreibung "Prüft Angebote gegen die Anfrage"
```

Das legt `agentkit/spezialisten/angebot-pruefen/` mit Manifest und Beispiel-Prüffall an. Dann:

- Im Manifest den Prompt schreiben: was gelesen wird, was nie passieren darf, welche Datei
  geschrieben wird, was am Ende berichtet wird.
- `tools:` nur, was nötig ist (`files`, `todo`; `shell` und `git` nur mit gutem Grund).
- Prüffälle unter `evals/<fall>/` mit echten Beispieldaten; `eval.yaml`:

  ```yaml
  auftrag: Prüfe das Angebot in angebot.md gegen anfrage.md und schreibe nach bewertung.md.
  werkzeuge: [agentkit-angebote/angebot_pruefen]   # optional: muss mindestens einmal erfolgreich laufen
  werkzeuge_nicht: [run_shell]                     # optional
  keine_fehlaufrufe: true                          # optional
  max_kosten_usd: 0.50                             # optional
  max_sekunden: 600                                # optional
  erwartet:
    - datei: bewertung.md          # Glob erlaubt, z. B. Analyse/*/memo.md
      enthaelt: [Lieferfrist, '12.400']
      enthaelt_eins: [Lieferfrist, Liefertermin]   # mindestens eines davon
      enthaelt_nicht: [Rabatt]
      muster: ['\d+ Werktage']                     # regulärer Ausdruck, Groß/klein egal
      max_woerter: 500
      pruefung: finanz-memo        # optional: finanz-memo oder bmd-import
      rubrik: ['Die Bewertung nennt für jede Abweichung die Stelle im Angebot.']  # optional, Richtermodell
      referenz: musterloesung.md   # optional, Datei im Fallordner, nicht im Arbeitsordner
  ```

  Jeder Fall hat die Ordner `beispiel_gut/` und `beispiel_schlecht/`: das gute Beispiel besteht alle
  Prüfungen, das schlechte scheitert an mindestens einer deterministischen Prüfung
  (`tests/test_evals.py`). Schreibt ein Werkzeug die Datei, ist das gute Beispiel echte
  Werkzeugausgabe. Daten, die das Modell mit dem heutigen Tag vergleicht (Ausführungstermine,
  Prognosen), liegen in 2030; Steuer- und Abschlusszeiträume behalten ihr Jahr. `muster` mit
  Grenzen schreiben, z. B. `(?<![\d.])8\.690`, damit '200,00' nicht in '1.200,00' gefunden wird.
  `muster` ignoriert Groß/klein; wo es darauf ankommt, `(?-i:...)` verwenden.

  Jedes Werkzeug eines Werkzeug-Servers, den ein Spezialist nutzt, steht in mindestens einem Prüffall
  unter `werkzeuge`, und jeder Spezialist hat mindestens zwei Prüffälle (`tests/test_evals.py`).
  `tests/test_paket.py` baut das Paket und prüft, dass jede Datei unter `agentkit/` enthalten ist und kein
  Pfad länger als 135 Zeichen ist (Installation unter Windows ohne lange Pfade, auch bei langem
  Benutzernamen); Prüffall- und Ergebnisordner deshalb kurz benennen (`Liquiditaet/20301201/`, eval.yaml
  sucht mit `*/`).

  `pruefung: bmd-import` prüft wie `bmd_import_pruefen` und nimmt `zuordnung.csv` aus dem
  Arbeitsordner, wenn es sie gibt (sonst die Standardzuordnung).

  `{ordner}` im Auftrag wird durch den Arbeitsordner des Laufs ersetzt.

- `python -m agentkit pruefen angebot-pruefen` bis alle Fälle bestehen, dann
  `python -m agentkit einrichten`.

## Ein exaktes Werkzeug hinzufügen

Wenn etwas berechnet oder geprüft werden muss, gehört es in Code, nicht in den Prompt.

1. Modul mit `TOOLS` (MCP-Werkzeugdefinitionen) und `call(name, arguments)`; Eingaben prüft es
   mit `agentkit.mcp.text` und `agentkit.mcp.path` und meldet Probleme als `Fehler` (deutsch,
   damit das Modell sie beheben kann).
2. In `agentkit/mcp.py` unter `SERVERS` eintragen, z. B. `"angebote": "agentkit.angebote"`.
3. Im Manifest `mcp: [agentkit-angebote]`. `python -m agentkit einrichten` trägt den Server ein.
4. Tests für das Modul; die Fachlogik bleibt ohne Modell testbar.

Andere MCP-Server (GitHub, Google Drive …) richtet der Kunde direkt in OpenWorker ein; ein
Spezialist nennt sie mit ihrem Namen unter `mcp:`, nur `agentkit-…`-Server prüft AgentKit selbst.

## Begriffe in Kundentexten

Spezialist (in OpenWorker heißt die Liste *Coworker*) · Ordner bzw. Ordner mit den Unterlagen (in
Beschreibungen und README); in `approval_guidance` dasselbe Wort wie im Prompt des Spezialisten
(Mandantenordner oder Arbeitsordner) · Prüffall (nicht Beispielfall, Eval) · Werkzeug-Server (nicht MCP-Server) · KI (nicht
Modell) in Beschreibungen und Hilfetexten (z. B. „ohne KI“), Modellschlüssel für den API-Schlüssel
· beschädigt (nicht kaputt, nicht ungültiges Manifest) · Bewertungsmodell (nicht Richter) in
Hilfetexten.

## Coding-Agent und Qualitätssicherung

[Geschützte Dateiauswahl, Regressionstests und Patch](CODING-AGENT.md). Die Modellabnahme erfordert eine aktuelle Serie mit mindestens drei erfolgreichen Durchläufen je Fall. Fachliche Abhängigkeiten prüfen wir über die Reihenfolge der Werkzeugaufrufe, vgl. [AgentEvals](https://github.com/langchain-ai/agentevals#trajectory-match-evaluators). Eine Entscheidung über externe Aktionen bleibt beim Betreiber, siehe [Human in the loop](https://github.com/openai/openai-agents-python/blob/main/docs/human_in_the_loop.md).

## Installationspaket prüfen

Im sauberen Checkout `python -m pip wheel . --no-deps --wheel-dir dist` ausführen. `python scripts/check_wheel.py dist/company_agentkit-0.4.1-py3-none-any.whl` vergleicht sämtliche Paketdateien einschließlich der eingebetteten Muster byteweise mit dem Checkout. Überzählige alte Build-Dateien sperren die Auslieferung. Immer aus einem frischen Stand bauen und nach der Installation außerhalb des Checkout-Ordners erneut `python -m agentkit abnahme` ausführen. Dort muss derselbe lokale Prüfverlauf zur Verfügung stehen.

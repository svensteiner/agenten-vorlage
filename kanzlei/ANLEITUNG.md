# BMD-Buchungsvorschlag – Kurzanleitung

Aus den Belegen eines Mandanten entsteht eine geprüfte Importdatei für BMD NTCS und eine
Prüfliste mit allem, was eine Rückfrage braucht. Das Programm bucht nicht selbst in BMD und
meldet sich dort nicht an. Die Importdatei prüft und importiert immer ein Mensch.

## Einmal einrichten (etwa 5 Minuten)

Sie brauchen Windows 10 oder 11, eine Internetverbindung und einen Claude-API-Schlüssel
(erhältlich unter console.anthropic.com, beginnt mit `sk-ant-`).

1. Den ZIP-Ordner entpacken, zum Beispiel in den Ordner `Dokumente`.
   Den Ordner danach nicht mehr verschieben.
2. `Installieren.cmd` doppelklicken.
   - Fehlt Python, fragt das Programm, ob es Python 3.12 installieren soll. Mit `j` bestätigen.
   - Wenn es danach fragt, den Claude-Schlüssel einfügen (Rechtsklick fügt ein) und Enter drücken.
     Der Schlüssel wird verschlüsselt gespeichert und kann nur unter Ihrem Windows-Benutzer
     gelesen werden.
3. Auf dem Desktop liegt jetzt **BMD-Buchungsvorschlag**. Im Ordner
   `Dokumente\BMD-Buchungsvorschlag\Beispielmandant` liegen vier erfundene Belege zum Ausprobieren.

## Einen Mandanten bearbeiten

1. Einen Ordner für den Mandanten anlegen, darin einen Unterordner `Belege`.
2. Die Belege in `Belege` ablegen: PDF mit Text, Foto als JPG oder PNG, oder Textdatei.
   Jede Datei darf höchstens 2 MB groß sein.
3. Die Vorgaben der Kanzlei als `kanzleivorgaben.md` in den Mandantenordner legen: Kontenplan,
   Steuercodes und Buchungssymbole laut Ihrer BMD-Importdefinition. Ein Muster liegt im
   Beispielmandanten. Fehlt die Datei, rät das Programm keine Konten, sondern schreibt die
   Rückfrage in die Prüfliste.
4. **BMD-Buchungsvorschlag** doppelklicken, den Mandantenordner wählen, Name und Periode bestätigen.
5. Nach einigen Minuten öffnet sich der Ergebnisordner `Ergebnis\<Periode>_<Datum-Uhrzeit>`.

## Was im Ergebnisordner liegt

| Datei | Inhalt |
|---|---|
| `buchungen.csv` | Importdatei für BMD, nur eindeutige Belege |
| `pruefliste.md` | Zusammenfassung, offene Belege mit Rückfrage, getroffene Annahmen |
| `nicht-lesbar.md` | nur wenn nötig: Dateien, die das Programm nicht lesen konnte |
| `belege\` | der gelesene Text jedes Belegs, zum Nachvollziehen |

Die Meldung am Ende sagt, ob `buchungen.csv` die Prüfung bestanden hat. Geprüft werden ohne KI:
Pflichtspalten, Datum, Dezimalkomma, Soll/Haben, Steuersatz, Steuer zum Bruttobetrag und
Doppelbuchungen. Steht dort **NICHT importieren**, die Datei nicht einlesen.

## Grenzen

- Gescannte PDFs ohne Text kann das Programm nicht lesen. Sie stehen in `nicht-lesbar.md`.
  Abhilfe: den Beleg als Foto (JPG) ablegen, dann liest ihn die Texterkennung von Windows.
- Steuercodes und Buchungssymbole hängen von Ihrer BMD-Installation ab. Vor dem ersten echten
  Mandanten einen Probeimport in eine Testmandantin machen.
- Die Belege werden zur Bearbeitung an Anthropic (Claude) übermittelt. Vor dem Einsatz mit echten
  Mandantendaten den Auftragsverarbeitungsvertrag mit Anthropic abschließen und die
  Verschwiegenheitspflicht prüfen.
- Es ist keine steuerliche Freigabe. Die Verantwortung für jede Buchung bleibt bei der Kanzlei.

## Wenn etwas nicht geht

| Meldung | Abhilfe |
|---|---|
| „Noch nicht eingerichtet“ | `Installieren.cmd` doppelklicken |
| „Kein Claude-Schlüssel gespeichert“ oder Fehler zur Anmeldung | `Installieren.cmd` erneut ausführen und den Schlüssel neu eingeben |
| „Im Ordner fehlt der Unterordner Belege“ | im Mandantenordner einen Ordner `Belege` anlegen |
| Ordner verschoben, Verknüpfung geht nicht mehr | `Installieren.cmd` im neuen Ordner erneut ausführen |

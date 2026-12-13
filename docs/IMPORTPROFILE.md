# CSV aus der Buchhaltung übernehmen

Ein Importprofil verbindet die Spalten eines festgelegten Exports mit der lokalen Forderungsprüfung. Ein Profil gilt für genau einen abgestimmten Exportaufbau. Es gibt keine automatische Verbindung zu einem Buchhaltungssystem. Die Übernahme einer vorbereiteten CSV setzt keine Zertifizierung durch BMD, RZL oder einen anderen Hersteller voraus. Eine solche Zertifizierung wird hier auch nicht zugesichert.

## Was die Buchhaltung vorbereitet

1. Einen vollständigen Bestand für **einen Mandanten und ausschließlich EUR** exportieren. Pro Beleg steht der aktuelle Restbetrag in einer Zeile. Keine Zwischen- oder Gesamtsummen, getrennten Teilzahlungen, negativen Salden oder unzugeordneten Gutschriften mitsenden.
2. Prüfen, ob strittige Forderungen und Mahnstopps in **getrennten, ausdrücklich befüllten Spalten** stehen. Fehlt eine der Angaben, muss die Buchhaltung den Export ergänzen. Ein leeres Feld bedeutet nicht automatisch „nein“.
3. Unnötige Daten vor dem Export entfernen. IBAN, Adressen, persönliche Ansprechpartner und interne Notizen werden für diesen Ablauf nicht benötigt. Der Originalexport bleibt eine schützenswerte Datei.
4. Eine einzeilige Kopfzeile mit 6 bis 128 eindeutigen Spalten verwenden. Der Import akzeptiert 1 bis 5.000 Datenzeilen und höchstens 2.000.000 Bytes je Eingabe und normalisierter Ausgabe. Trennzeichen sind Semikolon, Komma oder Tabulator. Ein Feld, das den Spaltentrenner enthält, in doppelte Anführungszeichen setzen.
5. Als UTF-8 mit oder ohne BOM speichern. Nur wenn das Quellsystem tatsächlich Windows-1252 liefert, ausdrücklich `cp1252` wählen. Es erfolgt kein automatischer Wechsel des Zeichensatzes.

## Standardformat

```csv
kunde;beleg;offen;faellig;zusage;strittig;mahnstopp;letzte_mahnung;waehrung
Musterbau GmbH;AR-100;1800,50;24.03.2026;;nein;ja;;EUR
```

Die Pflichtfelder sind `kunde`, `beleg`, `offen`, `faellig`, `strittig` und `mahnstopp`. `zusage` und `letzte_mahnung` dürfen fehlen oder leer bleiben. Datumsfelder verwenden `TT.MM.JJJJ` oder `JJJJ-MM-TT`. Bei vorliegender Spalte `waehrung` muss jede Zeile `EUR` enthalten. Ohne diese Spalte ist die Beschränkung auf EUR vorab am Export zu bestätigen.

Schalter akzeptieren `ja` und `nein` oder `true` und `false`. Groß- und Kleinschreibung sind dabei unerheblich. Belegnummern müssen auch bei unterschiedlicher Groß- und Kleinschreibung eindeutig bleiben. Bezahlte Belege mit Restbetrag null werden geprüft und danach in der offenen Liste ausgelassen.

## Beispiel eines abweichenden Exports

```csv
Debitor;Beleg-Nr.;Saldo;Fällig am;Strittig;Mahnsperre
Musterbau GmbH;AR-100;1.800,50;24.03.2026;nein;ja
```

Das zugehörige Profil ist ein JSON-Objekt. Im lokalen Arbeitsplatz steht es unter `profil` in `Arbeitsplatz.json`. Die übrigen Angaben des Arbeitsplatzes verwaltet die Anwendung.

```json
{
  "encoding": "utf-8-sig",
  "trennzeichen": ";",
  "dezimalzeichen": ",",
  "spalten": ["Debitor", "Beleg-Nr.", "Saldo", "Fällig am", "Strittig", "Mahnsperre"],
  "zuordnung": {
    "kunde": "Debitor",
    "beleg": "Beleg-Nr.",
    "offen": "Saldo",
    "faellig": "Fällig am",
    "strittig": "Strittig",
    "mahnstopp": "Mahnsperre"
  }
}
```

Im Beispiel muss die Vorschau **1.800,50 EUR offen und 0,00 EUR nachzufassen** ergeben. Die Buchhaltung bestätigt, dass „Debitor“ die gewünschte Kundenbezeichnung und „Saldo“ tatsächlich den offenen Restbetrag dieser Rechnung enthält.

### Beträge und Schalter kontrollieren

| `dezimalzeichen` | Zulässige Beispiele | Bedeutung |
|---|---|---|
| `standard` | `1800`, `1800.50`, `1800,50` | Ohne Tausendertrennzeichen |
| `,` | `1800,50`, `1.800,50`, `1.800` | Komma für Cent, Punkt für Tausender |
| `.` | `1800.50`, `1,800.50`, `1,800` | Punkt für Cent, Komma für Tausender |

Bei vorbereiteten Fremdexporten ist Komma der Vorschlagswert. Er wird allein aus der Art der Kopfzeile vorgeschlagen. **Vor Aktivierung das Zahlenformat am Quellsystem prüfen.** Ein einzelner Betrag wie `1.800` ist ohne vereinbartes Format mehrdeutig. Beträge dürfen höchstens zwölf Vorkommastellen und zwei Nachkommastellen enthalten. Das Programm rundet keine zusätzlichen Stellen weg.

Bei abweichenden Kennzeichen kann der Betreiber im Profil eine explizite Zuordnung ergänzen, nachdem die Bedeutung im Quellsystem bestätigt wurde. Das folgende Beispiel setzt eine passende Kodierung voraus.

```json
{
  "schalter": {
    "strittig": {"1": "ja", "0": "nein"},
    "mahnstopp": {"J": "ja", "N": "nein"}
  }
}
```

Für ein konfiguriertes Feld gelten ausschließlich die aufgeführten Werte. Beide Schalterzustände müssen abgedeckt sein. Leere und unbekannte Werte sperren den Import.

## Vorschau und Wiederholung

Der Profilvorschlag nutzt ausschließlich Spaltenüberschriften. Unbekannte Überschriften erscheinen als Positionsnummern, etwa `#7` für die siebte Spalte. Das Profil enthält dann zusätzlich `kopf_sha256` für die Prüfung aller Spaltennamen. Bei ungekannten Feldern die Originalüberschrift **lokal** mit der Position abgleichen und die Zuordnung vor Freigabe bestätigen. Ein Quellfeld darf nur einem Ziel dienen. Bekannte Felder wie Mahnstopp, Zusage und Währung dürfen nicht umgedeutet oder ausgelassen werden.

Für die erste Abnahme mindestens einen strittigen Posten, einen Mahnstopp, eine Teilzahlung und einen bezahlten Beleg prüfen. Die Anzahl offener Belege und den gesamten Restbetrag mit der Buchhaltung abstimmen. Erst danach den Arbeitsplatz aktivieren.

Bereits eine verschobene, ergänzte, umbenannte oder entfernte Spalte stoppt die Übernahme mit dem bestehenden Profil. Bei einer Änderung den Lauf anhalten, den ursprünglichen Export wiederherstellen oder den neuen Aufbau in einem getrennten Testordner fachlich prüfen. Keine Mahnstopps ergänzen, um eine Fehlermeldung zu umgehen. Den bisherigen Arbeitsplatz und seine Historie erhalten.

## Für die lokale Integration

`betrieb.importer.profil_vorschlag(data, encoding="utf-8-sig")` liefert das JSON-kompatible Profil. `betrieb.importer.normalisieren(data, profil)` gibt eine UTF-8-kompatible Zeichenkette mit Semikolon als Spaltentrenner zurück. Ohne Profil akzeptiert die Funktion nur das Standardlayout. Die fachliche Stichtagsprüfung erfolgt anschließend über `agentkit.risiko.forderungen.pruefen(text, stichtag)`. Die [Regeln für die Tagesliste](FORDERUNGEN.md) gelten auch nach dem Import.

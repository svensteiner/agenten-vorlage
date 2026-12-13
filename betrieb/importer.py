"""Lokale, zustandslose Übernahme vorbereiteter EUR-Posten. Keine Anbieterzertifizierung."""
from __future__ import annotations

import csv
from datetime import date
import hashlib
import io
import json
import re
import unicodedata

_PFLICHT = {"kunde", "beleg", "offen", "faellig", "strittig", "mahnstopp"}
_FELDER = ("kunde", "beleg", "offen", "faellig", "zusage", "strittig", "mahnstopp", "letzte_mahnung", "waehrung")
_PROFIL = {"encoding", "trennzeichen", "dezimalzeichen", "spalten", "zuordnung"}
_BOOL = {"ja": "ja", "true": "ja", "nein": "nein", "false": "nein"}
_ALIASE = {
    "kunde": ("Debitor", "Debitorenname", "Debitor Name", "Kundenname", "Kunde Name", "Kundenbezeichnung"),
    "beleg": ("Belegnummer", "Beleg Nr.", "Rechnungsnummer", "Rechnung Nr.", "Rechnungs Nr.",
              "Re Nr.", "Fakturanummer"),
    "offen": ("Offener Betrag", "Betrag offen", "Offener Betrag EUR", "Offener Betrag in EUR", "Offen EUR",
              "Restbetrag", "Restbetrag EUR", "Saldo", "Saldo EUR", "OP Saldo"),
    "faellig": ("Fällig am", "Fälligkeit", "Fälligkeitsdatum", "Nettofälligkeit", "Zahlungsziel am"),
    "zusage": ("Zahlungszusage", "Zahlungszusage bis", "Zusage bis", "Zugesagt für"),
    "strittig": ("Streitfall", "Reklamation", "Bestritten", "In Klärung"),
    "mahnstopp": ("Mahnsperre", "Mahnstop", "Mahnsperre aktiv", "Gesperrt für Mahnung"),
    "letzte_mahnung": ("Letzte Mahnung am", "Letztes Mahndatum", "Datum letzte Mahnung"),
    "waehrung": ("Währung", "Währungscode", "Waehrungscode", "Currency", "WHG"),
}


def _key(text):
    text = unicodedata.normalize("NFC", text).casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    return re.sub(r"[ ._()-]", "", text.replace("€", "eur"))


_NAMEN = {_key(label): field for field, names in _ALIASE.items() for label in (field, *names)}


def _text(data, encoding):
    if not isinstance(data, bytes) or not 0 < len(data) <= 2_000_000 or b"\0" in data:
        raise ValueError("Eine nicht leere CSV mit höchstens 2 MB ohne Nullbytes exportieren.")
    if encoding not in ("utf-8-sig", "cp1252") or encoding == "cp1252" and data.startswith(b"\xef\xbb\xbf"):
        raise ValueError("UTF-8 verwenden oder Windows-1252 ausdrücklich im Importprofil wählen.")
    try:
        return data.decode(encoding)
    except UnicodeError:
        raise ValueError("Zeichensatz prüfen. UTF-8 oder ausdrücklich Windows-1252 verwenden.") from None


def _reader(text, sep):
    if sep not in (";", ",", "\t"):
        raise ValueError("Semikolon, Komma oder Tabulator als Spaltentrenner festlegen.")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True)
    try:
        columns = next(reader, [])
    except csv.Error:
        raise ValueError("CSV-Kopf prüfen und Anführungszeichen paarweise setzen.") from None
    if (not 6 <= len(columns) <= 128 or reader.line_num != 1
            or any(not c.strip() or len(c) > 100 or not c.isprintable() for c in columns)
            or len({_key(c) for c in columns}) != len(columns)):
        raise ValueError("Eine einzeilige Kopfzeile mit 6 bis 128 eindeutigen Spalten angeben.")
    return reader, columns


def _fingerprint(columns):
    return hashlib.sha256(json.dumps(columns, ensure_ascii=False).encode("utf-8")).hexdigest()


def _vorschlag(columns, sep, encoding):
    names, mapping = [], {}
    for number, name in enumerate(columns, 1):
        field = _NAMEN.get(_key(name))
        if field in mapping:
            raise ValueError("Mehrdeutige Spalten entfernen oder die Exportüberschriften eindeutig benennen.")
        if field:
            mapping[field] = name
        names.append(name if field else f"#{number}")
    if not mapping:
        raise ValueError("Keine bekannte Kopfzeile gefunden. Spalten im Export prüfen.")
    standard = all(name.strip().lower() in _FELDER for name in columns)
    profile = {"encoding": encoding, "trennzeichen": sep, "dezimalzeichen": "standard" if standard else ",",
               "spalten": names, "zuordnung": mapping}
    if names != columns:
        profile["kopf_sha256"] = _fingerprint(columns)
    return profile


def profil_vorschlag(data: bytes, encoding="utf-8-sig") -> dict:
    """Nur die erste Zeile auswerten. Unbekannte Überschriften durch Positionsnummern ersetzen."""
    text = _text(data, encoding)
    first = io.StringIO(text, newline="").readline()
    candidates = []
    for sep in (";", ",", "\t"):
        try:
            _, columns = _reader(first, sep)
        except ValueError:
            continue
        candidates.append((columns, sep))
    if len(candidates) != 1:
        raise ValueError("CSV-Kopf prüfen. Ein Trennzeichen und eindeutige Spalten verwenden.")
    return _vorschlag(*candidates[0], encoding)


def _schalter(config):
    if not isinstance(config, dict) or not config.keys() <= {"strittig", "mahnstopp"}:
        raise ValueError("Schalter nur für strittig und mahnstopp konfigurieren.")
    flags = {"strittig": _BOOL, "mahnstopp": _BOOL}
    for field, codes in config.items():
        if (not isinstance(codes, dict) or not 2 <= len(codes) <= 16
                or any(not isinstance(k, str) or not k.strip() or len(k) > 24 or k.strip() != k
                       or v not in ("ja", "nein") for k, v in codes.items())
                or set(codes.values()) != {"ja", "nein"}):
            raise ValueError("Für jeden Schalter eindeutige nicht leere Werte für ja und nein festlegen.")
        flags[field] = {k.casefold(): v for k, v in codes.items()}
        if len(flags[field]) != len(codes) or any(_BOOL.get(k, v) != v for k, v in flags[field].items()):
            raise ValueError("Widersprüchliche Schalterwerte im Profil korrigieren.")
    return flags


def _mapping(profile, columns):
    names, mapping = profile["spalten"], profile["zuordnung"]
    if (not isinstance(names, list) or not all(isinstance(s, str) for s in names)
            or not isinstance(mapping, dict) or not _PFLICHT <= mapping.keys() <= set(_FELDER)
            or not all(isinstance(s, str) and s in names for s in mapping.values())
            or len(set(mapping.values())) != len(mapping)):
        raise ValueError("Pflichtfelder einschließlich strittig und mahnstopp je einer eigenen Spalte zuordnen.")
    if "kopf_sha256" in profile:
        if profile["kopf_sha256"] != _fingerprint(columns):
            raise ValueError("CSV-Spalten geändert. Kopfzeile und Profil neu abgleichen.")
        expected = [n if _key(n) in _NAMEN else f"#{i}" for i, n in enumerate(columns, 1)]
    else:
        expected = columns
    if names != expected:
        raise ValueError("Reihenfolge und Namen aller CSV-Spalten mit dem freigegebenen Profil abgleichen.")
    for name, actual in zip(names, columns):
        field = _NAMEN.get(_key(actual))
        if field and mapping.get(field) != name:
            raise ValueError("Eine bekannte Spalte fehlt oder ist falsch zugeordnet. Zuordnung prüfen.")
    return {f: names.index(mapping[f]) for f in _FELDER if f in mapping}


def _geld(raw, decimal):
    if decimal == "standard":
        if not re.fullmatch(r"[0-9]{1,12}(?:[.,][0-9]{1,2})?", raw):
            raise ValueError("Standardbeträge ohne Gruppierung und mit höchstens zwei Nachkommastellen angeben.")
        raw = raw.replace(",", ".")
    else:
        group = "." if decimal == "," else ","
        integer, _, fraction = raw.partition(decimal)
        if not re.fullmatch(r"[0-9]{1,12}|[1-9][0-9]{0,2}(?:" + re.escape(group) + r"[0-9]{3}){1,3}", integer):
            raise ValueError("Nicht negativen Betrag und Tausendertrennzeichen im Profil prüfen.")
        if decimal in raw and not re.fullmatch("[0-9]{1,2}", fraction):
            raise ValueError("Dezimalzeichen prüfen und höchstens zwei Nachkommastellen verwenden.")
        raw = integer.replace(group, "") + "." + fraction
    integer, _, fraction = raw.partition(".")
    return f"{int(integer)}.{fraction.ljust(2, '0')}"


def _datum(raw):
    if re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", raw):
        raw = "-".join(reversed(raw.split(".")))
    if re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        try:
            return date.fromisoformat(raw).isoformat()
        except ValueError:
            pass
    raise ValueError("Datumsfelder im Format TT.MM.JJJJ oder JJJJ-MM-TT exportieren.")


def _posten(row, decimal, flags, seen):
    for field in ("kunde", "beleg"):
        row[field] = unicodedata.normalize("NFC", row[field])
    if not 1 <= len(row["kunde"]) <= 160 or not row["kunde"].isprintable():
        raise ValueError("Kunde muss 1 bis 160 druckbare Zeichen enthalten.")
    beleg = row["beleg"]
    if (not 1 <= len(beleg) <= 64 or not beleg[0].isalnum()
            or not all(c.isalnum() or c in " ./_-" for c in beleg) or beleg.upper() in seen):
        raise ValueError("Gültige, eindeutige Belegnummer für jede Zeile angeben.")
    seen.add(beleg.upper())
    if row.get("waehrung", "EUR") != "EUR":
        raise ValueError("Ausschließlich EUR-Posten exportieren und Währung prüfen.")
    row["offen"] = _geld(row["offen"], decimal)
    for field in ("faellig", "zusage", "letzte_mahnung"):
        if field == "faellig" or row.get(field):
            row[field] = _datum(row[field])
    for field, codes in flags.items():
        code = row[field].casefold()
        if code not in codes:
            raise ValueError("Strittig und Mahnstopp vollständig exportieren und Schalterwerte prüfen.")
        row[field] = codes[code]


def normalisieren(data: bytes, profil: dict | None = None) -> str:
    """Überführt eine geprüfte Spaltenbelegung in das EUR-Standardformat ohne weitere Ausgabefelder."""
    if profil is None:
        profil = profil_vorschlag(data)
        if profil["dezimalzeichen"] != "standard":
            raise ValueError("Vorbereiteten Export zuerst mit einem geprüften Importprofil verbinden.")
    if (not isinstance(profil, dict) or not _PROFIL <= profil.keys() <= _PROFIL | {"schalter", "kopf_sha256"}
            or profil["dezimalzeichen"] not in (",", ".", "standard")):
        raise ValueError("Profilfelder und Dezimalzeichen prüfen.")
    reader, columns = _reader(_text(data, profil["encoding"]), profil["trennzeichen"])
    mapping = _mapping(profil, columns)
    flags = _schalter(profil.get("schalter", {}))
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(mapping), delimiter=";", lineterminator="\n")
    writer.writeheader()
    seen = set()
    try:
        for values in reader:
            if not values or len(values) == 1 and not values[0].strip():
                continue
            if len(seen) >= 5000:
                raise ValueError("Höchstens 5000 Datenzeilen exportieren.")
            if len(values) != len(columns):
                raise ValueError("Spaltenzahl und Trennzeichen mit dem Profil abgleichen.")
            row = {field: values[pos].strip() for field, pos in mapping.items()}
            _posten(row, profil["dezimalzeichen"], flags, seen)
            writer.writerow(row)
    except csv.Error:
        raise ValueError(f"CSV-Zeile {reader.line_num} auf ungewöhnliche Größe und Anführungszeichen prüfen.") from None
    except ValueError as exc:
        raise ValueError(f"CSV-Zeile {reader.line_num}. {exc}") from None
    if not seen:
        raise ValueError("Mindestens eine Datenzeile exportieren.")
    result = output.getvalue()
    if len(result.encode()) > 2_000_000:
        raise ValueError("Der normalisierte Export überschreitet 2 MB. Datenbestand verkleinern.")
    return result

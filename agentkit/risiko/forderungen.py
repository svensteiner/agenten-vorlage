"""Offene EUR-Posten eines Mandanten zum Stichtag ordnen. Keine Nachrichten versenden."""
from __future__ import annotations

import csv
from datetime import date
from decimal import Context, Decimal, localcontext
import io
import re
import unicodedata

from ..mcp import Fehler

_PFLICHT = {"kunde", "beleg", "offen", "faellig", "strittig", "mahnstopp"}
_OPTIONAL = {"zusage", "letzte_mahnung", "waehrung"}
_BOOL = {"ja": True, "true": True, "nein": False, "false": False}
_RANG = {"nachfassen": 1, "klaeren": 2, "zusage": 3, "warten": 4}


def _datum(value: str, feld: str) -> date:
    if isinstance(value, str):
        if re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", value):
            value = "-".join(reversed(value.split(".")))
        if re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            try:
                return date.fromisoformat(value)
            except ValueError:
                pass
    raise Fehler(f"{feld} muss ein gültiges Datum im Format JJJJ-MM-TT oder TT.MM.JJJJ sein.")


def _aktion(tag, faellig, zusage, letzte, strittig, stopp):
    if strittig or stopp:
        if strittig and stopp:
            return "klaeren", "Forderung strittig und Mahnstopp aktiv."
        return "klaeren", "Forderung strittig." if strittig else "Mahnstopp aktiv."
    if faellig >= tag:
        return "warten", "Zahlungsziel noch nicht überschritten."
    if zusage and zusage >= tag:
        return "zusage", "Zahlungszusage abwarten."
    if letzte and (tag - letzte).days < 7:
        return "warten", "Letzte Mahnung liegt weniger als sieben Tage zurück."
    return "nachfassen", "Zahlungszusage verstrichen." if zusage else "Zahlungsziel überschritten."


def _lesen(row, tag, gesehen):
    kunde = unicodedata.normalize("NFC", row["kunde"])
    beleg = unicodedata.normalize("NFC", row["beleg"])
    if not 1 <= len(kunde) <= 160 or not kunde.isprintable():
        raise Fehler("Kunde muss 1 bis 160 druckbare Zeichen enthalten.")
    if (not 1 <= len(beleg) <= 64 or not beleg[0].isalnum()
            or not all(c.isalnum() or c in " ./_-" for c in beleg)):
        raise Fehler("Belegnummer fehlt oder hat ein unzulässiges Format.")
    nummer = beleg.upper()
    if nummer in gesehen:
        raise Fehler("Doppelte Belegnummer. Pro Beleg nur einen Restbetrag angeben.")
    gesehen.add(nummer)
    if row.get("waehrung", "EUR") != "EUR":
        raise Fehler("Nur EUR-Posten sind zulässig.")
    if not re.fullmatch(r"[0-9]{1,12}(?:[.,][0-9]{1,2})?", row["offen"]):
        raise Fehler("Offen muss ein nicht negativer EUR-Betrag mit höchstens zwei Nachkommastellen sein.")
    betrag = Decimal(row["offen"].replace(",", "."))
    faellig = _datum(row["faellig"], "Fälligkeit")
    zusage = _datum(row["zusage"], "Zusage") if row.get("zusage") else None
    letzte = _datum(row["letzte_mahnung"], "Letzte Mahnung") if row.get("letzte_mahnung") else None
    if letzte and letzte > tag:
        raise Fehler("Letzte Mahnung liegt nach dem Stichtag.")
    try:
        strittig, stopp = (_BOOL[row[k].lower()] for k in ("strittig", "mahnstopp"))
    except KeyError:
        raise Fehler("Strittig und Mahnstopp jeweils mit ja, nein, true oder false angeben.") from None
    if not betrag:
        return None
    aktion, grund = _aktion(tag, faellig, zusage, letzte, strittig, stopp)
    entwurf = None
    if aktion == "nachfassen":
        euro = format(betrag, ".2f").replace(".", ",")
        datum = ".".join(reversed(tag.isoformat().split("-")))
        entwurf = (f"Guten Tag,\n\nzu Beleg {beleg} sind in unseren Unterlagen zum {datum} "
                   f"noch {euro} EUR offen. Können Sie uns bitte den aktuellen Zahlungsstand mitteilen? "
                   "Falls Sie bereits bezahlt haben, gleichen wir den Eingang gerne ab.\n\nVielen Dank.")
    return {"kunde": kunde, "beleg": beleg, "offen": format(betrag, ".2f"), "faellig": faellig.isoformat(),
            "zusage": zusage.isoformat() if zusage else None, "aktion": aktion, "grund": grund, "entwurf": entwurf}


def _sortierung(p):
    rank = 0 if p["aktion"] == "nachfassen" and p["zusage"] else _RANG[p["aktion"]]
    return rank, -Decimal(p["offen"]), p["beleg"].upper()


def pruefen(content: str, stichtag: str) -> dict:
    """Prüft einen vollständigen Bestand. Erst nach Validierung aller Zeilen Beträge zusammenfassen."""
    tag = _datum(stichtag, "Stichtag")
    if not isinstance(content, str) or not content or len(content) > 2_000_000 or "\0" in content:
        raise Fehler("CSV fehlt, ist ungültig oder überschreitet zwei Millionen Zeichen.")
    stream = io.StringIO(content.removeprefix("\ufeff"), newline="")
    delimiter = ";" if ";" in stream.readline() else ","
    stream.seek(0)
    reader = csv.reader(stream, delimiter=delimiter, strict=True)
    posten = []
    gesehen = set()
    try:
        header = [k.strip().lower() for k in next(reader, [])]
        fields = set(header)
        if len(header) != len(fields) or not _PFLICHT <= fields <= _PFLICHT | _OPTIONAL:
            raise Fehler("CSV-Kopf prüfen. Pflichtspalten sind kunde, beleg, offen, faellig, strittig und mahnstopp.")
        for values in reader:
            if not values or len(values) == 1 and not values[0].strip():
                continue
            if len(gesehen) >= 5000:
                raise Fehler("Höchstens 5000 Posten pro Prüfung.")
            if len(values) != len(header):
                raise Fehler("Anzahl der CSV-Felder stimmt nicht mit der Kopfzeile überein.")
            row = {k: v.strip() for k, v in zip(header, values)}
            item = _lesen(row, tag, gesehen)
            if item:
                posten.append(item)
        if not gesehen:
            raise Fehler("Mindestens eine Datenzeile angeben.")
    except csv.Error as exc:
        raise Fehler(f"CSV-Zeile {reader.line_num} ist ungültig.") from exc
    except Fehler as exc:
        raise Fehler(f"CSV-Zeile {reader.line_num}: {exc}") from exc
    with localcontext(Context(prec=28)):
        posten.sort(key=_sortierung)
        offen = sum((Decimal(p["offen"]) for p in posten), Decimal(0))
        nachfassen = sum((Decimal(p["offen"]) for p in posten if p["aktion"] == "nachfassen"), Decimal(0))
    return {"stichtag": tag.isoformat(), "offen": format(offen, ".2f"), "nachfassen": format(nachfassen, ".2f"),
            "anzahl": len(posten), "posten": posten}

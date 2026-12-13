"""Read-only AT business checks. Registry access needs an independent operator configuration."""
from datetime import date
import hashlib
import json
import os
from pathlib import Path

from .. import erechnung
from ..mcp import Fehler, bounded_read, inside, path
from . import auftrag, eingang, insolvenz

FORMS = ("GmbH", "AG", "FlexCo", "FlexKapG")
TOOLS = [
    {"name": name, "description": description,
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["datei"],
                     "properties": {"datei": {"type": "string", "description": "Vollständiger absoluter Dateipfad"}}}}
    for name, description in (
        ("eingang_pruefen", "Österreichische E-Rechnung (XML) prüfen. Nutzt lieferant.json und bisher.json daneben. "
         "Liefert Auffälligkeiten, keine Zahlungsfreigabe."),
        ("auftrag_pruefen", "B2B-Auftrag oder geplante Ausgangsrechnung aus einer JSON-Datei prüfen. "
         "Liefert EUR-Beträge, Risiken und Rückfragen. Keine Vertragsentscheidung."),
    )
]


TOOLS.append({"name": "forderungen_pruefen",
              "description": "EUR-Posten aus UTF-8-CSV für einen Stichtag prüfen. Liefert Aktionen und Entwürfe.",
              "inputSchema": {"type": "object", "additionalProperties": False, "required": ["datei", "stichtag"],
                              "properties": {"datei": {"type": "string", "description": "Absoluter CSV-Pfad"},
                                             "stichtag": {"type": "string", "description": "JJJJ-MM-TT"}}}})


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise Fehler("Doppelte JSON-Felder sind nicht erlaubt.")
        result[key] = value
    return result


def _read(source, kind=dict):
    try:
        value = json.loads(bounded_read(source, 2_000_000).decode("utf-8-sig"), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise Fehler("Ungültige JSON-Datei oder doppelte Felder.") from exc
    if not isinstance(value, kind):
        raise Fehler("Falsches JSON-Format.")
    return value


def _key(value):
    return "".join(str(value or "").casefold().split())


def _trusted(root, company):
    filename = os.environ.get("AGENTKIT_PARTNERDATEI")
    if not filename:
        return None
    target = Path(filename)
    if target.drive.startswith("\\\\"):
        raise Fehler("Lokale Partnerdatei erforderlich.")
    if not target.is_absolute() or target.resolve().is_relative_to(root) or target.is_symlink():
        raise Fehler("Partnerdatei muss außerhalb der Arbeitsfreigabe liegen.")
    config = _read(target)
    if (config.get("mandant") != company.get("mandant") or not company.get("mandant")
            or config.get("ordner") != str(root)):
        raise Fehler("Mandant oder freigegebener Arbeitsordner stimmt nicht mit dem Partnerstamm überein.")
    partners = config.get("partner")
    if not isinstance(partners, list) or not all(isinstance(p, dict) for p in partners):
        raise Fehler("Partnerliste fehlt.")
    found = [p for p in partners if p.get("rechtsform") in FORMS and all(
        isinstance(p.get(k), str) and _key(p[k]) and _key(p[k]) == _key(company.get(k))
        for k in ("name", "firmenbuchnummer", "rechtsform", "uid"))]
    if len(found) != 1:
        raise Fehler("Keine eindeutige Übereinstimmung mit dem freigegebenen Partnerstamm.")
    return found[0]


def _registers(partner, day):
    missing = {"status": "nicht_verfuegbar", "grund": "Keine freigegebene aktuelle Registerabfrage."}
    if not partner or day != date.today().isoformat():
        return dict(missing), dict(missing)
    from . import uid
    return uid.pruefen(partner["uid"], partner["name"]), insolvenz.pruefen(partner["firmenbuchnummer"], day)


def call(name, arguments):
    source = path(arguments.get("datei"), "datei")
    root = Path(os.environ.get("AGENTKIT_ROOT") or source.parent).resolve()
    if name == "forderungen_pruefen":
        from .tageslauf import auswerten
        return auswerten(root, source, arguments.get("stichtag"))
    data = bounded_read(source, 8_000_000)
    additional = {}
    if name == "eingang_pruefen":
        if source.suffix.lower() != ".xml":
            raise Fehler("Eine strukturierte XML-Rechnung angeben.")
        doc = erechnung.lesen({"datei": str(source)})
        file = inside(root, source.with_name("lieferant.json"))
        company = _read(file) if file.exists() else {}
        prior = inside(root, source.with_name("bisher.json"))
        history = _read(prior, list) if prior.exists() else None
        partner = _trusted(root, company)
        master = partner if partner else company
        local = eingang.pruefen(doc, master, history)
        day = date.today().isoformat()
        additional = {"partner": master, "vorbestand": history}
        if (not isinstance(master.get("kunde"), dict) or not master.get("kunde") or any(_key(doc[side].get(field)) != _key(ref.get(field))
                for side, ref in (("lieferant", master), ("kunde", master.get("kunde", {})))
                for field in ("name", "uid")) or local["status"] == "gesperrt"):
            partner = None
    elif name == "auftrag_pruefen":
        company = _read(source)
        if company.get("rechtsform") not in FORMS or not all(
                isinstance(company.get(k), str) and company[k].strip() for k in ("mandant", "name")):
            raise Fehler("Nur eindeutig zugeordnete B2B-Kapitalgesellschaften mit Mandant und Firma prüfen.")
        partner = _trusted(root, company)
        request = {k: v for k, v in company.items() if k not in ("mandant", "name", "rechtsform", "uid")}
        if partner and partner.get("kreditrahmen") != request.get("kreditrahmen"):
            raise Fehler("Kreditrahmen mit dem Partnerstamm abgleichen.")
        try:
            local = auftrag.pruefen(**request)
        except TypeError as exc:
            raise Fehler("Pflichtfelder und Feldnamen des Auftrags prüfen.") from exc
        day = local["stichtag"]
    else:
        raise Fehler("Unbekannte Prüfung.")
    if bounded_read(source, 8_000_000) != data:
        raise Fehler("Eingabedatei wurde während der Prüfung geändert.")
    supporting = json.dumps(additional, sort_keys=True, ensure_ascii=True).encode()
    vat, court = _registers(partner, day)
    status = local["status"]
    if court["status"] == "treffer" or vat["status"] in ("abweichung", "ungueltig"):
        status = "gesperrt"
    elif status != "gesperrt" and (court["status"] != "kein_treffer" or vat["status"] != "bestaetigt"):
        status = "offen"
    return {"status": status, "lokal": local, "uid_register": vat, "insolvenzdatei": court,
            "zusatzdaten_sha256": hashlib.sha256(supporting).hexdigest(),
            "stichtag": day, "eingabe_sha256": hashlib.sha256(data).hexdigest(),
            "hinweis": "Nur Vorprüfung. Keine automatische Entscheidung. Fehlende Auskünfte bleiben offen. "
                       "Ein fehlender Treffer ist kein Nachweis der Zahlungsfähigkeit."}

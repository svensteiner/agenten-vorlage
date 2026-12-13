"""Aktuelle Veröffentlichungen zur bestätigten österreichischen Firmenbuchnummer.

Quelle und Zugang
    BMJ, https://www.bmj.gv.at/service/weiterverwendung-von-informationen.html
    BRZ, IWG-Schnittstelle Insolvenzdatei 09.02.2021, Abschnitte 3 und 4
    https://kundmachungen.justiz.gv.at/edikte/km/kmhlp05.nsf/attachments/iwg-Informationsweiterverwendungsgesetz-EdiktsdateiundListen/%24file/IWG-Schnittstellenbeschreibung-ID-2021-02-09_v_1.pdf

Nur nach IWG-Vereinbarung, mit eigener BMJ/BRZ-Kennung und nach Abnahme des
Zugangs (HTTP Basic über TLS), der Feldformate und der Leerantwort aktivieren.
Im lokalen Prozess AGENTKIT_IWG_USER, AGENTKIT_IWG_PASSWORD und explizit
AGENTKIT_IWG_AKTIV=1 setzen. Ohne Aktivierung bleibt die Prüfung offline.
Der Aufrufer muss die FN und Rechtsform aus zuverlässigen Stammdaten bestätigen.

Es werden keine Edikte, Aktenzeichen oder Personen ausgegeben oder gespeichert.
Der Stand bezeichnet den lokalen Abfragetag. Die Justiz publiziert auch nach
Verfahrensende und löscht Einträge. Ein Treffer verlangt fachliche Sichtung.
Die Abfrage trifft keine Aussage über Zahlungsfähigkeit oder Kreditfreigabe.
"""
from __future__ import annotations

import base64
from datetime import date, datetime, timezone
from http.client import HTTPException, HTTPSConnection
import json
import os
import re
from urllib.parse import quote, urlencode

_HOST = "iwg.justiz.gv.at"
_BASE = "/edikte/id/idiwg8.nsf/api/data/"
_SOURCE = "BMJ/BRZ IWG Insolvenzdatei (AT)"
_LIMIT = 1_000_000


def _fn(value):
    if not isinstance(value, str) or len(value) > 16:
        return None
    match = re.fullmatch(r"(?:FN *)?([0-9]{1,6}) *([a-z])", value, re.ASCII | re.I)
    return str(int(match[1])) + match[2].lower() if match and int(match[1]) else None


def _day(value):
    if type(value) is date:
        return value
    if isinstance(value, str) and re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError
    return result


def _get(path, auth):
    # Fixed origin only. Never follow links or forward credentials to a redirect.
    conn = HTTPSConnection(_HOST, timeout=5)
    try:
        conn.request("GET", _BASE + path, headers={"Authorization": auth, "Accept": "application/json",
                                                  "Cache-Control": "no-cache, no-store"})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError
        if response.getheader("Content-Type", "").partition(";")[0].strip().lower() != "application/json":
            raise ValueError
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique), response.getheader("Content-Range")
    finally:
        conn.close()


def _lookup(fn, auth):
    forms = [fn, fn[:-1] + " " + fn[-1], "FN " + fn, "FN " + fn[:-1] + " " + fn[-1]]
    query = " OR ".join(f'([Schuldner_Akt_FBNr]="{value}")' for value in forms)
    params = urlencode({"search": query, "sortcolumn": "AZKey", "start": 0, "count": 5,
                        "entrycount": "true"}, quote_via=quote)
    entries, span = _get("collections/name/All?" + params, auth)
    if not isinstance(entries, list):
        raise ValueError
    if not entries:
        if span not in ("items */0", "items 0--1/0", "items 0-0/0"):
            raise ValueError
        return False
    if len(entries) > 5 or span != f"items 0-{len(entries) - 1}/{len(entries)}":
        raise ValueError
    seen = set()
    for entry in entries:
        uid = entry.get("@unid") if isinstance(entry, dict) else None
        if (not isinstance(uid, str) or not re.fullmatch("[a-fA-F0-9]{32}", uid)
                or uid.upper() in seen or entry.get("@form") != "Edikt"):
            raise ValueError
        seen.add(uid.upper())
        doc, _ = _get("documents/unid/" + uid, auth)
        if (not isinstance(doc, dict) or doc.get("@unid") != uid
                or _fn(doc.get("Schuldner_Akt_FBNr")) != fn):
            raise ValueError
    return True


def pruefen(firmenbuchnummer: str, stichtag: date | str) -> dict:
    """Read current publications. Only an explicit, complete empty result means kein_treffer."""
    result = {"quelle": _SOURCE, "stand": None, "abgerufen_am": None, "status": "unklar"}
    fn = _fn(firmenbuchnummer)
    if not fn:
        return {**result, "grund": "Firmenbuchnummer mit Prüfbuchstaben bestätigen."}
    day = _day(stichtag)
    if day != date.today():
        return {**result, "grund": "Nur für den heutigen lokalen Stichtag abfragbar."}
    user = os.environ.get("AGENTKIT_IWG_USER", "")
    password = os.environ.get("AGENTKIT_IWG_PASSWORD", "")
    if (os.environ.get("AGENTKIT_IWG_AKTIV") != "1" or not user.strip()
            or ":" in user or not password.strip()):
        return {**result, "status": "nicht_verfuegbar", "grund": "Kein aktivierter BMJ-Zugang."}
    try:
        auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        found = _lookup(fn, auth)
    except (HTTPException, OSError):
        return {**result, "status": "nicht_verfuegbar", "grund": "Erreichbarkeit und Berechtigung prüfen."}
    except (ValueError, RecursionError):
        return {**result, "grund": "Antwort unvollständig oder Zuordnung uneindeutig. Manuell prüfen."}
    if day != date.today():
        return {**result, "grund": "Datumswechsel während der Abfrage. Bitte erneut prüfen."}
    result.update(stand=day.isoformat(), abgerufen_am=datetime.now(timezone.utc).isoformat())
    if found:
        return {**result, "status": "treffer", "grund": "Veröffentlichung zur FN fachlich prüfen."}
    return {**result, "status": "kein_treffer", "grund": "Keine Veröffentlichung über die FN-Suche gefunden."}

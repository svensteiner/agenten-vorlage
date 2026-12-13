"""FinanzOnline UID-Abfrage, Stufe 2, für bestätigte inländische B2B-Kapitalgesellschaften.

Der Aufrufer muss Rechtsform und Berechtigung vorab aus dem Stamm prüfen.
Keine personenbezogenen Abfragen. Nur die UID geht an FinanzOnline, der
Namensvergleich bleibt lokal. Kein Adressabgleich und kein Belegersatz.
Den Nachweis aus der FinanzOnline-Databox gesondert sichern. Keine Wiederholung
bei Fehlern. Laut BMF maximal zwei Abrufe je UID und Teilnehmer pro Tag.

Voraussetzung ist ein eigener FinanzOnline-Webservicebenutzer. Nur im
ausführenden Prozess AGENTKIT_FON_AKTIV=1 setzen, dazu AGENTKIT_FON_TID,
AGENTKIT_FON_BENID, AGENTKIT_FON_PIN, AGENTKIT_FON_HERSTELLERID und
AGENTKIT_FON_UID (eigene UID). Schnittstellen und Rückgabecodes siehe
https://finanzonline.bmf.gv.at/fonuid/ws/uidAbfrageService.wsdl
https://finanzonline.bmf.gv.at/fonws/ws/sessionService.wsdl
https://www.bmf.gv.at/dam/jcr%3Ae6acfe5b-f4a5-44f6-8a57-28256efdb850/BMF_UID_Abfrage_Webservice_2.pdf
"""
from __future__ import annotations

from datetime import datetime, timezone
from http.client import HTTPException, HTTPSConnection
import os
import re
import unicodedata
from xml.etree import ElementTree as ET

from ..erechnung import uid_pruefen

_HOST = "finanzonline.bmf.gv.at"
_SOAP = "{http://schemas.xmlsoap.org/soap/envelope/}"
_SESSION = "{https://finanzonline.bmf.gv.at/fon/ws/session}"
_QUERY = "{https://finanzonline.bmf.gv.at/fon/ws/uidAbfrage}"
_LIMIT = 65536
_SOURCE = "BMF FinanzOnline UID-Abfrage Stufe 2"


def _request(action, fields):
    query = action == "uidAbfrage"
    namespace = _QUERY if query else _SESSION
    method = action + "Service" if query else action
    envelope = ET.Element(_SOAP + "Envelope")
    body = ET.SubElement(envelope, _SOAP + "Body")
    payload = ET.SubElement(body, namespace + method + "Request")
    for field, value in fields.items():
        ET.SubElement(payload, namespace + field).text = value
    path = "/fonuid/ws/uidAbfrage/" if query else "/fonws/ws/session"
    conn = HTTPSConnection(_HOST, timeout=8)
    try:
        conn.request("POST", path, body=ET.tostring(envelope, encoding="utf-8", xml_declaration=True),
                     headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{action}"'})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError
        raw = response.read(_LIMIT + 1)
    finally:
        conn.close()
    if len(raw) > _LIMIT or b"\0" in raw or re.search(rb"<!\s*(DOCTYPE|ENTITY)", raw, re.I):
        raise ValueError
    # Bounded UTF-8 payload without DTD or entity declarations.
    root = ET.fromstring(raw.decode("utf-8-sig"))  # nosec B314
    bodies = root.findall(_SOAP + "Body")
    if root.tag != _SOAP + "Envelope" or len(bodies) != 1 or len(bodies[0]) != 1:
        raise ValueError
    reply = bodies[0][0]
    if reply.tag != namespace + method + "Response":
        raise ValueError
    values = {}
    for item in reply:
        key = item.tag.removeprefix(namespace)
        if key == item.tag or key in values or len(item):
            raise ValueError
        values[key] = (item.text or "").strip()
    if not re.fullmatch(r"-?[0-9]{1,10}", values.get("rc", "")):
        raise ValueError
    return values


def _check(uid, config):
    account = {"tid": config["TID"], "benid": config["BENID"]}
    auth = _request("login", {**account, "pin": config["PIN"], "herstellerid": config["HERSTELLERID"]})
    if auth["rc"] != "0" or not re.fullmatch("[a-zA-Z0-9]{10,24}", auth.get("id", "")):
        raise OSError
    session = {**account, "id": auth["id"]}
    try:
        return _request("uidAbfrage", {**session, "uid_tn": config["UID"], "uid": uid, "stufe": "2"})
    finally:
        if _request("logout", session)["rc"] != "0":
            raise OSError


def _uid(value):
    if not isinstance(value, str) or not value.isascii() or len(value) > 24:
        return None
    number = re.sub(r"[ .-]", "", value).upper()
    if re.fullmatch("ATU[0-9]{8}", number) and uid_pruefen(number)["gueltig"]:
        return number
    return None


def _name(value):
    if not isinstance(value, str) or len(value) > 512:
        return ""
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def pruefen(uid: str, name: str) -> dict:
    """Compare only the registered name. Never include remote messages or identifiers."""
    result = {"quelle": _SOURCE, "abgerufen_am": None, "status": "unklar"}
    number, expected = _uid(uid), _name(name)
    if not number or not expected:
        return {**result, "grund": "Österreichische UID und Firmenname im Stamm prüfen."}
    fields = ("TID", "BENID", "PIN", "HERSTELLERID", "UID")
    config = {key: os.environ.get("AGENTKIT_FON_" + key, "") for key in fields}
    if (os.environ.get("AGENTKIT_FON_AKTIV") != "1"
            or not re.fullmatch("[a-zA-Z0-9]{8,12}", config["TID"])
            or not re.fullmatch("[a-zA-Z0-9]{5,12}", config["BENID"])
            or not re.fullmatch("[a-zA-Z0-9]{10,24}", config["HERSTELLERID"])
            or not re.fullmatch(r"[^\x00-\x1f]{5,128}", config["PIN"])
            or not config["PIN"].strip() or not _uid(config["UID"])):
        return {**result, "status": "nicht_verfuegbar", "grund": "FinanzOnline-Zugang fehlt oder ist inaktiv."}
    config["UID"] = _uid(config["UID"])
    try:
        answer = _check(number, config)
    except (OSError, HTTPException):
        return {**result, "status": "nicht_verfuegbar", "grund": "Zugang, Verbindung und Sitzung prüfen."}
    except (ValueError, ET.ParseError):
        return {**result, "grund": "FinanzOnline-Antwort konnte nicht bestätigt werden."}
    result["abgerufen_am"] = datetime.now(timezone.utc).isoformat()
    if answer["rc"] == "1":
        return {**result, "status": "ungueltig", "grund": "FinanzOnline meldet die UID als ungültig."}
    actual = _name(answer.get("name"))
    if answer["rc"] != "0" or not actual:
        return {**result, "grund": "Stufe 2 liefert keine eindeutige Bestätigung. Manuell prüfen."}
    if expected != actual:
        return {**result, "status": "abweichung", "grund": "UID gültig, Firmenname weicht ab."}
    return {**result, "status": "bestaetigt", "grund": "UID gültig, Firmenname stimmt überein."}

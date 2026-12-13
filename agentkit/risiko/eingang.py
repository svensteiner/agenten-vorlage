"""Domestic AT B2B invoice screening on the normalized output of erechnung.lesen.

Section 11 UStG Abs. 1, 2, 5 and 6. The narrow profile is a positive, unadjusted EUR
invoice. No legal, directory, service-delivery or account-ownership verification.
Reference: https://ris.bka.gv.at/Dokumente/Bundesnormen/NOR40273699/NOR40273699.html
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP, localcontext
import re
import unicodedata

from .. import erechnung, kennungen


class _Report:
    def __init__(self):
        self.items = {}

    def add(self, code, hint, state="offen"):
        self.items[code] = {"code": code, "status": state, "hinweis": hint}

    def stop(self, code, hint):
        self.add(code, hint, "gesperrt")

    def result(self):
        stops = [key for key, item in self.items.items() if item["status"] == "gesperrt"]
        pending = [key for key, item in self.items.items() if item["status"] == "offen"]
        return {"status": "gesperrt" if stops else "offen" if pending else "zur_pruefung",
                "sperren": stops, "offen": pending, "pruefungen": list(self.items.values())}


def _text(value):
    return " ".join(unicodedata.normalize("NFC", value).casefold().split()) if isinstance(value, str) else ""


def _uid(value):
    return re.sub(r"[\s.-]", "", _text(value)).upper()


def _amount(raw, *, money=True):
    # The reader returns exact decimal strings. Do not silently coerce floats or missing values.
    if not isinstance(raw, str) or not re.fullmatch(r"-?[0-9]{1,16}(?:\.[0-9]{1,8})?", raw):
        raise ValueError
    number = Decimal(raw)
    if money and number != number.quantize(erechnung.CENT):
        raise ValueError
    return number


def _day(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"\d\d\.\d\d\.\d{4}", raw):
        raise ValueError
    return datetime.strptime(raw, "%d.%m.%Y").date()


def _dates(inv, report):
    try:
        issued = _day(inv.get("datum"))
        period = (inv.get("leistungsdatum") or "").split(" bis ")
        start, end = _day(period[0]), _day(period[-1])
        if len(period) > 2 or end < start:
            raise ValueError
        if end > issued or inv.get("faelligkeit") and _day(inv["faelligkeit"]) < issued:
            report.add("zeitfolge", "Ausstellung, Leistungszeit und Zahlungsziel abgleichen.")
        return start
    except (ValueError, AttributeError):
        report.add("datum", "Rechnungsdatum, Leistungsdatum oder Zahlungsziel fehlen oder sind unklar.")
        return None


def _identity(party, known, customer, required, report):
    prefix = "kunde_" if customer else ""
    name, uid = _text(party.get("name")), _uid(party.get("uid"))
    address = _text(party.get("anschrift"))
    if not name or not address:
        report.add(prefix + "angaben", "Name oder Anschrift am Original kontrollieren.")
    elif not address.endswith((", at", ", österreich", ", austria")) or address.count(",") < 2:
        report.add(prefix + "inland", "Vollständige Inlandsanschrift nicht bestätigt.")
    if not uid and required:
        report.stop(prefix + "uid_fehlt", "Für diesen Inlandsfall erforderliche UID fehlt.")
    if uid:
        if not uid.startswith("AT"):
            report.add(prefix + "ausland", "Ausländische UID fachlich einordnen.")
        elif not uid.isascii() or not erechnung.uid_pruefen(uid)["gueltig"]:
            report.stop(prefix + "uid_ungueltig", "Österreichische UID hat einen Format- oder Prüfzifferfehler.")
    if not known:
        report.add(prefix + "stamm_fehlt", "Identität mit vertrauenswürdigem Stammsatz abgleichen.")
        return
    if not _text(known.get("name")) or not _uid(known.get("uid")):
        report.add(prefix + "stamm_luecke", "Name und UID im Stammsatz vervollständigen.")
    if name and _text(known.get("name")) and _text(known["name"]) != name:
        report.stop(prefix + "name_abweichend", "Firmenname weicht vom Stammsatz ab. Identität klären.")
    if uid and _uid(known.get("uid")) and _uid(known["uid"]) != uid:
        report.stop(prefix + "uid_abweichend", "UID weicht vom Stammsatz ab. Identität klären.")


def _bank(supplier, master, report):
    iban = kennungen.normalize(_text(supplier.get("iban")))
    saved = kennungen.normalize(_text(master.get("iban")))
    if not iban or not saved:
        report.add("iban_fehlt", "Bankverbindung am Beleg und im Stamm unabhängig prüfen.")
    if iban and (not iban.isascii() or not kennungen.iban_pruefen(iban)["gueltig"]):
        report.stop("iban_ungueltig", "IBAN-Format oder Prüfziffer stimmt nicht.")
    elif iban and iban[:2] not in kennungen.IBAN_REGISTRY:
        report.add("iban_format", "Für dieses Land ist nur die IBAN-Prüfziffer geprüft.")
    if iban and saved and iban != saved:
        report.stop("iban_abweichend", "IBAN geändert. Über einen bereits bekannten Kontakt rückfragen.")


def _same_party(left, right):
    a, b = _uid(left.get("uid")), _uid(right.get("uid"))
    if a and b:
        return a == b
    if _text(left.get("name")) and _text(left.get("name")) == _text(right.get("name")):
        return None
    return False


def _duplicates(inv, previous, report):
    if previous is None:
        report.add("bestand_unbekannt", "Kein Vergleichsbestand bereitgestellt.")
        return
    if not isinstance(previous, (tuple, list)):
        raise ValueError
    number = _text(inv.get("rechnungsnummer"))
    for entry in previous:
        if not _text(entry.get("rechnungsnummer")) or not _text(entry.get("datum")):
            report.add("bestand_luecke", "Vergleichsbestand enthält unvollständige Angaben.")
        matches = [_same_party(inv[key], entry[key]) for key in ("kunde", "lieferant")]
        if False in matches:
            continue
        same_number = number and number == _text(entry.get("rechnungsnummer"))
        same_details = (inv.get("datum") == entry.get("datum") and inv.get("waehrung") == entry.get("waehrung")
                        and _amount(inv["summen"]["brutto"]) == _amount(entry["summen"]["brutto"]))
        if same_number and all(matches):
            if same_details:
                report.stop("dublette", "Gleiche Rechnung bereits im Bestand.")
            else:
                report.stop("nummer_wiederverwendet", "Gleiche Rechnungsnummer mit abweichenden Eckdaten.")
        elif same_number or same_details:
            report.add("dublette_moeglich", "Ähnliche Rechnung im Bestand. Belege vor Verarbeitung abgleichen.")


def _numbers(inv, service, report):
    totals, lines = inv["summen"], inv["positionen"]
    taxes = totals["ust"]
    if not lines or not taxes:
        report.add("details", "Positionen und Steueraufschlüsselung am Original prüfen.")
        return
    if any(_amount(totals[k]) for k in ("zuschlaege", "abschlaege", "vorauszahlung", "rundung", "nach_steuer")
           if totals.get(k) is not None):
        report.add("anpassung", "Zu- und Abschläge, Vorauszahlungen oder Rundungen manuell abstimmen.")
        return
    basis = defaultdict(Decimal)
    for line in lines:
        if not _text(line.get("text")) or _amount(line["menge"], money=False) <= 0:
            report.add("position", "Menge und Bezeichnung jeder Position prüfen.")
        amount = _amount(line["netto"])
        if amount <= 0:
            report.add("sonderposition", "Position ohne positives Entgelt fachlich klären.")
        basis[_amount(line["ust_satz"], money=False)] += amount
    net = sum(basis.values())
    if net != _amount(totals["positionen"]) or net != _amount(totals["netto"]):
        report.stop("positionssumme", "Positionssumme und Nettoentgelt weichen voneinander ab.")
    declared = defaultdict(Decimal)
    vat = Decimal(0)
    for tax in taxes:
        rate = _amount(tax["satz"], money=False)
        taxable, amount = _amount(tax["basis"]), _amount(tax["betrag"])
        if rate in declared or taxable <= 0:
            report.add("steuergruppen", "Mehrfache oder nicht positive Steuergruppe manuell abstimmen.")
        if rate in (10, 13, Decimal("4.9")):
            report.add("ermaessigung", "Voraussetzungen des ermäßigten Satzes anhand der Leistung prüfen.")
            if rate == Decimal("4.9") and service and service < date(2026, 7, 1):
                report.add("steuersatz_datum", "Leistungszeitraum vor Einführung des 4,9-Prozent-Satzes klären.")
        elif rate != 20:
            report.add("steuerfall", "Steuersatz liegt außerhalb des geprüften Standardfalls.")
        expected = (taxable * rate / 100).quantize(erechnung.CENT, rounding=ROUND_HALF_UP)
        if expected != amount:
            if abs(expected - amount) <= erechnung.TOLERANCE:
                report.add("rundung", "Centdifferenz bei der Umsatzsteuer manuell abstimmen.")
            else:
                report.stop("steuerbetrag", "Umsatzsteuer stimmt nicht mit Bemessungsgrundlage und Satz überein.")
        declared[rate] += taxable
        vat += amount
    if declared != basis:
        report.stop("steuerbasis", "Steuerbasis je Satz weicht von den zugeordneten Positionen ab.")
    if totals.get("ust_gesamt") is not None and vat != _amount(totals["ust_gesamt"]):
        report.stop("steuer_gesamt", "Umsatzsteuer je Satz stimmt nicht mit der Gesamtsteuer überein.")
    gross = _amount(totals["brutto"])
    if net + vat != gross or gross != _amount(totals["zahlbetrag"]):
        report.stop("rechnungsbetrag", "Netto plus Steuer, Bruttosumme und Zahlbetrag stimmen nicht überein.")


def pruefen(rechnung: dict, stamm: dict | None = None, bisher=()) -> dict:
    """Check normalized reader data against trusted master and previous reader records.

    Pass None for unavailable history, an empty sequence for a confirmed first record.
    No internet access, writes, posting, eligibility decision or payment authorization.
    """
    report = _Report()
    master = stamm if stamm is not None else {}
    try:
        supplier, customer = rechnung["lieferant"], rechnung["kunde"]
        standard = rechnung.get("waehrung") == "EUR" and rechnung.get("rechnungsart") == "Rechnung"
        gross = _amount(rechnung["summen"]["brutto"])
        if not standard or gross <= 0:
            report.add("sonderfall", "Nur positive Inlandsrechnungen in EUR sind im Standardumfang.")
        elif gross <= erechnung.SMALL_INVOICE_LIMIT:
            report.add("kleinbetrag", "Vereinfachte Merkmale für Kleinbetragsrechnungen gesondert prüfen.")
            amounts = rechnung["summen"]
            if amounts.get("zahlbetrag") and all(amounts.get(k) is None for k in
                                                ("rundung", "vorauszahlung", "nach_steuer")):
                if gross != _amount(amounts["zahlbetrag"]):
                    report.stop("rechnungsbetrag", "Zahlbetrag weicht von der ausgewiesenen Bruttosumme ab.")
        if not _text(rechnung.get("rechnungsnummer")):
            report.add("nummer_fehlt", "Rechnungsnummer für den Abgleich fehlt.")
        service = _dates(rechnung, report)
        taxable = standard and gross > 0 and all(t.get("kategorie") in (None, "S") and not t.get("befreiungsgrund")
                                                  for t in rechnung["summen"]["ust"])
        _identity(supplier, master, False, taxable and gross > erechnung.SMALL_INVOICE_LIMIT, report)
        _identity(customer, master.get("kunde"), True, taxable and gross > erechnung.RECIPIENT_UID_LIMIT, report)
        _bank(supplier, master, report)
        _duplicates(rechnung, bisher, report)
        if rechnung.get("alles_ok") is not True or rechnung.get("auffaelligkeiten"):
            report.add("lesepruefung", "Prüfhinweise der strukturierten E-Rechnung kontrollieren.")
        if taxable and gross > erechnung.SMALL_INVOICE_LIMIT:
            with localcontext() as context:
                context.prec = 48
                _numbers(rechnung, service, report)
        elif standard and gross > 0 and not taxable:
            report.add("steuerfall", "Steuerkategorie gesondert prüfen.")
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
        report.stop("datenformat", "Unvollständige oder ungeeignete Rechnungs-, Stamm- oder Bestandsdaten.")
    if not report.items:
        report.add("stamm", "Firmenname und IBAN stimmen mit dem Stamm überein. UID-Prüfung nur lokal.", "ok")
        report.add("betraege", "Positionssummen, Steuerbasis je Satz, Steuer und Zahlbetrag stimmen überein.", "ok")
        report.add("bestand", "Keine Dublette im mitgegebenen Bestand erkannt.", "ok")
    report.add("umfang", "Nur lokale Vorprüfung. Leistung, Steuersatz, UID-Zuordnung und Kontoinhaber fachlich "
               "prüfen. Zustimmung, Herkunft, Unversehrtheit und Lesbarkeit gesondert belegen.", "ok")
    return report.result()

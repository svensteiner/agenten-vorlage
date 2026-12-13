"""Read structured e-invoices: ebInterface (AT), ZUGFeRD/Factur-X and XRechnung (CII and UBL).

An e-invoice carries the exact amounts, VAT rates, VAT IDs and IBAN as XML, either as a file
of its own or embedded in a PDF (``factur-x.xml``, ``zugferd-invoice.xml``, ``xrechnung.xml``).
``erechnung_lesen`` maps all three syntaxes to one result and checks it: line items against
the net total, net plus VAT against the gross total, the VAT per rate, the VAT ID format of
AT and DE (with check digit), the IBAN, and which invoice fields of § 11 UStG are missing.
Tax categories without VAT (UNCL5305 O, E, AE, K, G) need no rate; they need the note on the
exemption or the reverse charge instead, and AE/K also the customer's VAT ID.
The checks state facts about the fields; they are no legal assessment.

Standard library only. XML with DOCTYPE or ENTITY declarations is refused (XXE, entity
expansion) and sizes are capped. Element names follow the public specifications (ebInterface
6.0/6.1, UN/CEFACT CII D16B as used by EN 16931, OASIS UBL 2.1); no third-party code is copied.
"""
from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

from pypdf import PdfReader

from .erechnung_xml import (  # noqa: F401 - re-exported, parsing lives in erechnung_xml
    CII, EBINTERFACE, EBINTERFACE_VERSIONS, MAX_AMOUNT_EXPONENT, MAX_XML_BYTES, UBL_CREDIT_NOTE, UBL_INVOICE,
    ZUGFERD_1, TaxLine, _CII_PROFILES, _CII_TYPES, _DECLARATION, _EB_TYPES, _amount, _category, _cii_delivery,
    _cii_lines, _cii_party, _cii_profile, _currency_amount, _date, _eb_adjustments, _eb_delivery, _eb_lines,
    _eb_party, _eb_tax, _join, _period, _read_cii, _read_ebinterface, _read_ubl, _sum, _text, _ubl_delivery,
    _ubl_lines, _ubl_party, parse_xml, read_invoice,
)
from .kennungen import iban_pruefen
from .mcp import Fehler, bounded_read, path

MAX_FILE_BYTES = 20_000_000
TOLERANCE = Decimal("0.01")
CENT = Decimal("0.01")
SMALL_INVOICE_LIMIT = Decimal("400")  # § 11 Abs. 6 UStG: Kleinbetragsrechnung bis 400 € brutto
RECIPIENT_UID_LIMIT = Decimal("10000")  # § 11 Abs. 1 Z 3 lit. i UStG: UID des Empfängers darüber
EMBEDDED_NAMES = ("factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml")
# UNCL5305 categories without VAT on the invoice; the invoice must say why instead.
EXEMPT_CATEGORIES = {"O": "nicht steuerbar", "E": "steuerbefreit", "AE": "Übergang der Steuerschuld, Reverse Charge",
                     "K": "innergemeinschaftliche Lieferung", "G": "Ausfuhrlieferung"}
CUSTOMER_UID_CATEGORIES = ("AE", "K")  # § 19 Abs. 1 / Art. 11 UStG: UID des Empfängers Pflicht, keine Kleinbetragsrechnung
EXEMPTION_NOTE = "Hinweis auf Steuerbefreiung bzw. Übergang der Steuerschuld"
_UID = {"AT": re.compile(r"^ATU\d{8}$"), "DE": re.compile(r"^DE\d{9}$")}

TOOLS = [
    {"name": "erechnung_lesen",
     "description": "Liest eine E-Rechnung exakt aus dem XML: ebInterface (AT), ZUGFeRD/Factur-X und XRechnung "
                    "(CII und UBL), als .xml-Datei oder eingebettet in ein PDF. Liefert Rechnungsnummer, Datum, "
                    "Fälligkeit, Lieferant und Kunde mit UID und IBAN, Positionen, Summen je Steuersatz und "
                    "Zahlungsreferenz, dazu Prüfungen (Summenprobe, UID, IBAN, fehlende Angaben nach § 11 UStG). "
                    "Beträge sind exakte Dezimalzahlen mit Punkt. Hat dokument_lesen auf eine eingebettete "
                    "E-Rechnung hingewiesen, die Zahlen immer hiermit lesen statt aus dem PDF-Text.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["datei"],
                     "properties": {"datei": {"type": "string",
                                              "description": "Vollständiger Pfad zu .xml oder .pdf, z. B. ...\\rechnung.pdf"}}}},
]


# --- Checks ----------------------------------------------------------------------------------

def _check(name: str, left: Decimal, right: Decimal, detail: str) -> dict:
    return {"pruefung": name, "ok": abs(left - right) <= TOLERANCE,
            "detail": f"{detail}: {_money(left)} gegen {_money(right)}"}


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(value.quantize(CENT) if value.as_tuple().exponent > -2 else value)


def _sum_checks(sums: dict, lines: list[dict]) -> list[dict]:
    checks, adjust = [], (sums["zuschlaege"] or 0) - (sums["abschlaege"] or 0)
    line_sum = _sum(line["netto"] for line in lines)
    if line_sum is not None and sums["positionen"] is not None:
        checks.append(_check("Positionen = Positionssumme", line_sum, sums["positionen"], "Summe der Positionen"))
    if sums["positionen"] is not None and sums["netto"] is not None:
        checks.append(_check("Positionssumme ± Zu-/Abschläge = Netto", sums["positionen"] + adjust, sums["netto"],
                             "Positionen mit Zu- und Abschlägen gegen Netto"))
    vat = _sum(tax.amount for tax in sums["ust"])
    if vat is not None and sums["ust_gesamt"] is not None:
        checks.append(_check("USt je Satz = USt gesamt", vat, sums["ust_gesamt"], "Summe USt je Satz"))
    for rate, basis, amount, category, _ in sums["ust"]:
        if None not in (rate, basis, amount):
            expected = (basis * rate / 100).quantize(CENT)
            checks.append(_check(f"USt {_plain(rate)} %", expected, amount, f"{_money(basis)} × {_plain(rate)} %"))
        if category in EXEMPT_CATEGORIES and amount is not None:
            checks.append(_check(f"Kategorie {category} ohne USt", Decimal(0), amount,
                                 f"Kategorie {category} ({EXEMPT_CATEGORIES[category]}) verlangt 0 USt"))
    total_vat = sums["ust_gesamt"] if sums["ust_gesamt"] is not None else vat
    if None not in (sums["netto"], total_vat, sums["brutto"]):
        checks.append(_check("Netto + USt = Brutto", sums["netto"] + total_vat, sums["brutto"], "Netto plus USt"))
    if None not in (sums["brutto"], sums["zahlbetrag"]):
        payable = (sums["brutto"] - (sums["vorauszahlung"] or 0) + (sums["rundung"] or 0)
                   + (sums["nach_steuer"] or 0))
        checks.append(_check("Brutto − Vorauszahlung = Zahlbetrag", payable, sums["zahlbetrag"],
                             "Brutto abzüglich Vorauszahlung, mit Rundung"))
    return checks


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _at_check_digit(digits: str) -> int:
    total = sum(int(d) if i % 2 == 0 else sum(divmod(2 * int(d), 10)) for i, d in enumerate(digits[:7]))
    return (10 - (total + 4) % 10) % 10


def _de_check_digit(digits: str) -> int:
    product = 10
    for digit in digits[:8]:
        total = (int(digit) + product) % 10 or 10
        product = 2 * total % 11
    return (11 - product) % 10


def uid_pruefen(value: str | None) -> dict | None:
    """Format and check digit of an Austrian (ATU…) or German (DE…) VAT ID; other countries unchecked."""
    if value is None:
        return None
    uid = re.sub(r"[\s.-]", "", value).upper()
    country = uid[:2]
    if country not in _UID:
        return {"uid": uid, "gueltig": None, "fehler": [], "hinweis": f"UID-Format für {country or '?'} nicht geprüft"}
    if not _UID[country].match(uid):
        shape = "ATU und 8 Ziffern" if country == "AT" else "DE und 9 Ziffern"
        return {"uid": uid, "gueltig": False, "fehler": [f"UID {country} hat die Form {shape}"]}
    digits = uid[3:] if country == "AT" else uid[2:]
    expected = _at_check_digit(digits) if country == "AT" else _de_check_digit(digits)
    problems = [] if int(digits[-1]) == expected else ["Prüfziffer stimmt nicht: Tippfehler oder erfundene UID"]
    return {"uid": uid, "gueltig": not problems, "fehler": problems}


def _tax_fields(taxes: list[TaxLine], full: bool) -> dict:
    """Rate and tax amount for taxed subtotals; for O/E/AE/K/G the note on why there is no VAT."""
    taxed = [tax for tax in taxes if tax.category not in EXEMPT_CATEGORIES]
    exempt = [tax for tax in taxes if tax.category in EXEMPT_CATEGORIES]
    fields = {"Steuersatz": bool(taxes) and all(tax.rate is not None for tax in taxed)}
    if full:
        fields["Steuerbetrag"] = not taxed or any(tax.amount is not None for tax in taxed)
    unexplained = sorted({tax.category for tax in exempt if not tax.reason})
    if exempt:
        label = f"{EXEMPTION_NOTE} (Kategorie {', '.join(unexplained)})" if unexplained else EXEMPTION_NOTE
        fields[label] = not unexplained
    return fields


def _customer_uid_field(invoice: dict, reverse_charge: bool) -> dict:
    gross = invoice["summen"]["brutto"]
    if reverse_charge:
        return {"UID des Kunden (Übergang der Steuerschuld bzw. innergemeinschaftliche Lieferung)":
                invoice["kunde"]["uid"]}
    if gross is not None and gross > RECIPIENT_UID_LIMIT:
        return {"UID des Kunden (Rechnung über 10.000 € brutto)": invoice["kunde"]["uid"]}
    return {}


def _required_fields(invoice: dict) -> tuple[list[str], str]:
    """Missing invoice fields of § 11 UStG (AT) and which rule set was applied."""
    gross, taxes = invoice["summen"]["brutto"], invoice["summen"]["ust"]
    reverse_charge = any(tax.category in CUSTOMER_UID_CATEGORIES for tax in taxes)
    small = gross is not None and abs(gross) <= SMALL_INVOICE_LIMIT and not reverse_charge
    supplier, customer, lines = invoice["lieferant"], invoice["kunde"], invoice["positionen"]
    fields = {
        "Name des Lieferanten": supplier["name"], "Anschrift des Lieferanten": supplier["anschrift"],
        "Rechnungsdatum": invoice["datum"], "Liefer-/Leistungsdatum oder -zeitraum": invoice["leistungsdatum"],
        "Positionen mit Menge und Bezeichnung": lines and all(line["text"] and line["menge"] is not None
                                                              for line in lines),
        **_tax_fields(taxes, full=not small),
    }
    if not small:
        fields.update({
            "Name des Kunden": customer["name"], "Anschrift des Kunden": customer["anschrift"],
            "Rechnungsnummer": invoice["rechnungsnummer"], "Entgelt (Netto)": invoice["summen"]["netto"] is not None,
            "UID des Lieferanten": supplier["uid"], **_customer_uid_field(invoice, reverse_charge)})
    rules = "Kleinbetragsrechnung bis 400 € brutto (§ 11 Abs. 6 UStG)" if small else "§ 11 Abs. 1 UStG"
    return [name for name, value in fields.items() if not value], rules


def _checks(invoice: dict) -> dict:
    missing, rules = _required_fields(invoice)
    sums = _sum_checks(invoice["summen"], invoice["positionen"])
    iban = invoice["lieferant"]["iban"]
    return {"summenprobe": sums, "uid_lieferant": uid_pruefen(invoice["lieferant"]["uid"]),
            "uid_kunde": uid_pruefen(invoice["kunde"]["uid"]),
            "iban": iban_pruefen(iban) if iban else None,
            "pflichtangaben_regel": rules, "pflichtangaben_fehlend": missing}


def _verdict(checks: dict) -> list[str]:
    problems = [f"Summenprobe: {c['pruefung']} ({c['detail']})" for c in checks["summenprobe"] if not c["ok"]]
    for key, label in (("uid_lieferant", "UID Lieferant"), ("uid_kunde", "UID Kunde"), ("iban", "IBAN")):
        if checks[key] and checks[key]["gueltig"] is False:
            problems.append(f"{label}: {'; '.join(checks[key]['fehler'])}")
    if checks["pflichtangaben_fehlend"]:
        problems.append("Fehlende Angaben: " + ", ".join(checks["pflichtangaben_fehlend"]))
    return problems


def _shown(invoice: dict) -> dict:
    """Decimals as exact strings for JSON."""
    sums = invoice["summen"]
    return {**invoice,
            "positionen": [{**line, "menge": _plain(line["menge"]) if line["menge"] is not None else None,
                            "netto": _money(line["netto"]),
                            "ust_satz": _plain(line["ust_satz"]) if line["ust_satz"] is not None else None}
                           for line in invoice["positionen"]],
            "summen": {**{key: _money(value) for key, value in sums.items() if key != "ust"},
                       "ust": [{"satz": _plain(tax.rate) if tax.rate is not None else None,
                                "basis": _money(tax.basis), "betrag": _money(tax.amount),
                                "kategorie": tax.category, "befreiungsgrund": tax.reason} for tax in sums["ust"]]}}


# --- Sources ---------------------------------------------------------------------------------

def embedded_invoices(reader: PdfReader) -> list[str]:
    """Names of embedded files that are e-invoices by their standard name (ZUGFeRD, Factur-X, XRechnung)."""
    return [name for name in reader.attachments if name.casefold() in EMBEDDED_NAMES]


def _from_pdf(source: Path) -> tuple[str, bytes]:
    try:
        reader = PdfReader(str(source), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise Fehler(f"{source.name} ist passwortgeschützt; bitte eine ungeschützte Fassung ablegen.")
        attachments = reader.attachments  # lazy: names only, contents are read on access
    except Fehler:
        raise
    except Exception as exc:  # pypdf raises many types for broken or exotic files
        raise Fehler(f"{source.name} ist als PDF nicht lesbar ({type(exc).__name__}).") from exc
    names = [name for name in attachments if name.casefold() in EMBEDDED_NAMES]
    names += [name for name in attachments if name.casefold().endswith(".xml") and name not in names]
    if not names:
        raise Fehler(f"{source.name} enthält keine eingebettete E-Rechnung (factur-x.xml, zugferd-invoice.xml, "
                     "xrechnung.xml); den Rechnungstext mit dokument_lesen lesen.")
    try:
        content = attachments[names[0]][0]  # only the chosen attachment is decompressed
    except Exception as exc:  # broken or oversized stream; pypdf caps the decompressed size
        raise Fehler(f"{source.name}: Anhang {names[0]} ist nicht lesbar ({type(exc).__name__}).") from exc
    return f"{source.name}, Anhang {names[0]}", content


def _source(arguments: dict) -> Path:
    source = path(arguments.get("datei"), "datei")
    if not source.is_file():
        raise Fehler(f"Datei fehlt: {source}")
    if source.stat().st_size > MAX_FILE_BYTES:
        raise Fehler(f"{source.name} ist größer als {MAX_FILE_BYTES // 1_000_000} MB; nicht gelesen.")
    if source.suffix.lower() not in (".xml", ".pdf"):
        raise Fehler(f"{source.name}: E-Rechnungen kommen als .xml oder als PDF mit eingebetteter XML; "
                     "andere Dateien mit dokument_lesen lesen.")
    return source


def lesen(arguments: dict) -> dict:
    """Read one e-invoice file (.xml or PDF with embedded XML) and check it."""
    source = _source(arguments)
    if source.suffix.lower() == ".pdf":
        where, data = _from_pdf(source)
    else:
        where, data = source.name, bounded_read(source, MAX_FILE_BYTES)
    invoice = read_invoice(data, where)
    checks = _checks(invoice)
    notes = ["Pflichtangaben: nur Vollständigkeit der Rechnungsfelder nach § 11 UStG (AT), kein Rechtsurteil."]
    if invoice["waehrung"] not in (None, "EUR"):
        notes.append(f"Währung {invoice['waehrung']}: die Grenzen 400 € und 10.000 € wurden auf den Betrag "
                     "ohne Umrechnung angewandt.")
    if invoice["profil"] in ("MINIMUM", "BASIC WL"):
        notes.append(f"Profil {invoice['profil']} enthält keine Positionen; diese stehen nur im PDF-Text.")
    notes += [f"Steuerkategorie {code} ({EXEMPT_CATEGORIES[code]}): ohne Steuersatz geprüft; Pflicht ist der "
              f"{EXEMPTION_NOTE}." for code in sorted({tax.category for tax in invoice["summen"]["ust"]})
              if code in EXEMPT_CATEGORIES]
    problems = _verdict(checks)
    return {"datei": str(source), "quelle": where, **_shown(invoice), "pruefungen": checks,
            "auffaelligkeiten": problems, "alles_ok": not problems, "hinweise": notes}

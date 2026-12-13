"""Deterministic check of a BMD NTCS booking import before anyone imports it.

The format is the common semicolon CSV of the BMD booking import: one row per booking,
amounts gross with decimal comma, dates TT.MM.JJJJ, ``buchcode`` 1 = Soll and 2 = Haben,
``betrag`` and ``buchcode`` refer to ``konto``. Column order is free because each office
defines its own import layout; booking symbols are installation specific and therefore only
checked for presence. Which tax codes are booked net (reverse charge, intra-Community
acquisition: ``betrag`` net, ``steuer`` self-computed) comes from the same mapping that
``uva_berechnen`` uses, so both tools judge a row alike. The check never touches BMD itself.

The same MCP server reads electronic bank statements (CAMT, see ``camt``), checks IBANs (see
``kennungen``) and reconciles a statement with open items (see ``abstimmung``).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache

from . import camt, kennungen
from .kennzahlen import EXTRA_CELLS, extra_cells
from .mcp import Fehler, bounded_read
from .tabellen import as_record, csv_rows, datei, read_text

REQUIRED = ("satzart", "konto", "gkonto", "belegnr", "belegdatum", "buchsymbol", "buchcode",
            "prozent", "steuercode", "betrag", "steuer", "text")
# 4,9 % since 01.07.2026 (BGBl. I Nr. 37/2026; U 30 KZ 124 and 125 from 07/2026).
NEW_RATE = Decimal("4.9")
AUSTRIAN_RATES = (Decimal(0), NEW_RATE, Decimal(10), Decimal(13), Decimal(20))
TOLERANCE = Decimal("0.01")
_ACCOUNT = re.compile(r"^[0-9]{1,9}$")
_AMOUNT = re.compile(r"^-?[0-9]{1,14}(,[0-9]{1,2})?$")
_RATE = re.compile(r"^[0-9]{1,2}(,[0-9]{1,2})?$")
NEAR_DUPLICATE_DAYS = 5
# EKR: 20-21 Lieferforderungen, 33 Lieferverbindlichkeiten. Personal accounts (six digits and
# more, e.g. 200001 or 330017) belong to their class. Other accounts of classes 2 and 3 (tax,
# social insurance, payroll clearing) are no business partners and would only add noise.
_CUSTOMER_LEDGER = ("20", "21")
_SUPPLIER_LEDGER = ("33",)
_CASH_AND_BANK = ("27", "28")
_PERSONAL_ACCOUNT_DIGITS = 6


def _fmt(value: Decimal) -> str:
    return f"{value:.2f}".replace(".", ",")


def _amount(raw: str, field: str, problems: list[str], where: str) -> Decimal | None:
    if "." in raw and "," not in raw:
        problems.append(f"{where}: {field} '{raw}' braucht Dezimalkomma, z. B. {raw.replace('.', ',')}")
        return None
    if not _AMOUNT.match(raw):
        problems.append(f"{where}: {field} '{raw}' ist kein Betrag wie 120,00")
        return None
    return Decimal(raw.replace(",", "."))


def _rate(raw: str) -> Decimal | None:
    return Decimal(raw.replace(",", ".")) if _RATE.match(raw) else None


def _pct(rate: Decimal) -> str:
    return f"{rate.normalize():f}".replace(".", ",")


@lru_cache(maxsize=1)
def _default_rules() -> dict:
    from . import uva  # imports this module

    return uva.parse_mapping(read_text(uva.DEFAULT_MAPPING))


def _booked_net(row: dict[str, str], rate: Decimal, rules: dict) -> bool:
    """Self-assessed tax by the mapping: the invoice has no VAT, ``betrag`` is net."""
    from . import uva

    rule = uva.rule_for(rules, row["steuercode"], rate)
    return rule is not None and rule.netto


def _check_tax(row: dict[str, str], where: str, amounts: tuple[Decimal, Decimal, Decimal],
               rules: dict, problems: list[str], strict: bool) -> None:
    amount, tax, rate = amounts
    if _booked_net(row, rate, rules):
        expected, basis = (abs(amount) * rate / 100).quantize(TOLERANCE), "netto"
    else:
        expected, basis = (abs(amount) * rate / (100 + rate)).quantize(TOLERANCE), "brutto"
    if strict and tax != expected.copy_sign(amount) and abs(abs(tax) - expected) <= TOLERANCE:
        problems.append(f"{where}: Steuerbetrag oder Vorzeichen stimmt nicht centgenau "
                        f"(erwartet {_fmt(expected.copy_sign(amount))} aus {basis} {_fmt(amount)})")
    elif abs(abs(tax) - expected) > TOLERANCE:
        hint = (f"; Steuercode {row['steuercode']} wird laut Zuordnung netto gebucht "
                "(Übergang der Steuerschuld bzw. ig. Erwerb)" if basis == "netto" else "")
        problems.append(f"{where}: steuer {_fmt(tax)} passt nicht zu {_pct(rate)} % aus {basis} "
                        f"{_fmt(amount)} (erwartet {_fmt(expected)}){hint}")


def _check_rate(row: dict[str, str], where: str, rates: tuple[Decimal, ...], problems: list[str]) -> Decimal | None:
    from .uva import NEW_RATE_FROM

    rate = _rate(row["prozent"])
    if rate not in rates:
        allowed = "; ".join(_pct(Decimal(r)) for r in rates)
        problems.append(f"{where}: prozent '{row['prozent']}' ist kein erlaubter Steuersatz ({allowed})")
        return None
    try:
        day = datetime.strptime(row["belegdatum"], "%d.%m.%Y").date()
    except ValueError:
        return rate
    if rate == NEW_RATE and day < NEW_RATE_FROM:
        problems.append(f"{where}: {_pct(NEW_RATE)} % gilt erst für Umsätze ab {NEW_RATE_FROM:%d.%m.%Y}, "
                        f"belegdatum ist {row['belegdatum']}")
    return rate


def _check_row(row: dict[str, str], where: str, rates: tuple[Decimal, ...], rules: dict,
               problems: list[str], strict: bool) -> Decimal | None:
    for field in ("konto", "gkonto"):
        if not _ACCOUNT.match(row[field]):
            problems.append(f"{where}: {field} '{row[field]}' muss eine Kontonummer sein")
    try:
        datetime.strptime(row["belegdatum"], "%d.%m.%Y")
    except ValueError:
        problems.append(f"{where}: belegdatum '{row['belegdatum']}' ist kein Datum TT.MM.JJJJ")
    if row["buchcode"] not in {"1", "2"}:
        problems.append(f"{where}: buchcode '{row['buchcode']}' muss 1 (Soll) oder 2 (Haben) sein")
    for field in ("belegnr", "buchsymbol", "text"):
        if not row[field]:
            problems.append(f"{where}: {field} fehlt")
    rate = _check_rate(row, where, rates, problems)
    amount = _amount(row["betrag"], "betrag", problems, where)
    tax = _amount(row["steuer"], "steuer", problems, where)
    if amount is not None and amount == 0:
        problems.append(f"{where}: betrag ist 0")
    if amount is not None and tax is not None and rate is not None:
        _check_tax(row, where, (amount, tax, rate), rules, problems, strict)
    return amount


def _is_partner(account: str, ledger: tuple[str, ...], account_class: str) -> bool:
    personal = len(account) >= _PERSONAL_ACCOUNT_DIGITS and account.startswith(account_class)
    return account.startswith(ledger) or (personal and not account.startswith(_CASH_AND_BANK))


def party(row: dict[str, str]) -> str | None:
    """The supplier (gkonto) or customer (konto) of an invoice; payments via bank or cash have none."""
    if row["konto"].startswith(_CASH_AND_BANK) or row["gkonto"].startswith(_CASH_AND_BANK):
        return None
    if _is_partner(row["gkonto"], _SUPPLIER_LEDGER, "3"):
        return "K" + row["gkonto"]
    if _is_partner(row["konto"], _CUSTOMER_LEDGER, "2"):
        return "D" + row["konto"]
    return None


def _booking_key(row: dict[str, str]) -> tuple[str, str, Decimal] | None:
    """Party, side and amount; an invoice and its credit note (other buchcode) never match."""
    partner = party(row)
    if not _AMOUNT.fullmatch(row["betrag"]):
        return None
    amount = Decimal(row["betrag"].replace(",", "."))
    return (partner, row["buchcode"], abs(amount)) if partner and row["belegnr"] else None


def _near_duplicates(rows: list[dict[str, str]]) -> list[str]:
    """Same party, side and amount, dates at most five days apart, different document numbers."""
    groups: dict[tuple[str, str, Decimal], list[tuple[date, str]]] = {}
    for row in rows:
        key = _booking_key(row)
        try:
            day = datetime.strptime(row["belegdatum"], "%d.%m.%Y").date()
        except ValueError:
            continue
        if key:
            groups.setdefault(key, []).append((day, row["belegnr"]))
    warnings = []
    for bookings in groups.values():
        ordered = sorted(set(bookings))
        for i, (day_a, a) in enumerate(ordered):
            for j in range(i + 1, len(ordered)):
                day_b, b = ordered[j]
                if (day_b - day_a).days > NEAR_DUPLICATE_DAYS:
                    break
                if a != b:
                    if len(warnings) >= 100:
                        return warnings + ["Weitere mögliche Dubletten vorhanden. Datei in Abschnitten prüfen."]
                    warnings.append(f"mögliche Dublette: Beleg {a} und {b} – prüfen (Monatsabo?)")
    return warnings


def check_import(text: str, rates: tuple[Decimal, ...] = AUSTRIAN_RATES, rules: dict | None = None,
                 *, strict: bool = False) -> dict:
    """Return ``{"rows", "betrag_summe", "problems", "warnungen"}``.

    An empty problem list means importable; ``warnungen`` (possible duplicates with another
    document number) never block the import but belong on the review list. ``rules`` is the
    tax code mapping of ``uva.parse_mapping``; without it the default mapping applies.
    """
    rules = _default_rules() if rules is None else rules
    empty = {"rows": 0, "betrag_summe": "0,00", "warnungen": []}
    text = text.lstrip("﻿")
    if not text.strip():
        return {**empty, "problems": ["Datei ist leer"]}
    try:
        header, rows = csv_rows(text)
    except Fehler as exc:
        return {**empty, "problems": [str(exc)]}
    if strict and ("\x00" in text or "\ufffd" in text or "" in header[:-1]):
        return {**empty, "problems": ["Ungültige CSV-Zeichen oder leere Spaltennamen"]}
    missing = [name for name in REQUIRED if name not in header]
    if missing:
        return {**empty, "problems": [f"Pflichtspalte fehlt: {name}" for name in missing]}
    problems: list[str] = []
    seen: dict[tuple[str, str, str], int] = {}
    parsed: list[dict[str, str]] = []
    total = Decimal(0)
    for line_no, values in rows:
        where = f"Zeile {line_no}"
        if len(values) < len(header):
            parsed.append({})
            problems.append(f"{where}: {len(values)} statt {len(header)} Spalten")
            continue
        if extra_cells(values, len(header)):
            parsed.append({})
            problems.append(f"{where} {EXTRA_CELLS}")
            continue
        row = as_record(header, values)
        parsed.append(row)
        gross = _check_row(row, where, rates, rules, problems, strict)
        if gross is not None:
            total += gross
        key = (row["belegnr"], row["konto"], _fmt(gross) if gross is not None else row["betrag"])
        if key in seen:
            problems.append(f"{where}: Doppelte Buchung wie Zeile {seen[key]} "
                            f"(belegnr {key[0]}, konto {key[1]}, betrag {key[2]})")
        else:
            seen[key] = line_no
    if not parsed:
        problems.append("Keine Buchungszeilen")
    return {"rows": len(parsed), "betrag_summe": _fmt(total), "problems": problems,
            "warnungen": _near_duplicates([row for row in parsed if row])}


def _fmt_signed(value: Decimal | None) -> str | None:
    return None if value is None else _fmt(value)


def counterparty(entry: camt.CamtEntry, detail: camt.CamtDetail) -> tuple[str | None, str | None]:
    if entry.credit_debit_indicator == "DBIT":
        return detail.creditor_name, detail.creditor_iban
    return detail.debtor_name, detail.debtor_iban


def _detail_data(entry: camt.CamtEntry, detail: camt.CamtDetail) -> dict:
    name, iban = counterparty(entry, detail)
    return {"gegenpartei": name, "gegen_iban": iban, "verwendungszweck": detail.remittance_information,
            "zahlungsreferenz": detail.creditor_reference or detail.end_to_end_id}


def _entry_data(entry: camt.CamtEntry) -> dict:
    data = {"nr": entry.index, "datum": entry.booking_date or entry.value_date, "valuta": entry.value_date,
            "betrag": _fmt(entry.signed_amount), "waehrung": entry.currency, "storno": entry.reversal,
            "buchungstext": entry.description, "bankreferenz": entry.account_service_reference}
    if len(entry.details) == 1:
        data.update(_detail_data(entry, entry.details[0]))
    elif entry.details:
        data["teilbuchungen"] = [{"betrag": _fmt(d.amount), **_detail_data(entry, d)} for d in entry.details]
    return data


def _iban_warnings(statement: camt.CamtStatement) -> list[str]:
    ibans = [(statement.account_iban, "Konto des Auszugs")]
    ibans += [(counterparty(e, d)[1], f"Buchung {e.index}") for e in statement.entries for d in e.details]
    warnings = []
    for iban, where in ibans:
        if not iban or not iban[:2].isalpha():  # Othr/Id holds a national account number
            continue
        result = kennungen.iban_pruefen(iban)
        if not result["gueltig"]:
            warnings.append(f"{where}: IBAN {camt.mask_iban(iban)} ist ungültig ({'; '.join(result['fehler'])})")
    return warnings


def statement_data(statement: camt.CamtStatement) -> dict:
    """What the model needs from one statement: booked entries and the balance check."""
    return {
        "auszug": statement.statement_id, "format": statement.schema_version,
        "konto": camt.mask_iban(statement.account_iban), "waehrung": statement.account_currency,
        "von": statement.from_date, "bis": statement.to_date,
        "saldenpruefung": {"anfangssaldo": _fmt_signed(statement.opening_balance),
                           "gebuchte_bewegungen": _fmt(statement.booked_movement),
                           "endsaldo": _fmt_signed(statement.closing_balance), "stimmt": statement.balance_ok},
        "buchungen": [_entry_data(e) for e in statement.entries if e.status == "BOOK"],
        "warnungen": statement.warnings + _iban_warnings(statement),
    }


_FILE = {"type": "string", "description": "Vollständiger Pfad der Datei"}
TOOLS = [
    {"name": "bmd_import_pruefen",
     "description": "Prüft eine BMD-NTCS-Importdatei (Semikolon-CSV) auf Pflichtspalten, Beträge, Steuersätze, "
                    "Datum und doppelte Buchungen. Liefert passed=false mit jedem Problem; dann die Datei korrigieren "
                    "und erneut prüfen, bis passed=true ist. 'warnungen' (mögliche Dubletten mit anderer "
                    "Belegnummer) blockieren nicht, gehören aber in die Prüfliste. Steuercodes mit Übergang der "
                    "Steuerschuld oder ig. Erwerb werden netto geprüft (steuer = betrag × Satz / 100), laut derselben "
                    "Zuordnung wie bei uva_berechnen: Kanzleivorgabe 'zuordnung', sonst Standardzuordnung. "
                    "standardzuordnung=true heißt: Steuercodes sind nicht mit der Kanzlei abgeglichen, den Satz "
                    "aus 'zuordnung' in die Prüfliste übernehmen.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["datei"],
                     "properties": {"datei": {**_FILE, "description": "Vollständiger Pfad der Importdatei, "
                                                                      "z. B. ...\\buchungen.csv"},
                                    "zuordnung": {**_FILE, "description": "Vollständiger Pfad der Kanzleivorgabe "
                                                  "als CSV mit steuercode;prozent;bemessung;steuer;vorsteuer;"
                                                  "bezeichnung (dieselbe wie bei uva_berechnen)"}}}},
    {"name": "kontoauszug_lesen",
     "description": "Liest einen elektronischen Kontoauszug (camt.053, auch camt.052/054, XML) und liefert die "
                    "gebuchten Bewegungen mit Datum, Valuta, Betrag mit Vorzeichen, Gegenpartei, Gegen-IBAN, "
                    "Verwendungszweck und Zahlungsreferenz, dazu die Saldenprüfung Anfangssaldo + Bewegungen = "
                    "Endsaldo und Warnungen (z. B. ungültige IBAN, vorgemerkte Buchungen).",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["datei"],
                     "properties": {"datei": {**_FILE, "description": "Vollständiger Pfad der XML-Datei"}}}},
    {"name": "iban_pruefen",
     "description": "Prüft eine IBAN (Prüfziffern mod 97, Länge und Aufbau für AT und DE). Eine ungültige IBAN "
                    "auf einem Beleg ist ein Warnsignal und gehört in die Prüfliste.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["iban"],
                     "properties": {"iban": {"type": "string", "description": "IBAN, Leerzeichen erlaubt"}}}},
    {"name": "bank_abgleichen",
     "description": "Gleicht einen camt-Kontoauszug mit offenen Posten ab: welche Bankbewegung gehört zu welcher "
                    "Rechnung. Zuordnung in Stufen: 1 Belegnummer im Verwendungszweck, 2 IBAN und exakter Betrag, "
                    "3 exakter Betrag und ähnlicher Name, 4 Sammelzahlung (Summe von 2 bis 5 Posten desselben "
                    "Partners). Teilzahlung, Skonto (bis 3 %) und Überzahlung sind eigene Kategorien. Passen "
                    "mehrere Posten, wird nichts zugeordnet: 'mehrdeutig' mit Kandidaten, das ist eine Rückfrage. "
                    "Liefert zugeordnet, mehrdeutig, offen_bank (Bewegung ohne Posten), offen_posten (Posten ohne "
                    "Zahlung) und Summen; mit 'ausgabe' schreibt es die Abstimmung als Markdown-Datei.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["kontoauszug"],
                     "properties": {
                         "kontoauszug": {**_FILE, "description": "Vollständiger Pfad der camt-XML-Datei"},
                         "offene_posten": {**_FILE, "description": "Vollständiger Pfad einer CSV mit den Spalten "
                                           "belegnr;partner;iban;betrag;faellig (betrag positiv = Forderung, "
                                           "negativ = Verbindlichkeit)"},
                         "buchungen": {**_FILE, "description": "Vollständiger Pfad von buchungen.csv; Ausgangs- und "
                                       "Eingangsrechnungen daraus gelten als offene Posten"},
                         "ausgabe": {**_FILE, "description": "Vollständiger Pfad der Markdown-Datei, in die die "
                                     "Abstimmung geschrieben wird, z. B. ...\\abstimmung.md"}}}},
    {"name": "uva_berechnen",
     "description": "Rechnet die Umsatzsteuervoranmeldung (U 30) eines Monats oder Quartals exakt aus buchungen.csv: "
                    "Kennzahlen mit Bemessungsgrundlage und Steuer, Zahllast oder Gutschrift (KZ 095), Buchungen "
                    "ohne Zuordnung (nie geschätzt), Plausibilitäten und tabelle_md. Steuercode und Satz werden über "
                    "die Kanzleivorgabe 'zuordnung' den Kennzahlen zugeordnet, ohne sie gilt die Standardzuordnung "
                    "(üblich, mit der Kanzlei abstimmen; dann standardzuordnung=true und der erste Hinweis "
                    "gehört in den Bericht). Mit 'bericht' prüft es zusätzlich jede Zahl in der "
                    "geschriebenen uva.md gegen das Ergebnis. Nur Vorbereitung, keine Abgabe.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["buchungen", "zeitraum"],
                     "properties": {
                         "buchungen": {**_FILE, "description": "Vollständiger Pfad von buchungen.csv "
                                       "(BMD-Importformat)"},
                         "zeitraum": {"type": "string", "description": "Monat MM.JJJJ (z. B. 03.2026) oder Quartal "
                                      "Q1.JJJJ (z. B. Q2.2026)"},
                         "zuordnung": {**_FILE, "description": "Vollständiger Pfad der Kanzleivorgabe als CSV mit "
                                       "steuercode;prozent;bemessung;steuer;vorsteuer;bezeichnung"},
                         "bericht": {**_FILE, "description": "Vollständiger Pfad der geschriebenen uva.md, deren "
                                     "Zahlen geprüft werden"}}}},
    {"name": "zahlungsvorschlag",
     "description": "Stellt den Zahlungslauf zusammen: wählt aus den offenen Posten die Lieferantenrechnungen, die "
                    "bis zum Stichtag fällig sind oder deren Skontofrist bis dahin endet (Skonto nur, wenn die "
                    "Ausführung in der Frist liegt), prüft jede IBAN und gleicht sie mit dem Lieferantenstamm ab. "
                    "Abweichende IBAN, unbekannter Lieferant oder fehlende Fälligkeit kommen nicht in die Datei, "
                    "sondern unter 'nicht_aufgenommen' (Rückfrage). Gutschriften desselben Lieferanten werden "
                    "verrechnet, ein Rest gemeldet. Schreibt zahlungsvorschlag.xml (SEPA pain.001.001.09 mit "
                    "Kontrollsummen, geprüft) und zahlungsvorschlag.md in den Ordner der offenen Posten. Fällt die "
                    "Ausführung auf ein Wochenende oder einen TARGET2-Feiertag, gilt der nächste Bankarbeitstag "
                    "(Feld ausfuehrung_gewuenscht nennt den Wunschtag). Zahlt nie "
                    "und spricht mit keiner Bank: die Datei wird im Banking von einem Menschen freigegeben.",
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "required": ["offene_posten", "stichtag", "auftraggeber_iban", "auftraggeber_name"],
                     "properties": {
                         "offene_posten": {**_FILE, "description": "Vollständiger Pfad der CSV belegnr;partner;iban;"
                                           "betrag;faellig, optional skonto_prozent;skonto_bis (betrag negativ = "
                                           "Verbindlichkeit, positiv beim selben Lieferanten = Gutschrift)"},
                         "stichtag": {"type": "string", "description": "TT.MM.JJJJ: bis dahin fällige Rechnungen "
                                      "und bis dahin endende Skontofristen kommen in diesen Lauf"},
                         "auftraggeber_iban": {"type": "string", "description": "IBAN des Kontos, von dem gezahlt wird"},
                         "auftraggeber_name": {"type": "string", "description": "Name des Kontoinhabers"},
                         "auftraggeber_bic": {"type": "string", "description": "BIC der eigenen Bank, nur wenn die "
                                              "Bank sie verlangt"},
                         "ausfuehrung": {"type": "string", "description": "Gewünschtes Ausführungsdatum TT.MM.JJJJ; "
                                         "ohne Angabe der Stichtag"},
                         "skonto_nutzen": {"type": "boolean", "description": "Skonto abziehen, wenn die Frist "
                                           "eingehalten ist (Standard true)"},
                         "lieferantenstamm": {**_FILE, "description": "Vollständiger Pfad der CSV partner;iban "
                                              "(optional bic) mit den bekannten Bankverbindungen"}}}},
    {"name": "mahnvorschlag",
     "description": "Stellt den Mahnvorschlag für überfällige Kundenrechnungen zusammen: Mahnstufe nach Tagen über "
                    "Fälligkeit (nie mehr als eine Stufe über der letzten Mahnung), Verzugszinsen taggenau "
                    "(Unternehmer: Basiszinssatz + 9,2 Prozentpunkte je Halbjahr, § 456 UGB; Verbraucher 4 %, "
                    "§ 1000 ABGB) und 40 EUR Pauschale (§ 458 UGB, nur Unternehmer, nur mit der ersten Mahnung), "
                    "je Kunde gruppiert. Gesperrte Posten, Gutschriften, nicht fällige Posten und Posten ohne "
                    "Fälligkeit kommen mit Grund unter 'nicht_aufgenommen', ebenso Posten mit unbekanntem kundentyp "
                    "und alle Posten eines Kunden mit widersprüchlichem kundentyp. Liegt der Stichtag auf keinem "
                    "Bankarbeitstag, steht ein Hinweis im Bericht. Schreibt mahnvorschlag.md in den Ordner "
                    "der offenen Posten. Verschickt nie etwas.",
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "required": ["offene_posten", "stichtag", "basiszinssatz"],
                     "properties": {
                         "offene_posten": {**_FILE, "description": "Vollständiger Pfad der CSV belegnr;kunde;betrag;"
                                           "faellig, optional letzte_mahnstufe;gesperrt;kundentyp (statt kunde auch "
                                           "partner wie bei bank_abgleichen; betrag negativ = Gutschrift; "
                                           "kundentyp unternehmer/verbraucher oder U/V je Posten, leer = "
                                           "kunde_ist_unternehmer)"},
                         "stichtag": {"type": "string", "description": "TT.MM.JJJJ: bis zu diesem Tag werden Tage "
                                      "über Fälligkeit und Zinsen gerechnet"},
                         "basiszinssatz": {"type": "string", "description": "Basiszinssatz der OeNB in Prozent, nie "
                                           "geraten: ein Wert (z. B. 1,53) oder je Halbjahr, z. B. "
                                           "'01.01.2030=2,03; 01.07.2030=1,53'"},
                         "mahnstufen": {"type": "string", "description": "Tage über Fälligkeit, ab denen Stufe 1, 2, "
                                        "3 gilt (Standard 7,14,30)"},
                         "kunde_ist_unternehmer": {"type": "boolean", "description": "true (Standard): Geschäft "
                                                   "zwischen Unternehmern; false: Verbraucher, 4 % und keine "
                                                   "Pauschale. Gilt für Posten ohne kundentyp"}}}},
    {"name": "reisekosten_berechnen",
     "description": "Rechnet Reisekosten von Dienstnehmern für Inlands- und Auslandsreisen exakt nach § 26 Z 4 "
                    "EStG: Taggeld (über 3 Stunden, ein Zwölftel je angefangene Stunde, volles Taggeld je 24 "
                    "Stunden oder Kalendertag, Kürzung je bezahltem Mittag- oder Abendessen; im Ausland ab dem "
                    "Grenzübertritt mit dem amtlichen Satz des Ziellandes, der Rest mit dem Inlandssatz), "
                    "Nächtigungsgeld pauschal nur ohne Beleg und Kilometergeld mit Mitfahrerzuschlag bis zur "
                    "Jahresgrenze je Person. Fehlende Uhrzeit oder Grenzübertritt, Land ohne Auslandssatz, "
                    "offene Grenzort-Frage, Reise über eine Satzänderung und nicht zuordenbare Mahlzeiten kommen "
                    "unter 'offene_punkte', nie geschätzt. Schreibt reisekosten.md und mit 'konten' "
                    "reisebuchungen.csv (BMD-Importformat, wie bmd_import_pruefen geprüft) in den Ordner "
                    "der Reisen. Zahlt nie etwas aus.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["reisen"],
                     "properties": {
                         "reisen": {**_FILE, "description": "Vollständiger Pfad der CSV person;beginn;ende;ziel, "
                                    "optional km;mitfahrer;naechtigung_belegt;mahlzeiten_gestellt;land;grenze_hin;"
                                    "grenze_zurueck;grenzort;belegnr (beginn/ende/grenze_* mit Uhrzeit, z. B. "
                                    "04.03.2030 07:30; land als ISO-Code wie DE; grenze_hin/grenze_zurueck bei Flügen "
                                    "Abflug/Ankunft in Österreich; grenzort ja/nein)"},
                         "jahr": {"type": "integer", "description": "Nur Reisen, die in diesem Jahr beginnen; "
                                  "die anderen kommen unter offene_punkte"},
                         "abrechnung": {"type": "string", "enum": ["24h", "kalendertag"],
                                        "description": "24h (Standard, 24-Stunden-Regel) oder kalendertag, wenn "
                                        "Kollektivvertrag oder Arbeitgeber nach Kalendertagen abrechnen"},
                         "konten": {"type": "string", "description": "Konten der Kanzlei für den "
                                    "Buchungsvorschlag, nie geraten: 'taggeld=7360; naechtigung=7365; "
                                    "kilometergeld=7340; gegenkonto=3640; buchsymbol=SO', optional steuercode="}}}},
]
MAX_IMPORT_BYTES = 5_000_000


def read_statements(source) -> list[camt.CamtStatement]:
    try:
        return camt.parse_camt_xml(bounded_read(source, camt.MAX_XML_BYTES))
    except camt.CamtError as exc:
        raise Fehler(f"{source.name}: {exc}") from exc


def _import_tool(arguments: dict) -> dict:
    from . import uva  # imports this module

    source = datei(arguments, "datei", ".csv", MAX_IMPORT_BYTES)
    rules, note = uva.load_mapping(arguments)
    result = check_import(read_text(source), rules=rules, strict=True)
    return {**result, "passed": not result["problems"], "datei": str(source), "zuordnung": note,
            "standardzuordnung": note == uva.DEFAULT_NOTE}


def _statement_tool(arguments: dict) -> dict:
    source = datei(arguments, "datei", ".xml", camt.MAX_XML_BYTES)
    return {"datei": str(source), "auszuege": [statement_data(s) for s in read_statements(source)]}


def _reconcile_tool(arguments: dict) -> dict:
    from . import abstimmung  # imports this module

    return abstimmung.tool(arguments)


def _iban_tool(arguments: dict) -> dict:
    from .mcp import text

    return kennungen.iban_pruefen(text(arguments.get("iban"), "iban", limit=60))


def _vat_tool(arguments: dict) -> dict:
    from . import uva

    return uva.tool(arguments)


def _payment_tool(arguments: dict) -> dict:
    from . import zahlungen  # imports this module

    return zahlungen.tool(arguments)


def _dunning_tool(arguments: dict) -> dict:
    from . import mahnung

    return mahnung.tool(arguments)


def _travel_tool(arguments: dict) -> dict:
    from . import reisekosten  # imports this module

    return reisekosten.tool(arguments)


_HANDLERS = {"bmd_import_pruefen": _import_tool, "kontoauszug_lesen": _statement_tool, "iban_pruefen": _iban_tool,
             "bank_abgleichen": _reconcile_tool, "uva_berechnen": _vat_tool, "zahlungsvorschlag": _payment_tool,
             "mahnvorschlag": _dunning_tool, "reisekosten_berechnen": _travel_tool}


def call(name: str, arguments: dict) -> dict:
    if name not in _HANDLERS:
        raise Fehler(f"Unbekanntes Werkzeug: {name}")
    return _HANDLERS[name](arguments)

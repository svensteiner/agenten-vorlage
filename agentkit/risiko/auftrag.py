"""Stichtagsbezogene Prüfung eines Firmenkontos vor Auftrag oder Ausgangsrechnung.

Der Aufrufer grenzt Mandant und österreichische Kapitalgesellschaft ab. Eine
Firmenbuchnummer allein belegt weder Identität noch Rechtsform. Pro Rechnung
gilt genau ein Datensatz aus dem abgestimmten Bestand einschließlich Zahlungen.
Bei Teilzahlungen steht nur der Saldo in 'offen'. 'bezahlt_am' bezeichnet
den vollständigen Ausgleich (Wertstellung). Keine Schätzung einer Fälligkeit,
keine Feststellung eines gesetzlichen Verzugs, keine Vertragsentscheidung.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re

from ..mcp import Fehler

MAX_POSTEN = 5_000
_FELDER = {"firmenbuchnummer", "beleg", "vorgang", "rechnungsdatum", "faellig", "betrag",
           "offen", "waehrung", "strittig", "mahnstufe", "bezahlt_am"}


def _fn(value: object) -> str:
    match = re.fullmatch(r"(?:FN *)?([0-9]{1,6}) *([A-Z])", value, re.ASCII | re.I) if (
        isinstance(value, str) and len(value) <= 16) else None
    if not match or not int(match[1]):
        raise Fehler("Österreichische Firmenbuchnummer mit Ziffern und Prüfbuchstaben angeben.")
    return f"FN {int(match[1])}{match[2].lower()}"


def _kennung(value: object, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9./_-]{0,63}", value):
        raise Fehler(f"{field} benötigt eine eindeutige technische Referenz ohne Leerzeichen.")
    return value.upper()


def _datum(value: object, field: str) -> date:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise Fehler(f"{field} als gültiges Datum im Format JJJJ-MM-TT angeben.")


def _eur(value: object, field: str, *, positiv: bool = False) -> Decimal:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}(?:[.,][0-9]{1,2})?", value):
        raise Fehler(f"{field} als nicht negativen EUR-Text mit höchstens zwei Nachkommastellen angeben.")
    amount = Decimal(value.replace(",", "."))
    if positiv and not amount:
        raise Fehler(f"{field} muss positiv sein.")
    return amount


def _geld(value: Decimal | None) -> str | None:
    return None if value is None else format(value, ".2f")


@dataclass(frozen=True)
class _Beleg:
    nummer: str
    rechnung: date
    faellig: date
    bezahlt: date | None
    brutto: Decimal
    offen: Decimal
    strittig: bool
    mahnstufe: int


def _lesen(row, firma, tag, anfrage, belege, vorgaenge):
    if not isinstance(row, dict) or set(row) != _FELDER:
        raise Fehler("Genau diese Felder angeben: " + ", ".join(sorted(_FELDER)))
    if _fn(row["firmenbuchnummer"]) != firma:
        raise Fehler("Posten gehört zu einer anderen Firmenbuchnummer.")
    if row["waehrung"] != "EUR":
        raise Fehler("Nur einheitliche EUR-Beträge zulässig. Keine automatische Umrechnung.")
    beleg = _kennung(row["beleg"], "Beleg")
    vorgang = _kennung(row["vorgang"], "Vorgang")
    if anfrage in (beleg, vorgang):
        raise Fehler("Anfrage bereits im Bestand. Doppelzählung vor Prüfung klären.")
    if any(key in belege or key in vorgaenge for key in (beleg, vorgang)):
        raise Fehler("Doppelte Beleg- oder Vorgangsreferenz. Teilrechnungen einzeln zuordnen.")
    belege.add(beleg)
    vorgaenge.add(vorgang)
    datum = _datum(row["rechnungsdatum"], "Rechnungsdatum")
    ziel = _datum(row["faellig"], "Fälligkeit")
    bezahlt = None if row["bezahlt_am"] is None else _datum(row["bezahlt_am"], "Zahlungsdatum")
    if datum > tag or ziel < datum or (bezahlt is not None and not datum <= bezahlt <= tag):
        raise Fehler("Rechnungsdatum, Fälligkeit oder Zahlung passt nicht zum Stichtag.")
    brutto = _eur(row["betrag"], "Rechnungsbetrag", positiv=True)
    offen = _eur(row["offen"], "Restbetrag")
    if offen > brutto or (offen == 0) != (bezahlt is not None):
        raise Fehler("Restbetrag und vollständiger Zahlungsausgleich widersprechen den Rechnungsdaten.")
    stufe = row["mahnstufe"]
    if type(stufe) is not int or not 0 <= stufe <= 99 or type(row["strittig"]) is not bool:
        raise Fehler("Mahnstufe als ganze Zahl von 0 bis 99 und strittig als Wahrheitswert angeben.")
    return _Beleg(beleg, datum, ziel, bezahlt, brutto, offen, row["strittig"], stufe)


def _summe(rows):
    return sum((p.offen for p in rows), Decimal(0))


def _historie(rows):
    # Disputed settlements are not evidence of ordinary payment behavior.
    delays = [(p.bezahlt - p.faellig).days for p in rows if p.bezahlt and not p.strittig]
    terms = [(p.faellig - p.rechnung).days for p in rows]
    return {
        "vollstaendig_bezahlt": len(delays),
        "fristgerecht": sum(d <= 0 for d in delays),
        "verspaetet": sum(d > 0 for d in delays),
        "max_tage_nach_ziel": max((max(0, d) for d in delays), default=None),
        "strittige_zahlungen_ausgenommen": sum(bool(p.bezahlt) and p.strittig for p in rows),
        "kuerzestes_zahlungsziel_tage": min(terms, default=None),
        "laengstes_zahlungsziel_tage": max(terms, default=None),
    }


def _klaerung(phase, frei, strittig, ueberfaellig, gemahnt, historie):
    gruende, fragen = [], []

    def punkt(grund, frage):
        gruende.append(grund)
        fragen.append(frage)

    if frei is None:
        punkt("Kein bestätigter Kreditrahmen.", "Welchen Rahmen hat die zuständige Stelle dokumentiert?")
    elif frei < 0:
        punkt("Der Gesamtbetrag einschließlich Anfrage liegt über dem dokumentierten Rahmen.",
              "Wer prüft den Rahmen einschließlich aller weiteren offenen Verpflichtungen?")
    if strittig:
        punkt("Strittige offene Beträge sind im Gesamtbestand enthalten.",
              "Welche Beträge sind beanstandet und welche Klärung wurde vereinbart?")
    if ueberfaellig:
        punkt("Unstrittige Restbeträge liegen nach dem erfassten Zahlungstermin.",
              "Sind Leistungen, Zahlungseingänge und geänderte Fälligkeiten vollständig abgestimmt?")
    if gemahnt:
        punkt("Für offene Posten liegen Mahnungen vor.", "Wie ist der dokumentierte Stand der Mahnungen?")
    if not historie["vollstaendig_bezahlt"]:
        punkt("Keine auswertbaren vollständigen Zahlungen.",
              "Ist die Zahlungshistorie vollständig oder handelt es sich um eine neue Geschäftsbeziehung?")
    elif historie["verspaetet"]:
        punkt("Vollständige Zahlungen nach dem hinterlegten Termin.",
              "Welche Ursachen oder abweichenden Vereinbarungen sind belegt?")
    fragen.append("Sind Lieferumfang, weitere Aufträge und Zahlungsbedingungen vor Annahme geklärt?"
                  if phase == "auftrag" else
                  "Sind Leistung, Teilrechnungen, Anzahlungen und Rechnungsfristen fachlich geprüft?")
    status = "gesperrt" if frei is not None and frei < 0 else "offen" if gruende else "zur_pruefung"
    return {
        "status": status, "gruende": gruende, "rueckfragen": fragen,
        "hinweis": ("Status nur für die interne Klärung. Ein Mensch entscheidet. Keine Bonitätsbewertung, "
                    "Vertragsentscheidung oder Rechnungssperre. Rechnungsfristen bleiben unberührt."),
    }


def pruefen(*, firmenbuchnummer: str, phase: str, stichtag: str, vorgang: str, betrag: str,
            waehrung: str, kreditrahmen: str | None, posten: list[dict]) -> dict:
    """Summarize a single reconciled company account and one unbooked gross amount in EUR.

    'vorgang' must identify the same item throughout the process. Use separate
    references for partial invoices. The caller must pass the additional balance
    after deposits and prior partial invoices. Pending orders are not inferred.
    """
    if phase not in ("auftrag", "ausgangsrechnung"):
        raise Fehler("Phase muss auftrag oder ausgangsrechnung sein.")
    if waehrung != "EUR":
        raise Fehler("Die Anfrage muss in EUR vorliegen.")
    if not isinstance(posten, list) or len(posten) > MAX_POSTEN:
        raise Fehler(f"Eine Liste mit höchstens {MAX_POSTEN} Posten angeben.")
    firma = _fn(firmenbuchnummer)
    tag = _datum(stichtag, "Stichtag")
    anfrage = _kennung(vorgang, "Anfrage")
    wert = _eur(betrag, "Anfragebetrag", positiv=True)
    rahmen = None if kreditrahmen is None else _eur(kreditrahmen, "Kreditrahmen")
    rows, belege, vorgaenge = [], set(), set()
    for i, row in enumerate(posten, 1):
        try:
            rows.append(_lesen(row, firma, tag, anfrage, belege, vorgaenge))
        except Fehler as exc:
            raise Fehler(f"Posten {i}: {exc}") from exc
    offen = [p for p in rows if p.offen]
    strittig = [p for p in offen if p.strittig]
    spaet = sorted((p for p in offen if not p.strittig and p.faellig < tag),
                   key=lambda p: (p.faellig, p.nummer))
    gemahnt = [p for p in offen if p.mahnstufe]
    gesamt = _summe(offen)
    mit_anfrage = gesamt + wert
    frei = None if rahmen is None else rahmen - mit_anfrage
    historie = _historie(rows)
    return {
        "firmenbuchnummer": firma, "phase": phase, "stichtag": tag.isoformat(), "vorgang": anfrage,
        "waehrung": "EUR", "betrag": _geld(wert), "posten": len(rows), "offene_posten": len(offen),
        "teilbezahlt": sum(p.offen < p.brutto for p in offen),
        "offen": _geld(gesamt), "davon_strittig": _geld(_summe(strittig)),
        "ueberfaellig": _geld(_summe(spaet)), "ueberfaellige_posten": len(spaet),
        "aeltester_rueckstand_tage": (tag - spaet[0].faellig).days if spaet else None,
        "aeltester_beleg": spaet[0].nummer if spaet else None,
        "mahnungen": {"offene_belege": len(gemahnt), "restbetrag": _geld(_summe(gemahnt)),
                      "hoechste_stufe": max((p.mahnstufe for p in gemahnt), default=0)},
        "zahlungsverhalten": historie,
        "mit_anfrage": _geld(mit_anfrage), "kreditrahmen": _geld(rahmen),
        "ueberschreitung_vor_anfrage": _geld(None if rahmen is None else max(Decimal(0), gesamt - rahmen)),
        "rahmen_frei": _geld(None if frei is None else max(Decimal(0), frei)),
        "ueberschreitung": _geld(None if frei is None else max(Decimal(0), -frei)),
        **_klaerung(phase, frei, strittig, spaet, gemahnt, historie),
    }

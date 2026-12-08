"""Output of the travel expenses: per-person tables, the report ``reisekosten.md`` and the BMD booking proposal."""
from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from . import bmd
from .abstimmung import fmt
from .mcp import Fehler, text
from .reisekosten_saetze import AUSLAND_QUELLE, SAETZE, Saetze, fmt_km

if TYPE_CHECKING:
    from .reisekosten import Reise

KONTEN = ("taggeld", "naechtigung", "kilometergeld", "gegenkonto", "buchsymbol")
_ACCOUNT = re.compile(r"^\d{1,9}$")
_SYMBOL = re.compile(r"^[A-Za-z0-9]{1,10}$")
AUSGEZAHLT = "Nichts ist ausgezahlt."
HINWEIS = (AUSGEZAHLT + " Die Beträge sind die steuerfreien Höchstbeträge; was tatsächlich ersetzt "
           "wird, legt der Arbeitgeber fest, und ein Mensch gibt die Auszahlung frei.")


def _land_text(t: dict) -> str:
    r, satz = t["reise"], t["auslandssatz"]
    if satz is not None:
        return satz.bezeichnung
    return f"{r.ausland.land} (unter 3 h)" if r.ausland else "Inland"


def _trip_data(t: dict) -> dict:
    r = t["reise"]
    return {"zeile": r.zeile, "belegnr": r.belegnr, "ziel": r.ziel, "land": _land_text(t),
            "beginn": f"{r.beginn:%d.%m.%Y %H:%M}", "ende": f"{r.ende:%d.%m.%Y %H:%M}", "dauer": _dauer(r),
            "zwoelftel": t["zwoelftel"],
            "taggeld_abschnitte": [{"beginn": a.text, "zwoelftel": a.zwoelftel, "betrag": fmt(a.brutto),
                                    "kuerzung": fmt(a.kuerzung)} for a in t["abschnitte"]],
            "taggeld": fmt(t["taggeld"]), "mahlzeiten_kuerzung": fmt(t["kuerzung"]), "naechte": t["naechte"],
            "naechtigung_belegt": r.naechtigung_belegt, "naechtigungsgeld": fmt(t["naechtigung"]),
            "km": fmt_km(r.km), "mitfahrer": r.mitfahrer, "kilometergeld": fmt(t["kilometergeld"]),
            "kilometergeld_nicht_steuerfrei": fmt(t["km_geld"] - t["kilometergeld"]),
            "steuerfrei": fmt(t["steuerfrei"]), "saetze_ab": f"{t['saetze'].ab:%d.%m.%Y}",
            "hinweise": t["hinweise"] + t["offen"]}


def _dauer(r: Reise) -> str:
    minutes = int((r.ende - r.beginn).total_seconds() // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min"


def summen(trips: list[dict]) -> dict:
    def total(key: str) -> str:
        return fmt(sum((t[key] for t in trips), Decimal(0)))
    return {"anzahl": len(trips), "taggeld": total("taggeld"), "naechtigungsgeld": total("naechtigung"),
            "kilometergeld": total("kilometergeld"), "steuerfrei": total("steuerfrei")}


def personen(trips: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for t in trips:
        groups.setdefault(" ".join(t["reise"].person.casefold().split()), []).append(t)
    return sorted(({"person": g[0]["reise"].person, "reisen": [_trip_data(t) for t in g], **summen(g)}
                   for g in groups.values()), key=lambda p: p["person"].casefold())


# --- booking proposal ------------------------------------------------------------------------

def kontenplan(value: object) -> dict | None:
    """``taggeld=7360; naechtigung=7365; kilometergeld=7340; gegenkonto=3640; buchsymbol=SO``,
    optional ``steuercode=``; None when not given. Accounts come from the office, never a default."""
    if value is None:
        return None
    raw = text(value, "konten", limit=500)
    spec = {}
    for part in filter(None, (p.strip() for p in raw.split(";"))):
        key, _, val = part.partition("=")
        spec[key.strip().lower()] = val.strip()
    unknown = set(spec) - set(KONTEN) - {"steuercode"}
    missing = [k for k in KONTEN if not spec.get(k)]
    if unknown or missing:
        raise Fehler(f"konten: {', '.join(missing or sorted(unknown))} fehlt oder ist unbekannt; angeben wie "
                     "taggeld=7360; naechtigung=7365; kilometergeld=7340; gegenkonto=3640; buchsymbol=SO")
    for key in ("taggeld", "naechtigung", "kilometergeld", "gegenkonto"):
        if not _ACCOUNT.match(spec[key]):
            raise Fehler(f"konten: {key}={spec[key]} ist keine Kontonummer")
    if not _SYMBOL.match(spec["buchsymbol"]) or not re.fullmatch(r"[A-Za-z0-9]{0,10}", spec.get("steuercode", "")):
        raise Fehler("konten: buchsymbol und steuercode nur Buchstaben und Ziffern, höchstens 10 Zeichen")
    return {**spec, "steuercode": spec.get("steuercode", "")}


def _buchungstext(art: str, r: Reise) -> str:
    return re.sub(r"[;\r\n]+", " ", f"{art} {r.person} {r.ziel}")[:60].strip()


def buchungszeilen(trips: list[dict], konten: dict) -> list[list[str]]:
    rows = []
    for t in trips:
        r = t["reise"]
        for art, key, amount in (("Taggeld", "taggeld", t["taggeld"]), ("Nächtigung", "naechtigung", t["naechtigung"]),
                                 ("Kilometergeld", "kilometergeld", t["kilometergeld"])):
            if amount > 0:
                rows.append(["0", konten[key], konten["gegenkonto"], r.belegnr, f"{r.ende:%d.%m.%Y}",
                             konten["buchsymbol"], "1", "0", konten["steuercode"], fmt(amount), "0,00",
                             _buchungstext(art, r)])
    return rows


def buchungen_csv(rows: list[list[str]]) -> str:
    return "\n".join(";".join(row) for row in [list(bmd.REQUIRED), *rows]) + "\n"


# --- report ----------------------------------------------------------------------------------

def _cell(value: object) -> str:
    return re.sub(r"\s+", " ", str("" if value is None else value).replace("|", "/")).strip()


def _md_table(header: list[str], rows: list[list[object]]) -> list[str]:
    if not rows:
        return ["Keine."]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]


def _naechtigung_text(t: dict) -> str:
    if t["naechtigung_belegt"] is True:
        return f"{t['naechte']} laut Beleg"
    return f"{t['naechte']} × pauschal = {t['naechtigungsgeld']}" if t["naechte"] else "–"


def _person_lines(p: dict) -> list[str]:
    lines = ["", f"## {_cell(p['person'])}", ""]
    lines += _md_table(["Beleg", "Ziel", "Land", "Beginn", "Ende", "Dauer", "Zwölftel", "Kürzung Mahlzeiten",
                        "Taggeld", "Nächte", "km (Mitfahrer)", "Kilometergeld", "Steuerfrei", "Hinweis"],
                       [[t["belegnr"], t["ziel"], t["land"], t["beginn"], t["ende"], t["dauer"], t["zwoelftel"],
                         t["mahlzeiten_kuerzung"], t["taggeld"], _naechtigung_text(t),
                         f"{t['km']} ({t['mitfahrer']})", t["kilometergeld"], t["steuerfrei"],
                         "; ".join(t["hinweise"])] for t in p["reisen"]])
    return lines + ["", f"Summe steuerfrei {_cell(p['person'])}: Taggeld {p['taggeld']}, Nächtigungsgeld "
                        f"{p['naechtigungsgeld']}, Kilometergeld {p['kilometergeld']}, gesamt **{p['steuerfrei']}**"]


def markdown(result: dict) -> str:
    s = result["summen"]
    lines = ["# Reisekosten", "", f"Abrechnung des Taggelds nach {result['abrechnung']}. "
             f"{'Jahr ' + str(result['jahr']) + '. ' if result['jahr'] else ''}Inlands- und Auslandsreisen.", "",
             f"**{AUSGEZAHLT}**{HINWEIS[len(AUSGEZAHLT):]}", "", "Rechtsgrundlage: " + result["rechtsgrundlage"], "",
             "## Zusammenfassung", ""]
    lines += _md_table(["", "Betrag"], [["Reisen berechnet", s["anzahl"]], ["Taggeld", s["taggeld"]],
                                        ["Nächtigungsgeld pauschal", s["naechtigungsgeld"]],
                                        ["Kilometergeld", s["kilometergeld"]], ["Summe steuerfrei", s["steuerfrei"]],
                                        ["Offene Punkte", len(result["offene_punkte"])]])
    for p in result["personen"]:
        lines += _person_lines(p)
    lines += ["", "## Offene Punkte", ""]
    lines += _md_table(["Zeile", "Person", "Ziel", "Grund", "Berechnet"],
                       [[o["zeile"], o["person"], o["ziel"], o["grund"], "ja" if o["berechnet"] else "nein"]
                        for o in result["offene_punkte"]])
    lines += ["", "## Buchungsvorschlag", "", result["buchungen"]["text"]]
    return "\n".join(lines) + "\n"


# --- booking file and legal basis ----------------------------------------------------------

def buchungen_schreiben(trips: list[dict], konten: dict | None, target: Path) -> dict:
    """Write and check the booking proposal; without accounts or amounts no file (an old one is removed)."""
    rows = buchungszeilen(trips, konten) if konten else []
    if not rows:
        target.unlink(missing_ok=True)
        reason = ("Konten der Kanzlei fehlen (Argument konten): kein Buchungsvorschlag geschrieben, Konten nie "
                  "geraten" if konten is None else "keine Beträge zu buchen")
        return {"datei": None, "zeilen": 0, "passed": None, "problems": [], "text": reason}
    content = buchungen_csv(rows)
    check = bmd.check_import(content)
    target.write_text(content, encoding="utf-8")
    state = "bestanden" if not check["problems"] else "NICHT bestanden"
    return {"datei": str(target), "zeilen": len(rows), "passed": not check["problems"], "problems": check["problems"],
            "text": f"{target.name}: {len(rows)} Zeilen, Summe {check['betrag_summe']}, Prüfung wie "
                    f"bmd_import_pruefen {state}. Gebucht sind nur steuerfreie Beträge; Nächtigungen laut Beleg "
                    "kommen mit der Hotelrechnung."}


def rechtsgrundlage(trips: list[dict]) -> str:
    used = sorted({t["saetze"] for t in trips}, key=lambda s: s.ab) or [SAETZE[-1]]
    parts = [_saetze_text(s) for s in used]
    if any(t["auslandssatz"] for t in trips):
        parts.append("Ausland: Taggeld und Nächtigungsgeld des Ziellandes ab dem Grenzübertritt (bei Flügen Abflug "
                     "und Ankunft in Österreich), nur bei mehr als 3 h im Ausland, zwei bezahlte Mahlzeiten je "
                     f"Abschnitt lassen ein Drittel ({AUSLAND_QUELLE})")
    return " | ".join(parts)


def _saetze_text(s: Saetze) -> str:
    return (f"ab {s.ab:%d.%m.%Y}: Taggeld {fmt(s.taggeld)} je 24 h (ein Zwölftel je angefangene Stunde, nur über "
            f"3 h), Kürzung {fmt(s.mahlzeit)} je bezahltem Mittag- oder Abendessen, Nächtigungsgeld pauschal "
            f"{fmt(s.naechtigung)} ohne Beleg, Kilometergeld {fmt(s.km)} je km plus {fmt(s.mitfahrer)} je Mitfahrer "
            f"und km, steuerfrei bis {fmt(s.km_grenze_euro)} Kilometergeld ({fmt_km(s.km_grenze)} km) je Person und "
            f"Kalenderjahr ({s.quelle})")

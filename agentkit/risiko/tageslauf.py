"""Local receivables worklist. Each run evaluates an explicitly supplied snapshot."""
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile

from ..mcp import Fehler, bounded_read, inside


def auswerten(root: Path, source: Path, day: str, *, fresh=False):
    from .forderungen import pruefen
    if not root.is_absolute() or root == root.parent:
        raise Fehler("Eigenen absoluten Mandantenordner angeben.")
    source = inside(root, source)
    stop = inside(root, root / "STOP")
    if stop.exists():
        raise Fehler("STOP ist gesetzt. Tageslauf ausgesetzt.")
    if source.suffix.lower() != ".csv":
        raise Fehler("CSV-Datei mit den offenen Posten angeben.")
    data = bounded_read(source, 2_000_000)
    if fresh and datetime.fromtimestamp(source.stat().st_mtime).date() != date.today():
        raise Fehler("Der heutige OP-Export fehlt. Keine neue Arbeitsliste erstellt.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise Fehler("Offene Posten als UTF-8-CSV exportieren.") from None
    result = pruefen(text, day)
    return {**result, "eingabe_sha256": hashlib.sha256(data).hexdigest(),
            "hinweis": "Entwürfe vor Verwendung mit dem aktuellen Zahlungseingang abgleichen. Kein Versand."}


def _save(root, source, result):
    target = inside(root, root / ("Forderungen-" + date.today().isoformat() + ".json"))
    content = json.dumps(result, ensure_ascii=False, indent=2)
    if target.exists():
        if bounded_read(target, 20_000_000) == content.encode("utf-8"):
            return target
        raise Fehler("Abweichende Tagesliste liegt bereits vor. Vor einem erneuten Lauf prüfen und archivieren.")
    # Link only a fully written file, without replacing an earlier result of a concurrent run.
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        if inside(root, root / "STOP").exists() or date.today().isoformat() != result["stichtag"]:
            raise Fehler("STOP oder Datumswechsel. Keine Tagesliste erstellt.")
        if auswerten(root, source, result["stichtag"], fresh=True) != result:
            raise Fehler("Export geändert. Bitte erneut prüfen.")
        os.link(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def run(args):
    root, source = args.ordner, args.datei
    environment = os.environ.get("AGENTKIT_ROOT")
    if environment and root.resolve() != Path(environment).resolve():
        raise Fehler("Abweichender Mandantenordner.")
    day = args.stichtag or date.today().isoformat()
    result = auswerten(root, source, day, fresh=args.taeglich)
    if args.taeglich:
        print(_save(root, source, result))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def register(sub):
    parser = sub.add_parser("forderungen", help="Offene Rechnungen priorisieren und Entwürfe vorbereiten")
    parser.add_argument("--ordner", required=True, type=Path, help="Absoluter Mandantenordner")
    parser.add_argument("--datei", required=True, type=Path, help="Absoluter Pfad zur UTF-8-CSV")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stichtag", help="Auswertungstag JJJJ-MM-TT, sonst heute")
    mode.add_argument("--taeglich", action="store_true", help="Frischen Export prüfen und Tagesliste im Ordner ablegen")
    parser.set_defaults(func=run)

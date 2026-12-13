"""Check the exact package contents before installation, including all evaluation fixtures."""
from base64 import urlsafe_b64encode
import csv
from email.parser import BytesParser
import hashlib
import io
from pathlib import Path
import sys
import tomllib
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]


def _check_metadata(package, project, prefix):
    metadata = BytesParser().parsebytes(package.read(prefix + "METADATA"))
    wheel = BytesParser().parsebytes(package.read(prefix + "WHEEL"))
    if (metadata.get_all("Version") != [project["version"]] or metadata.get_all("Name") != [project["name"]]
            or wheel.get_all("Tag") != ["py3-none-any"] or wheel.get_all("Root-Is-Purelib") != ["true"]):
        raise ValueError("Paketname, Version oder Plattform widersprechen dem Quellstand.")
    entry = package.read(prefix + "entry_points.txt").decode().splitlines()
    if entry != ["[console_scripts]", "agentkit = " + project["scripts"]["agentkit"]]:
        raise ValueError("Unerwarteter Startbefehl im Wheel.")
    record = prefix + "RECORD"
    expected = [[record, "", ""]]
    for name in package.namelist():
        if name != record:
            data = package.read(name)
            digest = urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            expected.append([name, "sha256=" + digest, str(len(data))])
    if sorted(csv.reader(io.StringIO(package.read(record).decode()))) != sorted(expected):
        raise ValueError("RECORD enthält ungültige Dateinamen oder Prüfsummen.")


def check(wheel: Path) -> bytes:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    stem = f"company_agentkit-{project['version']}"
    if wheel.name != stem + "-py3-none-any.whl":
        raise ValueError("Falscher Dateiname oder Version des Wheels.")
    prefix = stem + ".dist-info/"
    metadata = {prefix + f for f in ("METADATA", "WHEEL", "entry_points.txt", "top_level.txt", "RECORD")}
    expected = {p.relative_to(ROOT).as_posix(): p for p in (ROOT / "agentkit").rglob("*")
                if p.is_file() and "__pycache__" not in p.parts and p.suffix not in {".pyc", ".pyo"}}
    data = wheel.read_bytes()
    with ZipFile(io.BytesIO(data)) as package:
        names = set(package.namelist())
        if len(names) != len(package.infolist()):
            raise ValueError("Doppelte Paketdateien im Wheel")
        different = sorted((expected.keys() | metadata) ^ names)
        different += [n for n in names & expected.keys() if package.read(n) != expected[n].read_bytes()]
        if different:
            raise ValueError("Wheel weicht vom Quellstand ab. In einem frischen Checkout bauen. " + str(different))
        _check_metadata(package, project, prefix)
    print(f"{wheel.name}: {len(expected)} Paketdateien unverändert und vollständig.")
    return data


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Aufruf: python scripts/check_wheel.py <Paket.whl>")
    try:
        check(Path(sys.argv[1]))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

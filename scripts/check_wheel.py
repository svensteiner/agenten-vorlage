"""Check the exact package contents before installation, including all evaluation fixtures."""
from pathlib import Path
from zipfile import ZipFile
import sys


def check(wheel: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    expected = {p.relative_to(root).as_posix(): p for p in (root / "agentkit").rglob("*")
                if p.is_file() and "__pycache__" not in p.parts and p.suffix not in {".pyc", ".pyo"}}
    with ZipFile(wheel) as package:
        names = [name for name in package.namelist() if name.startswith("agentkit/") and not name.endswith("/")]
        if len(set(names)) != len(names):
            raise SystemExit("Doppelte Paketdateien im Wheel")
        different = sorted(expected.keys() ^ set(names))
        different += [n for n in names if n in expected and package.read(n) != expected[n].read_bytes()]
        if different:
            raise SystemExit("Wheel weicht vom Quellstand ab. In einem frischen Checkout bauen. " + str(different))
    print(f"{wheel.name}: {len(expected)} Paketdateien unverändert und vollständig.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Aufruf: python scripts/check_wheel.py <Paket.whl>")
    check(Path(sys.argv[1]))

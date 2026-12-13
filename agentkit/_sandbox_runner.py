"""Executed only inside an ephemeral container. Input arrives over stdin."""
import base64
import io
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import tempfile
import sys
import zipfile

PYTEST = """
import hashlib, json, os, sys
fd = int(sys.argv.pop())
sys.path.insert(0, '/work/deps')
import pytest
sys.path.insert(0, '/work/source')

class Results:
    def __init__(self):
        self.passed = self.failed = self.invalid = self.assertions = 0
        self.nodes = []

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_makereport(self, item, call):
        if call.when == 'call' and call.excinfo is not None and call.excinfo.errisinstance(AssertionError):
            self.assertions += 1

    def pytest_deselected(self, items):
        self.invalid += len(items)

    def pytest_runtest_logreport(self, report):
        if report.skipped or hasattr(report, 'wasxfail') or (report.failed and report.when != 'call'):
            self.invalid += 1
        elif report.when == 'call':
            self.nodes.append(report.nodeid)
            if report.passed:
                self.passed += 1
            elif report.failed:
                self.failed += 1

stats = Results()
rc = pytest.main(['-q', '-p', 'no:cacheprovider', '--tb=short', '--', sys.argv[1]], plugins=[stats])
if stats.invalid or not (stats.passed + stats.failed) or rc not in (0, 1) or bool(rc) != bool(stats.failed):
    sys.exit(2)
summary = dict(passed=stats.passed, failed=stats.failed, assertions=stats.assertions,
               inventory=hashlib.sha256(json.dumps(sorted(stats.nodes)).encode()).hexdigest())
os.write(fd, json.dumps(summary).encode())
# Unexpected exit (including os._exit(0)) never produces a valid completion status.
sys.exit(41 if stats.failed else 40)
"""


def unchanged(root, original):
    seen = set()
    for current, dirs, names in os.walk(root):
        if any((Path(current) / d).is_symlink() for d in dirs):
            return False
        for name in names:
            path = Path(current) / name
            key = path.relative_to(root).as_posix()
            info = path.lstat()
            if key not in original or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return False
            if info.st_size != len(original[key]) or path.read_bytes() != original[key]:
                return False
            seen.add(key)
    return seen == original.keys()


def _expired(*_):
    raise TimeoutError("Testabbruch nach 90 Sekunden")


def execute(summary):
    if os.getuid() != 65534 or set(os.listdir("/sys/class/net")) != {"lo"}:
        return 2, "Unzulässige Containerumgebung."
    request = json.load(sys.stdin.buffer)
    for wheel in request["wheels"].values():
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(wheel))) as package:
            package.extractall("/work/deps")
    files = {path: base64.b64decode(data) for path, data in request["files"].items()}
    root = Path("/work/source")
    for path, content in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", PYTEST, request["target"], str(summary.fileno())],
                            cwd=root, pass_fds=(summary.fileno(),),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env={"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "HOME": "/work", "TMPDIR": "/work", "LANG": "C.UTF-8"})
    signal.signal(signal.SIGALRM, _expired)
    signal.alarm(90)
    try:
        data = proc.stdout.read(128_001)
        if len(data) > 128_000:
            return 2, "Testprotokoll zu groß."
        rc = proc.wait(timeout=90)
    except TimeoutError:
        return 2, "Testabbruch nach 90 Sekunden."
    finally:
        signal.alarm(0)
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if not unchanged(root, files):
        return 2, "Test hat Dateien verändert."
    return {40: 0, 41: 1}.get(rc, 2), data.decode("utf-8", "replace")[-3000:]


if __name__ == "__main__":
    with tempfile.TemporaryFile(dir="/work") as summary:
        code, output = execute(summary)
        report = {"rc": code, "text": output}
        if code in (0, 1):
            summary.seek(0)
            try:
                payload = summary.read(1025)
                if len(payload) > 1024:
                    raise ValueError
                report["stats"] = json.loads(payload)
            except (ValueError, RecursionError):
                report = {"rc": 2, "text": "Testabschluss fehlt oder ist ungültig."}
        print(json.dumps(report))

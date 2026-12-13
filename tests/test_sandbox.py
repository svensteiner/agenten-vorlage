"""Release gate for the actual Docker backend. No credentials or external services needed."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from agentkit import sandbox
from agentkit.mcp import Fehler


class RunnerTests(unittest.TestCase):
    def test_incomplete_or_inconsistent_stats_block_release(self):
        stats = {"passed": 1, "failed": 0, "assertions": 0, "inventory": "a"*64}
        for invalid in [None, {}, {**stats, "passed": True}, {**stats, "passed": 0}, {**stats, "failed": 1},
                        {**stats, "assertions": 1}, {**stats, "inventory": ""}]:
            response = json.dumps({"rc": 0, "text": "90 passed", "stats": invalid}).encode()
            with self.subTest(stats=invalid), patch.object(sandbox, "_wheels", return_value={}), \
                    patch.object(sandbox, "_docker", return_value=subprocess.CompletedProcess([], 0, response)), \
                    self.assertRaises(Fehler):
                sandbox.run({"test_a.py": b""}, "test_a.py")

    def test_refuse_mutated_or_absent_dependencies(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(sandbox, "_cache", return_value=Path(folder)):
            with self.assertRaises(Fehler):
                sandbox._wheels()
            for name in sandbox.PINS:
                (Path(folder) / name).write_bytes(b"wrong")
            with self.assertRaises(Fehler):
                sandbox._wheels()

    def test_refuse_invalid_context_and_missing_docker(self):
        for path in ("../outside.py", "/root/secrets.py", "path/.env", "a\\b.py", "bad:device.py"):
            with self.subTest(path=path), self.assertRaises(Fehler):
                sandbox.run({path: b""}, "tests")
        with patch.object(sandbox, "_wheels", return_value={}), \
                patch.object(subprocess, "run", side_effect=FileNotFoundError), self.assertRaises(Fehler):
            sandbox.run({"test_a.py": b""}, "test_a.py")

    def test_no_model_secret_remote_host_or_bind_mount(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "example", "DOCKER_HOST": "not-local"}), \
                patch.object(sandbox, "_wheels", return_value={}), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 125, b"", b"")) as proc:
            with self.assertRaises(Fehler):
                sandbox.run({"test_a.py": b""}, "test_a.py")
        args, kwargs = proc.call_args
        self.assertNotIn("ANTHROPIC_API_KEY", kwargs["env"])
        self.assertNotIn("DOCKER_HOST", kwargs["env"])
        for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                     "--user=65534:65534", "--pull=never"):
            self.assertIn(flag, args[0])
        self.assertFalse(any(arg.startswith(("-v", "--volume", "--mount")) for arg in args[0]))


@unittest.skipUnless(os.environ.get("AGENTKIT_CONTAINER_TESTS") == "1", "requires prepared Docker test image")
class IsolationTests(unittest.TestCase):
    def test_failure_type_independent_of_pytest_console_output(self):
        code = b"""def test_error():
    print('assert False ' * 2000)
    assert int('not an integer')

def test_failure():
    assert 0
"""
        output = sandbox.run({"test_a.py": code}, "test_a.py")
        self.assertEqual((1, 0, 2, 1), (output.rc, output.passed, output.failed, output.assertions))
        self.assertEqual(len(output.text), 3000)

    def test_host_files_network_environment_and_identity(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"AGENTKIT_SENTINEL": "host-only"}):
            marker = Path(tmp) / "host.txt"
            marker.write_bytes(b"private")
            probe = f"""import os, socket, pathlib, pytest
def test_boundaries():
    assert os.getuid() == 65534
    assert "AGENTKIT_SENTINEL" not in os.environ
    assert not pathlib.Path({str(marker)!r}).exists()
    assert not pathlib.Path('/var/run/docker.sock').exists()
    assert not pathlib.Path('/mnt/c/Users').exists()
    assert set(os.listdir('/sys/class/net')) == {{'lo'}}
    assert not any(line.startswith('CapEff:') and int(line.split()[1], 16)
                   for line in pathlib.Path('/proc/self/status').read_text().splitlines())
    with pytest.raises(OSError):
        pathlib.Path('/usr/local/bin/not-allowed').touch()
    with socket.socket() as sock, pytest.raises(OSError):
        sock.settimeout(0.5)
        sock.connect(('192.0.2.1', 12345))
"""
            rc, text = sandbox.run({"test_boundaries.py": probe.encode()}, "test_boundaries.py")
            self.assertEqual(0, rc, text)
            self.assertIn("1 passed", text)

    def test_sandbox_fails_closed_for_excessive_output(self):
        code = b"def test_loud():\n    print('a'*140000)\n    assert False\n"
        rc, text = sandbox.run({"test_loud.py": code}, "test_loud.py")
        self.assertEqual(2, rc)
        self.assertIn("zu groß", text)

    def test_mutation_and_false_pass_are_not_accepted(self):
        for code in ("from pathlib import Path\nPath('other.py').touch()",
                     "import os\nprint('1 passed', flush=True)\nos._exit(0)",
                     "import pytest\n@pytest.mark.skip\ndef test_skipped(): pass",
                     "import pytest\n@pytest.mark.xfail\ndef test_expected(): assert False"):
            with self.subTest(code=code):
                rc, text = sandbox.run({"test_bad.py": (code + "\ndef test_a(): assert True\n").encode()}, "test_bad.py")
                self.assertNotEqual(0, rc, text)

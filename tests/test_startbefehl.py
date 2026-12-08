"""The start command in German hints: the one that starts this very interpreter."""

import subprocess
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import startbefehl


def which(found: dict):
    return lambda name: found.get(name)


class StartbefehlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.scripts = self.base / "Scripts"
        self.scripts.mkdir()
        self.script = self.scripts / "agentkit.exe"
        self.script.write_bytes(b"")
        self.other = self.base / "anderes"
        self.other.mkdir()
        (self.other / "agentkit.exe").write_bytes(b"")
        self.stub = self.base / "python.exe"  # e.g. the Microsoft Store stub
        self.stub.write_bytes(b"")
        dirs = patch.object(startbefehl, "_script_dirs", return_value=[self.scripts])
        dirs.start()
        self.addCleanup(dirs.stop)

    def command(self, found: dict, launcher: str | None = None) -> str:
        with patch.object(startbefehl.shutil, "which", side_effect=which(found)), \
                patch.object(startbefehl, "_launcher_interpreter", return_value=launcher):
            return startbefehl.ermitteln()

    def test_own_script_on_path(self):
        self.assertEqual("agentkit", self.command({"agentkit": str(self.script), "python": sys.executable}))

    def test_python_on_path_when_the_script_belongs_to_another_python(self):
        found = {"agentkit": str(self.other / "agentkit.exe"), "python": sys.executable}
        self.assertEqual("python -m agentkit", self.command(found))

    def test_launcher_when_python_is_another_interpreter(self):
        self.assertEqual("py -3 -m agentkit", self.command({"python": str(self.stub)}, launcher=sys.executable))

    def test_full_path_when_nothing_else_starts_this_interpreter(self):
        expected = startbefehl._full_path(sys.executable, startbefehl.os.name == "nt")
        self.assertIn(sys.executable, expected)
        self.assertEqual(expected, self.command({"python": str(self.stub)}, launcher=str(self.stub)))
        self.assertEqual(expected, self.command({}))

    def test_full_path_is_quoted_when_it_has_spaces(self):
        self.assertEqual(r"C:\Python312\python.exe -m agentkit",
                         startbefehl._full_path(r"C:\Python312\python.exe", windows=True))
        self.assertEqual(r"& 'C:\Program Files\Python312\python.exe' -m agentkit",
                         startbefehl._full_path(r"C:\Program Files\Python312\python.exe", windows=True))
        self.assertEqual(r"C:\Users\Müller\py\python.exe -m agentkit",
                         startbefehl._full_path(r"C:\Users\Müller\py\python.exe", windows=True))

    def test_full_path_keeps_powershell_special_characters_literal(self):
        for path, expected in ((r"C:\Users\Max(Kanzlei)\python.exe", r"& 'C:\Users\Max(Kanzlei)\python.exe'"),
                               (r"C:\Users\O'Brien\python.exe", r"& 'C:\Users\O''Brien\python.exe'"),
                               (r"C:\Users\a$b&c\python.exe", r"& 'C:\Users\a$b&c\python.exe'")):
            with self.subTest(path=path):
                self.assertEqual(expected + " -m agentkit", startbefehl._full_path(path, windows=True))
        self.assertEqual("'/opt/mein python/bin/python3' -m agentkit",
                         startbefehl._full_path("/opt/mein python/bin/python3", windows=False))

    def test_computed_once_per_process(self):
        startbefehl.befehl.cache_clear()
        self.addCleanup(startbefehl.befehl.cache_clear)
        with patch.object(startbefehl, "ermitteln", return_value="py -3 -m agentkit") as compute:
            self.assertEqual("py -3 -m agentkit", startbefehl.befehl())
            self.assertEqual("py -3 -m agentkit", startbefehl.befehl())
        self.assertEqual(1, compute.call_count)


class LauncherTests(unittest.TestCase):
    def run_launcher(self, result=None, error=None, launcher="C:/Windows/py.exe"):
        with patch.object(startbefehl.shutil, "which", return_value=launcher), \
                patch.object(startbefehl.subprocess, "run", return_value=result, side_effect=error) as run:
            return startbefehl._launcher_interpreter(), run

    def test_reports_the_interpreter_py_starts(self):
        done = subprocess.CompletedProcess([], 0, stdout="C:\\Python312\\python.exe\n", stderr="")
        found, run = self.run_launcher(done)
        self.assertEqual("C:\\Python312\\python.exe", found)
        self.assertEqual(["C:/Windows/py.exe", "-3", "-c"], run.call_args.args[0][:3])

    def test_no_launcher_failed_launcher_and_no_output(self):
        self.assertIsNone(self.run_launcher(launcher=None)[0])
        self.assertIsNone(self.run_launcher(error=OSError("kaputt"))[0])
        self.assertIsNone(self.run_launcher(error=subprocess.TimeoutExpired("py", 10))[0])
        self.assertIsNone(self.run_launcher(subprocess.CompletedProcess([], 103, stdout="", stderr="no 3"))[0])
        self.assertIsNone(self.run_launcher(subprocess.CompletedProcess([], 0, stdout="", stderr=""))[0])

    def test_script_dirs_of_this_interpreter(self):
        found = startbefehl._script_dirs()
        self.assertTrue(found)
        self.assertIn(Path(sysconfig.get_path("scripts")), found)

    def test_script_dirs_without_a_user_scheme(self):
        def get_path(name, scheme=None):
            if scheme:
                raise KeyError(scheme)
            return "/opt/py/bin"

        with patch.object(startbefehl.sysconfig, "get_path", side_effect=get_path):
            self.assertEqual([Path("/opt/py/bin")], startbefehl._script_dirs())

    def test_module_prints_the_command_for_the_installer(self):
        done = subprocess.run([sys.executable, "-m", "agentkit.startbefehl"], capture_output=True, text=True,
                              timeout=60, check=True)
        self.assertEqual(startbefehl.ermitteln(), done.stdout.strip())
        done = subprocess.run([sys.executable, "-m", "agentkit.startbefehl", "beispiel", "finanzanalyse"],
                              capture_output=True, text=True, timeout=60, check=True)
        self.assertEqual(startbefehl.ermitteln() + " beispiel finanzanalyse", done.stdout.strip())

    def test_same_file_tolerates_missing_paths(self):
        self.assertFalse(startbefehl._same_file(None, sys.executable))
        self.assertFalse(startbefehl._same_file("/gibt/es/nicht", sys.executable))
        self.assertTrue(startbefehl._same_file(sys.executable, sys.executable))


if __name__ == "__main__":
    unittest.main()

"""Exercise the actual OpenWorker app twice against a fresh, disposable AgentKit install."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from agentkit import spezialisten

SERVER = """
import os, sys, threading
import uvicorn
from coworker.server.run import build_app
from coworker.server.ws_guard import GuardedServer

app = build_app(sys.argv[1], 'anthropic:claude-sonnet-5-5', 'interactive')
server = GuardedServer(uvicorn.Config(app, host='127.0.0.1', port=int(os.environ['COWORKER_PORT'])))
def shutdown():
    sys.stdin.buffer.readline()
    server.should_exit = True
threading.Thread(target=shutdown, daemon=True).start()
server.run()
"""


def startup(python, workspace, env):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    token = secrets.token_hex(32)
    request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/personas", headers={"X-OpenWorker-Token": token})
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    server_env = {**env, "COWORKER_PORT": str(port), "COWORKER_API_TOKEN": token}
    with subprocess.Popen([python, "-I", "-c", SERVER, str(workspace)], env=server_env, cwd=workspace,
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        try:
            deadline = time.monotonic() + 90
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    with client.open(request, timeout=5) as response:
                        entries = json.load(response)["personas"]
                    return sorted(row["id"] for row in entries if row["enabled"] and row["surfaced"]
                                  and row["id"] in spezialisten.ids())
                except OSError:
                    time.sleep(.3)
            raise RuntimeError("Lokaler OpenWorker hat keine Rollenliste geliefert.")
        finally:
            try:
                proc.communicate(input=b"stop\n", timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            if proc.returncode:
                raise RuntimeError(f"OpenWorker-Prozess mit Code {proc.returncode} beendet.")


def exercise(python):
    with tempfile.TemporaryDirectory(prefix="ak-boot-") as root:
        base = Path(root).resolve()
        state, workspace = base / "state", base / "workspace"
        workspace.mkdir()
        state.mkdir()
        env = {k: v for k, v in os.environ.items() if k.upper() in
               {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "LANG", "TMPDIR"}}
        env.update(dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"), str(base)))
        env.update(COWORKER_STATE_DIR=str(state), PYTHONUTF8="1")
        subprocess.run([sys.executable, "-I", "-m", "agentkit", "einrichten", "--ordner", str(workspace)],
                       cwd=workspace, env=env, timeout=60, check=True, stdout=subprocess.DEVNULL)
        servers = json.loads((state / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]
        expected = {spezialisten.SERVER_PREFIX + s for s in spezialisten.servers(spezialisten.ids())}
        if set(servers) != expected or any(Path(s["env"]["AGENTKIT_ROOT"]) != workspace for s in servers.values()):
            raise RuntimeError("Werkzeugkonfiguration oder Ordnergrenze fehlerhaft.")
        for n in (1, 2):
            roles = startup(python, workspace, env)
            if roles != spezialisten.ids():
                raise RuntimeError(f"Nach Start {n} fehlen Rollen: {sorted(set(spezialisten.ids()) - set(roles))}")
            print(f"Start {n}: {len(roles)} Rollen sichtbar und aktiv, {len(servers)} Server konfiguriert.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("python", type=Path, help="Python der OpenWorker-Umgebung")
    exercise(parser.parse_args().python.absolute())

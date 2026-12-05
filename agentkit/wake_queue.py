"""Local, opt-in wake queue for trusted operator tasks. No connector or scheduler service."""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable

from .contracts import ContractError
from .storage import lock

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY,
  source TEXT NOT NULL,
  key TEXT NOT NULL,
  task TEXT NOT NULL,
  run_id TEXT NOT NULL UNIQUE,
  state TEXT NOT NULL DEFAULT 'pending',
  UNIQUE (source, key)
);
CREATE TABLE IF NOT EXISTS timers (
  key TEXT PRIMARY KEY,
  first_due INTEGER NOT NULL,
  next_due INTEGER,
  every_seconds INTEGER NOT NULL,
  task TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
  seq INTEGER PRIMARY KEY,
  run_id TEXT NOT NULL UNIQUE,
  state TEXT NOT NULL
);
"""
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
_OUTCOMES = {"completed", "blocked", "awaiting_approval", "needs_attention"}


def _key(value: str) -> str:
    if not _NAME.fullmatch(value):
        raise ContractError("Use 1-80 letters, digits, dots, hyphens or underscores for the key.")
    return value


def _task(value: str) -> str:
    if not value.strip() or len(value.encode("utf-8")) > 8192:
        raise ContractError("Task must contain 1-8192 UTF-8 bytes.")
    return value


def parse_due(value: str) -> int:
    moment = datetime.fromisoformat(value)
    if moment.utcoffset() is None or moment.microsecond:
        raise ContractError("Use ISO 8601 with explicit UTC offset and whole seconds.")
    return int(moment.timestamp())


class WakeQueue:
    def __init__(self, pack: Path):
        pack = pack.resolve()
        if not (pack / "agent.json").is_file():
            raise ContractError("Expected an existing agent pack.")
        root = pack / ".agentkit-awake"
        if root.resolve() != root:
            raise ContractError("Wake state must stay inside the agent pack.")
        root.mkdir(exist_ok=True)
        self.root = root
        self.pack = pack

    def _local(self, name: str) -> Path:
        path = self.root / name
        if path.resolve() != path:
            raise ContractError("Wake state must stay inside the agent pack.")
        return path

    @contextmanager
    def _transaction(self):
        path = self._local("queue.sqlite3")
        with closing(sqlite3.connect(path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(_SCHEMA)
            # Serialize claim/insert and schedule advancement, never model work.
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    @staticmethod
    def _insert(db, source: str, key: str, task: str) -> dict:
        row = db.execute(
            "SELECT task, run_id, state FROM events WHERE source = ? AND key = ?", (source, key)
        ).fetchone()
        if row:
            if row["task"] != task:
                raise ContractError("Event key already exists with different input.")
            return {"run_id": row["run_id"], "state": row["state"], "duplicate": True}
        run_id = uuid.uuid4().hex
        db.execute(
            "INSERT INTO events(source,key,task,run_id) VALUES(?,?,?,?)", (source, key, task, run_id)
        )
        return {"run_id": run_id, "state": "pending", "duplicate": False}

    def enqueue(self, key: str, task: str) -> dict:
        with self._transaction() as db:
            return self._insert(db, "manual", _key(key), _task(task))

    def schedule(self, key: str, due: int, task: str, every_seconds: int = 0) -> dict:
        key, task = _key(key), _task(task)
        if every_seconds != 0 and not 60 <= every_seconds <= 366 * 86400:
            raise ContractError("Recurring interval must be between 60 seconds and 366 days.")
        with self._transaction() as db:
            row = db.execute(
                "SELECT first_due, every_seconds, task, next_due FROM timers WHERE key=?", (key,)
            ).fetchone()
            if row:
                if tuple(row)[:3] != (due, every_seconds, task):
                    raise ContractError("Timer key already exists with different settings.")
                return {"key": key, "next_due": row["next_due"], "duplicate": True}
            db.execute("INSERT INTO timers VALUES(?,?,?,?,?)", (key, due, due, every_seconds, task))
            return {"key": key, "next_due": due, "duplicate": False}

    def cancel(self, key: str) -> dict:
        with self._transaction() as db:
            result = db.execute(
                "UPDATE timers SET next_due=NULL WHERE key=? AND next_due IS NOT NULL", (_key(key),)
            )
            return {"key": key, "cancelled": bool(result.rowcount)}

    @staticmethod
    def _publish(db, run_id: str, state: str) -> dict:
        db.execute("UPDATE events SET state=? WHERE run_id=?", (state, run_id))
        db.execute(
            "INSERT INTO outbox(run_id,state) VALUES(?,?) "
            "ON CONFLICT(run_id) DO UPDATE SET state=excluded.state", (run_id, state)
        )
        return {"run_id": run_id, "state": state}

    def _checkpoint_state(self, run_id: str) -> str:
        # Only read the recorded result; never resume/proceed based on a crash.
        try:
            path = self.pack / ".runs" / run_id / "state.json"
            if path.resolve() != path:
                return "needs_attention"
            state = json.loads(path.read_text(encoding="utf-8"))
            status = state.get("status")
            if status in _OUTCOMES and not state.get("in_flight"):
                return status
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        return "needs_attention"

    def tick(self, dispatch: Callable[[str, str], str], *, now: int | None = None) -> dict:
        """Run at most one event. An interrupted or uncertain action is never replayed."""
        now = int(time.time()) if now is None else now
        with lock(self._local("worker.lock")):
            with self._transaction() as db:
                interrupted = db.execute("SELECT run_id FROM events WHERE state='claimed'").fetchall()
                recovery = {"recovered": len(interrupted)}
                for row in interrupted:
                    run_id = row["run_id"]
                    state = self._checkpoint_state(run_id)
                    self._publish(db, run_id, state)
                    if state != "completed":
                        recovery["attention"] = recovery.get("attention", 0) + 1
                due = db.execute(
                    "SELECT * FROM timers WHERE next_due<=? ORDER BY next_due,key LIMIT 32", (now,)
                ).fetchall()
                for timer in due:
                    fired, every = timer["next_due"], timer["every_seconds"]
                    if every:
                        # Coalesce missed wakeups rather than pay for a catch-up storm.
                        fired += ((now - fired) // every) * every
                    source = f"timer:{timer['key']}"
                    occupied = db.execute(
                        "SELECT 1 FROM events WHERE source=? AND state IN ('pending','claimed') LIMIT 1",
                        (source,),
                    ).fetchone()
                    if not occupied:
                        self._insert(db, source, str(fired), timer["task"])
                    db.execute("UPDATE timers SET next_due=? WHERE key=?",
                               (fired + every if every else None, timer["key"]))
                event = db.execute(
                    "SELECT task, run_id FROM events WHERE state='pending' ORDER BY seq LIMIT 1"
                ).fetchone()
                if not event:
                    return {"state": "idle", **recovery}
                run_id = event["run_id"]
                db.execute("UPDATE events SET state='claimed' WHERE run_id=?", (run_id,))
            try:
                status = dispatch(event["task"], run_id)
                state = status if status in _OUTCOMES else "needs_attention"
            except Exception:
                # Tool/provider exceptions can contain data; the engine's local checkpoint is
                # the source of truth. No attempt to repeat unknown actions.
                state = self._checkpoint_state(run_id)
            with self._transaction() as db:
                return {**self._publish(db, run_id, state), **recovery}

    def status(self) -> dict:
        with self._transaction() as db:
            return {
                "counts": {row["state"]: row["n"] for row in db.execute(
                    "SELECT state, COUNT(*) AS n FROM events GROUP BY state"
                )},
                "timers": [dict(row) for row in db.execute(
                    "SELECT key,next_due,every_seconds FROM timers ORDER BY key LIMIT 100"
                )],
                "outbox": [dict(row) for row in db.execute(
                    "SELECT run_id,state FROM outbox ORDER BY seq DESC LIMIT 100"
                )],
            }

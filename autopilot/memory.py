"""Durable SQLite memory and tamper-evident audit records."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Memory:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._initialize()

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=10000")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _initialize(self) -> None:
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS facts (
                  key TEXT PRIMARY KEY, value TEXT NOT NULL, locked INTEGER NOT NULL DEFAULT 0,
                  source TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                  id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
                  finished_at TEXT, status TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS agent_results (
                  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL,
                  agent TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL,
                  created_at TEXT NOT NULL, FOREIGN KEY(run_id) REFERENCES runs(id)
                );
                CREATE TABLE IF NOT EXISTS audit (
                  seq INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                  event TEXT NOT NULL, payload TEXT NOT NULL, previous_hash TEXT NOT NULL,
                  hash TEXT NOT NULL UNIQUE
                );
            """)

    def remember(self, key: str, value: Any, *, source: str = "system", lock: bool = False,
                 owner_override: bool = False) -> bool:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True)
        now = utcnow()
        with self.db() as db:
            old = db.execute("SELECT locked FROM facts WHERE key=?", (key,)).fetchone()
            if old and old["locked"] and not owner_override:
                return False
            db.execute("""INSERT INTO facts(key,value,locked,source,updated_at) VALUES(?,?,?,?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, locked=excluded.locked,
                source=excluded.source, updated_at=excluded.updated_at""",
                (key, encoded, int(lock or bool(old and old["locked"])), source, now))
        self.audit("memory.updated", {"key": key, "source": source, "locked": lock})
        return True

    def recall(self, key: str, default: Any = None) -> Any:
        with self.db() as db:
            row = db.execute("SELECT value FROM facts WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def facts(self) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute("SELECT key,value,locked,source,updated_at FROM facts ORDER BY key").fetchall()
        return [{**dict(r), "value": json.loads(r["value"]), "locked": bool(r["locked"])} for r in rows]

    def audit(self, event: str, payload: dict[str, Any]) -> str:
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        now = utcnow()
        with self.db() as db:
            row = db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            previous = row["hash"] if row else "0" * 64
            digest = hashlib.sha256(f"{previous}\n{now}\n{event}\n{body}".encode()).hexdigest()
            db.execute("INSERT INTO audit(created_at,event,payload,previous_hash,hash) VALUES(?,?,?,?,?)",
                       (now, event, body, previous, digest))
        return digest

    def verify_audit(self) -> bool:
        previous = "0" * 64
        with self.db() as db:
            rows = db.execute("SELECT * FROM audit ORDER BY seq").fetchall()
        for row in rows:
            expected = hashlib.sha256(
                f"{previous}\n{row['created_at']}\n{row['event']}\n{row['payload']}".encode()
            ).hexdigest()
            if row["previous_hash"] != previous or row["hash"] != expected:
                return False
            previous = row["hash"]
        return True

    def start_run(self) -> int:
        with self.db() as db:
            cur = db.execute("INSERT INTO runs(started_at,status) VALUES(?,?)", (utcnow(), "running"))
            run_id = int(cur.lastrowid)
        self.audit("run.started", {"run_id": run_id})
        return run_id

    def add_result(self, run_id: int, agent: str, status: str, detail: dict[str, Any]) -> None:
        with self.db() as db:
            db.execute("INSERT INTO agent_results(run_id,agent,status,detail,created_at) VALUES(?,?,?,?,?)",
                       (run_id, agent, status, json.dumps(detail, sort_keys=True), utcnow()))

    def finish_run(self, run_id: int, status: str, summary: dict[str, Any]) -> None:
        with self.db() as db:
            db.execute("UPDATE runs SET finished_at=?,status=?,summary=? WHERE id=?",
                       (utcnow(), status, json.dumps(summary, sort_keys=True), run_id))
        self.audit("run.finished", {"run_id": run_id, "status": status})

    def snapshot(self) -> dict[str, Any]:
        with self.db() as db:
            run = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            results = db.execute("SELECT agent,status,detail,created_at FROM agent_results WHERE run_id=? ORDER BY id",
                                 (run["id"],)).fetchall() if run else []
            audit_count = db.execute("SELECT COUNT(*) AS n FROM audit").fetchone()["n"]
        run_data = dict(run) if run else None
        if run_data:
            run_data["summary"] = json.loads(run_data.get("summary") or "{}")
        return {
            "run": run_data,
            "agents": [{**dict(r), "detail": json.loads(r["detail"])} for r in results],
            "memory_count": len(self.facts()), "audit_count": audit_count,
            "audit_valid": self.verify_audit(), "now": utcnow(),
        }

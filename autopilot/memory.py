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


def _validate_run_id(run_id: Any) -> None:
    """Require a positive SQLite row ID, never its coercible lookalikes."""
    if type(run_id) is not int or not 1 <= run_id <= 2**63 - 1:
        raise ValueError('run_id must be a positive SQLite integer')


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
                  hash TEXT NOT NULL UNIQUE, writer_id TEXT NOT NULL DEFAULT 'legacy',
                  writer_seq INTEGER NOT NULL DEFAULT 0, chain_version INTEGER NOT NULL DEFAULT 2
                );
            """)
            columns={row["name"] for row in db.execute("PRAGMA table_info(audit)").fetchall()}
            if "writer_id" not in columns:
                db.execute("ALTER TABLE audit ADD COLUMN writer_id TEXT NOT NULL DEFAULT 'legacy'")
            if "writer_seq" not in columns:
                db.execute("ALTER TABLE audit ADD COLUMN writer_seq INTEGER NOT NULL DEFAULT 0")
            if "chain_version" not in columns:
                db.execute("ALTER TABLE audit ADD COLUMN chain_version INTEGER NOT NULL DEFAULT 1")
            db.execute("UPDATE audit SET writer_seq=seq WHERE chain_version=1 AND writer_seq=0")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS audit_writer_chain ON audit(chain_version,writer_id,writer_seq)")

    def remember(self, key: str, value: Any, *, source: str = "system", lock: bool = False,
                 owner_override: bool = False) -> bool:
        # Truthy strings or integers must not unlock a protected rule. This
        # validates flags only; caller authentication remains a separate gate.
        if type(lock) is not bool or type(owner_override) is not bool:
            raise ValueError("memory lock flags must be booleans")
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
        now = utcnow()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT locked FROM facts WHERE key=?", (key,)).fetchone()
            if old and old["locked"] and not owner_override:
                return False
            effective_lock = lock or bool(old and old['locked'])
            db.execute("""INSERT INTO facts(key,value,locked,source,updated_at) VALUES(?,?,?,?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, locked=excluded.locked,
                source=excluded.source, updated_at=excluded.updated_at""",
                (key, encoded, int(effective_lock), source, now))
            self._append_audit(db, "memory.updated", {"key": key, "source": source, "locked": effective_lock})
        return True

    def recall(self, key: str, default: Any = None) -> Any:
        with self.db() as db:
            row = db.execute("SELECT value FROM facts WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def facts(self) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute("SELECT key,value,locked,source,updated_at FROM facts ORDER BY key").fetchall()
        return [{**dict(r), "value": json.loads(r["value"]), "locked": bool(r["locked"])} for r in rows]

    def audit(self, event: str, payload: dict[str, Any], *, writer_id: str = "system") -> str:
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._append_audit(db, event, payload, writer_id=writer_id)

    def _append_audit(self, db: sqlite3.Connection, event: str, payload: dict[str, Any],
                      *, writer_id: str = "system") -> str:
        """Append within the caller's write transaction; never commit separately.

        BEGIN IMMEDIATE serializes head selection with state changes. Hash
        encoding and independent per-writer chains remain unchanged.
        """
        if not isinstance(writer_id, str) or not writer_id or len(writer_id) > 80 or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for ch in writer_id):
            raise ValueError("writer_id must be 1-80 safe identifier characters")
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        now = utcnow()
        row = db.execute(
            "SELECT writer_seq,hash FROM audit WHERE chain_version=2 AND writer_id=? ORDER BY writer_seq DESC LIMIT 1",
            (writer_id,),
        ).fetchone()
        writer_seq = int(row["writer_seq"])+1 if row else 1
        previous = row["hash"] if row else "0" * 64
        digest = hashlib.sha256(
            f"v2\n{writer_id}\n{writer_seq}\n{previous}\n{now}\n{event}\n{body}".encode()
        ).hexdigest()
        db.execute(
            "INSERT INTO audit(created_at,event,payload,previous_hash,hash,writer_id,writer_seq,chain_version) VALUES(?,?,?,?,?,?,?,2)",
            (now,event,body,previous,digest,writer_id,writer_seq),
        )
        return digest

    def verify_audit(self) -> bool:
        legacy_previous = "0" * 64
        writer_heads: dict[str,tuple[int,str]] = {}
        with self.db() as db:
            rows = db.execute("SELECT * FROM audit ORDER BY seq").fetchall()
        for row in rows:
            if row["chain_version"] == 1:
                expected = hashlib.sha256(
                    f"{legacy_previous}\n{row['created_at']}\n{row['event']}\n{row['payload']}".encode()
                ).hexdigest()
                if row["previous_hash"] != legacy_previous or row["hash"] != expected:
                    return False
                legacy_previous = row["hash"]
                continue
            if row["chain_version"] != 2:
                return False
            writer=row["writer_id"]
            prior_seq,previous=writer_heads.get(writer,(0,"0"*64))
            if row["writer_seq"] != prior_seq+1:
                return False
            expected=hashlib.sha256(
                f"v2\n{writer}\n{row['writer_seq']}\n{previous}\n{row['created_at']}\n{row['event']}\n{row['payload']}".encode()
            ).hexdigest()
            if row["previous_hash"] != previous or row["hash"] != expected:
                return False
            writer_heads[writer]=(row["writer_seq"],row["hash"])
        return True

    def start_run(self) -> int:
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("INSERT INTO runs(started_at,status) VALUES(?,?)", (utcnow(), "running"))
            run_id = int(cur.lastrowid)
            self._append_audit(db, "run.started", {"run_id": run_id})
        return run_id

    def add_result(self, run_id: int, agent: str, status: str, detail: dict[str, Any]) -> None:
        _validate_run_id(run_id)
        if not isinstance(detail, dict):
            raise ValueError('agent result detail must be an object')
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            run = db.execute('SELECT status,finished_at FROM runs WHERE id=?', (run_id,)).fetchone()
            if run is None or run['status'] != 'running' or run['finished_at'] is not None:
                raise ValueError('results require an active run')
            db.execute("INSERT INTO agent_results(run_id,agent,status,detail,created_at) VALUES(?,?,?,?,?)",
                       (run_id, agent, status, json.dumps(detail, sort_keys=True, allow_nan=False), utcnow()))

    def finish_run(self, run_id: int, status: str, summary: dict[str, Any]) -> None:
        _validate_run_id(run_id)
        if not isinstance(summary, dict):
            raise ValueError('run summary must be an object')
        encoded = json.dumps(summary, sort_keys=True, allow_nan=False)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            run = db.execute('SELECT status,summary,finished_at FROM runs WHERE id=?', (run_id,)).fetchone()
            if run is None:
                raise ValueError('cannot finish a missing run')
            if run['finished_at'] is not None:
                if run['status'] == status and run['summary'] == encoded:
                    return  # Exact replay preserves timestamps, results and audit.
                raise ValueError('completed run conflicts with requested completion')
            if run['status'] != 'running':
                raise ValueError('completion requires an active run')
            db.execute("UPDATE runs SET finished_at=?,status=?,summary=? WHERE id=?",
                       (utcnow(), status, encoded, run_id))
            self._append_audit(db, "run.finished", {"run_id": run_id, "status": status})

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

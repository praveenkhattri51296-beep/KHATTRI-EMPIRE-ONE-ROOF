"""Experimental project-name reservations for a dedicated local SQLite database.

This module records metadata only; project keys, platforms and IDs are stored
in plaintext in SQLite and must not contain secrets. It does not open a database,
create project folders, grant permissions, touch credentials, authenticate an
owner, start a worker, or integrate with the controller. Use only a caller-
supplied dedicated SQLite connection, never on cloud-sync/network filesystems.
The connection must be trusted and dedicated: attached databases and temporary
schema objects are refused, but noncooperating code can still change a shared
connection. Tests use synthetic databases. Deployment and isolation are unverified.
"""
from __future__ import annotations

import re
import sqlite3
import uuid
from dataclasses import dataclass
from enum import Enum

# A marker for this dedicated database, not a signature or an access control.
_APPLICATION_ID = 0x50524A31  # PRJ1
_SCHEMA_VERSION = 1
_CREATE_TABLE = """CREATE TABLE project_registry (
    project_id TEXT NOT NULL PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    project_key TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL
)"""
_SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?\Z", re.ASCII)
_PROJECT_ID = re.compile(r"p-[a-f0-9]{32}\Z", re.ASCII)
_ID_ATTEMPTS = 4


class RegistryError(ValueError):
    """Fixed, non-secret diagnostic: invalid input or unavailable registry."""


class Decision(str, Enum):
    RECORDED = "RECORDED"
    REPLAY = "REPLAY"
    KEY_CONFLICT = "KEY_CONFLICT"
    REQUEST_CONFLICT = "REQUEST_CONFLICT"
    ID_COLLISION = "ID_COLLISION"


@dataclass(frozen=True, slots=True)
class Reservation:
    decision: Decision
    project_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.decision) is not Decision:
            raise RegistryError("invalid reservation")
        needs_id = self.decision in (Decision.RECORDED, Decision.REPLAY)
        if (needs_id and not _valid_project_id(self.project_id)) or (not needs_id and self.project_id is not None):
            raise RegistryError("invalid reservation")

    @property
    def proposed_namespace(self) -> str | None:
        return f"projects/{self.project_id}" if self.project_id else None

    def public_summary(self) -> dict[str, object]:
        """Return fixed statuses and generated IDs without echoing input metadata."""
        return {
            "decision": self.decision.value,
            "project_id": self.project_id,
            "proposed_namespace": self.proposed_namespace,
            "project_provisioned": False,
            "access_isolation_verified": False,
            "worker_started": False,
            "financial_action_authorized": False,
        }


def _slug(value: object) -> str:
    if type(value) is not str or len(value) > 64 or not value.isascii():
        raise RegistryError("invalid project metadata")
    result = value.strip().lower()
    if not _SLUG.fullmatch(result):
        raise RegistryError("invalid project metadata")
    return result


def _request(value: object) -> str:
    if type(value) is not str or len(value) != 36:
        raise RegistryError("invalid project metadata")
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        raise RegistryError("invalid project metadata") from None
    if parsed.version != 4 or parsed.variant != uuid.RFC_4122 or str(parsed) != value.lower():
        raise RegistryError("invalid project metadata")
    return str(parsed)


def _valid_project_id(value: object) -> bool:
    if type(value) is not str or not _PROJECT_ID.fullmatch(value):
        return False
    parsed = uuid.UUID(hex=value[2:])
    return parsed.version == 4 and parsed.variant == uuid.RFC_4122


def _verify_connection_scope(connection: sqlite3.Connection) -> None:
    """Refuse attached databases or temp objects, including triggers on main.

    A TEMP trigger on main.project_registry does not appear in main's schema
    and can change main or attached data on insertion. This is a check on a
    trusted, dedicated connection, not isolation from noncooperating code.
    """
    databases = connection.execute("PRAGMA database_list").fetchall()
    names = [row[1] for row in databases]
    if names.count("main") != 1 or any(name not in ("main", "temp") for name in names):
        raise RegistryError("dedicated registry connection has extra state")
    if connection.execute("SELECT 1 FROM temp.sqlite_schema LIMIT 1").fetchone() is not None:
        raise RegistryError("dedicated registry connection has extra state")


def _begin(connection: sqlite3.Connection, *, write: bool = True) -> None:
    if not isinstance(connection, sqlite3.Connection):
        raise RegistryError("dedicated registry connection required")
    # Never commit or roll back work owned by the caller. Reject unexpected
    # connection state before BEGIN IMMEDIATE can lock attached databases.
    try:
        if connection.in_transaction:
            raise RegistryError("connection already has an active transaction")
        _verify_connection_scope(connection)
        connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    except sqlite3.Error:
        raise RegistryError("registry unavailable") from None


def _rollback(connection: sqlite3.Connection) -> None:
    try:
        connection.rollback()
    except sqlite3.Error:
        pass


def _schema_objects(connection: sqlite3.Connection) -> list[tuple[object, ...]]:
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM main.sqlite_schema "
        "WHERE substr(name, 1, 7) != 'sqlite_' ORDER BY name"
    ).fetchall()
    return [tuple(row) for row in rows]


def _verify_schema(connection: sqlite3.Connection) -> None:
    _verify_connection_scope(connection)
    app_id = connection.execute("PRAGMA main.application_id").fetchone()[0]
    version = connection.execute("PRAGMA main.user_version").fetchone()[0]
    objects = _schema_objects(connection)
    if (app_id != _APPLICATION_ID or version != _SCHEMA_VERSION
            or objects != [("table", "project_registry", "project_registry", _CREATE_TABLE)]):
        raise RegistryError("dedicated registry schema is missing or changed")


def initialize_empty(connection: sqlite3.Connection) -> None:
    """Initialize an explicitly supplied, empty dedicated database once.

    A database with existing schema objects, existing markers, or an active
    transaction is refused, as are attached databases and temporary schema
    objects. An apparently empty database may contain deleted data, so the
    caller must provide a freshly created dedicated database and a trusted,
    unshared connection. This does not validate the database path or its access
    controls.
    """
    _begin(connection)
    try:
        app_id = connection.execute("PRAGMA main.application_id").fetchone()[0]
        version = connection.execute("PRAGMA main.user_version").fetchone()[0]
        if app_id != 0 or version != 0 or _schema_objects(connection):
            raise RegistryError("registry initialization requires an empty dedicated database")
        connection.execute(_CREATE_TABLE)
        connection.execute(f"PRAGMA main.application_id = {_APPLICATION_ID}")
        connection.execute(f"PRAGMA main.user_version = {_SCHEMA_VERSION}")
        _verify_schema(connection)
        connection.commit()
    except RegistryError:
        _rollback(connection)
        raise
    except sqlite3.Error:
        _rollback(connection)
        raise RegistryError("registry unavailable") from None


def _lookup_in_transaction(connection: sqlite3.Connection, request: str,
                           key: str, platform: str) -> Reservation | None:
    existing = connection.execute(
        "SELECT project_id, project_key, platform FROM main.project_registry WHERE request_id = ?", (request,)
    ).fetchone()
    if existing is None:
        return None
    project_id, old_key, old_platform = existing
    if not _valid_project_id(project_id):
        raise RegistryError("registry record is invalid")
    if old_key == key and old_platform == platform:
        return Reservation(Decision.REPLAY, project_id)
    return Reservation(Decision.REQUEST_CONFLICT)


def lookup_request(connection: sqlite3.Connection, *, request_id: str,
                   project_key: str, platform: str) -> Reservation | None:
    """Read one request for reconciliation; return None when not recorded.

    This does not create a reservation or authorize a retry; the same trusted
    database must be consulted, and provider/host state remains separate.
    """
    request, key, platform_key = _request(request_id), _slug(project_key), _slug(platform)
    _begin(connection, write=False)
    try:
        _verify_schema(connection)
        result = _lookup_in_transaction(connection, request, key, platform_key)
        _rollback(connection)
        return result
    except RegistryError:
        _rollback(connection)
        raise
    except (sqlite3.Error, OSError):
        _rollback(connection)
        raise RegistryError("registry unavailable") from None


def reserve_project(connection: sqlite3.Connection, *, request_id: str,
                    project_key: str, platform: str) -> Reservation:
    """Reserve metadata without replacing an existing project record.

    Use the same UUIDv4 request ID and the same key/platform when retrying.
    SQLite serializes cooperating writers on the *same local database*; this
    is not a distributed lock or a guarantee against other files/databases.
    """
    request = _request(request_id)
    key = _slug(project_key)
    platform_key = _slug(platform)
    _begin(connection)
    try:
        _verify_schema(connection)
        existing = _lookup_in_transaction(connection, request, key, platform_key)
        if existing is not None:
            _rollback(connection)
            return existing

        occupied = connection.execute(
            "SELECT 1 FROM main.project_registry WHERE project_key = ?", (key,)
        ).fetchone()
        if occupied is not None:
            _rollback(connection)
            return Reservation(Decision.KEY_CONFLICT)

        for _ in range(_ID_ATTEMPTS):
            candidate = uuid.uuid4()
            if not isinstance(candidate, uuid.UUID) or candidate.version != 4 or candidate.variant != uuid.RFC_4122:
                raise RegistryError("project identifier generator unavailable")
            project_id = "p-" + candidate.hex
            if connection.execute("SELECT 1 FROM main.project_registry WHERE project_id = ?", (project_id,)).fetchone():
                continue
            connection.execute(
                "INSERT INTO main.project_registry (project_id, request_id, project_key, platform) VALUES (?, ?, ?, ?)",
                (project_id, request, key, platform_key),
            )
            connection.commit()
            return Reservation(Decision.RECORDED, project_id)
        _rollback(connection)
        return Reservation(Decision.ID_COLLISION)
    except RegistryError:
        _rollback(connection)
        raise
    except (sqlite3.Error, OSError):
        _rollback(connection)
        raise RegistryError("registry unavailable") from None

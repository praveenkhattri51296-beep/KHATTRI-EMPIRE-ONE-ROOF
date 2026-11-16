#!/usr/bin/env python3
"""Owner-only local secret-vault control. Secret values are never printed."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autopilot.secret_vault import VaultError, initialize, list_entries, locked_status, put, read_private_file

DEFAULT_VAULT = ROOT / ".secure" / "ch1-vault.json.enc"


def _path(value: str | None) -> Path:
    # Do not resolve or collapse symlinks or parent-traversal components.
    if not value:
        return DEFAULT_VAULT
    try:
        path = Path(value).expanduser()
        if ".." in path.parts:
            raise VaultError("parent traversal is not permitted")
        return path if path.is_absolute() else Path.cwd() / path
    except (OSError, RuntimeError, ValueError) as exc:
        raise VaultError("invalid vault or input path") from exc


def _passphrase_file_bytes(data: bytes) -> bytes:
    # Preserve exact secret bytes; allow only one conventional line terminator
    # for passphrase files. The vault validates the remaining bytes separately.
    if data.endswith(b"\r\n"):
        return data[:-2]
    if data.endswith(b"\n"):
        return data[:-1]
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Encrypted local owner vault")
    parser.add_argument("command", choices=("init", "status", "put"))
    parser.add_argument("--vault")
    parser.add_argument("--passphrase-file")
    parser.add_argument("--secret-file")
    parser.add_argument("--name")
    parser.add_argument("--consume-inputs", action="store_true")
    args = parser.parse_args(argv)
    if args.consume_inputs:
        # Reject before resolving, reading, creating, or modifying any path.
        print(json.dumps({"ok": False, "error": "input consumption is disabled pending vault hardening",
                          "secret_values_exposed": False}), file=sys.stderr)
        return 2
    try:
        vault = _path(args.vault)
        if args.command == "status" and not args.passphrase_file:
            exists, permissions_ok = locked_status(vault)
            print(json.dumps({"vault_present": exists, "permissions_ok": permissions_ok,
                              "entries": "locked", "secret_values_exposed": False}, indent=2))
            return 0 if exists and permissions_ok else 2
        if not args.passphrase_file:
            raise VaultError("--passphrase-file is required")
        pass_path = _path(args.passphrase_file)
        secret_path = None
        if args.command == "put":
            if not args.name or not args.secret_file:
                raise VaultError("put requires --name and --secret-file")
            secret_path = _path(args.secret_file)
        if vault == pass_path or (secret_path is not None and secret_path in (vault, pass_path)):
            raise VaultError("vault, passphrase and secret paths must be distinct")
        passphrase = _passphrase_file_bytes(read_private_file(pass_path, max_bytes=4098))
        if args.command == "init":
            initialize(vault, passphrase)
            entries: list[str] = []
        elif args.command == "status":
            entries = list_entries(vault, passphrase)
        else:
            assert secret_path is not None
            secret = read_private_file(secret_path)
            # Return the committed names under the same lock; a second read
            # could fail after a successful write and invite an unsafe retry.
            entries = put(vault, passphrase, args.name, secret)
        print(json.dumps({"ok": True, "vault_present": True, "entries": entries,
                          "entry_count": len(entries), "secret_values_exposed": False}, indent=2))
        return 0
    except VaultError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "secret_values_exposed": False}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

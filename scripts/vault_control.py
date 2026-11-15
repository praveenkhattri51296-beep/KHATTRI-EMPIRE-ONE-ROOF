#!/usr/bin/env python3
"""Owner-only local secret-vault control. Secret values are never printed."""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autopilot.secret_vault import VaultError, initialize, list_entries, put, read_private_file

DEFAULT_VAULT = ROOT / ".secure" / "ch1-vault.json.enc"


def _path(value: str | None) -> Path:
    # Keep the supplied final component visible to the vault's symlink checks.
    return Path(value).expanduser() if value else DEFAULT_VAULT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Encrypted local owner vault")
    parser.add_argument("command", choices=("init", "status", "put"))
    parser.add_argument("--vault")
    parser.add_argument("--passphrase-file")
    parser.add_argument("--secret-file")
    parser.add_argument("--name")
    parser.add_argument("--consume-inputs", action="store_true")
    args = parser.parse_args(argv)

    try:
        # Reject before reading inputs or changing the vault: a failed cleanup
        # must not leave the preceding init/put partially applied.
        if args.consume_inputs:
            raise VaultError("input consumption is disabled pending safety hardening")
        vault = _path(args.vault)
        if args.command == "status" and not args.passphrase_file:
            exists = vault.is_file() and not vault.is_symlink()
            mode = stat.S_IMODE(vault.stat().st_mode) if exists else None
            print(json.dumps({"vault_present": exists, "permissions_ok": mode == 0o600 if exists else False,
                              "entries": "locked", "secret_values_exposed": False}, indent=2))
            return 0 if exists and mode == 0o600 else 2
        if not args.passphrase_file:
            raise VaultError("--passphrase-file is required")
        pass_path = _path(args.passphrase_file)
        passphrase = read_private_file(pass_path, max_bytes=4096)
        if args.command == "init":
            initialize(vault, passphrase)
            entries: list[str] = []
        elif args.command == "status":
            entries = list_entries(vault, passphrase)
        else:
            if not args.name or not args.secret_file:
                raise VaultError("put requires --name and --secret-file")
            secret_path = _path(args.secret_file)
            secret = read_private_file(secret_path)
            put(vault, passphrase, args.name, secret)
            entries = list_entries(vault, passphrase)
        print(json.dumps({"ok": True, "vault_present": True, "entries": entries,
                          "entry_count": len(entries), "secret_values_exposed": False}, indent=2))
        return 0
    except VaultError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "secret_values_exposed": False}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""100-Layer Sovereign Treasury Vault Verifier & Hash-Chained Hisaab-Kitaab Ledger.

Verifies that all 100 defense-in-depth treasury security layers are present
and provides a deterministic, SHA-256 hash-chained double-entry accounting
ledger (`verify_ledger_chain`). Zero real bank credentials, zero auto money movement.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VAULT_SPEC_PATH = ROOT / "config" / "sovereign-treasury-100-layer-vault.json"


def _entry_hash(prev_hash: str, entry: dict[str, Any]) -> str:
    core = {
        "seq": entry["seq"],
        "timestamp_utc": entry["timestamp_utc"],
        "channel": entry["channel"],
        "category": entry["category"],
        "debit_paise": entry["debit_paise"],
        "credit_paise": entry["credit_paise"],
        "note": entry["note"],
        "prev_hash": prev_hash,
    }
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode("utf-8")).hexdigest()


def verify_ledger_chain(entries: list[dict[str, Any]]) -> dict[str, Any]:
    prev_hash = "GENESIS"
    total_credit = 0
    total_debit = 0
    for idx, row in enumerate(entries):
        if row.get("seq") != idx + 1:
            return {"ok": False, "reason": f"non_contiguous_seq_at_{idx}"}
        c = row.get("credit_paise")
        d = row.get("debit_paise")
        if not isinstance(c, int) or not isinstance(d, int) or c < 0 or d < 0:
            return {"ok": False, "reason": f"invalid_integer_amount_at_{idx}"}
        expected = _entry_hash(prev_hash, row)
        if row.get("entry_hash") != expected or row.get("prev_hash") != prev_hash:
            return {"ok": False, "reason": f"hash_chain_tamper_at_{idx}"}
        total_credit += c
        total_debit += d
        prev_hash = expected

    return {
        "ok": True,
        "entries_verified": len(entries),
        "total_credit_paise": total_credit,
        "total_debit_paise": total_debit,
        "net_balance_paise": total_credit - total_debit,
        "head_hash": prev_hash,
    }


def append_entry(
    entries: list[dict[str, Any]],
    *,
    timestamp_utc: str,
    channel: str,
    category: str,
    credit_paise: int = 0,
    debit_paise: int = 0,
    note: str = "",
) -> dict[str, Any]:
    prev_hash = entries[-1]["entry_hash"] if entries else "GENESIS"
    row: dict[str, Any] = {
        "seq": len(entries) + 1,
        "timestamp_utc": timestamp_utc,
        "channel": channel,
        "category": category,
        "credit_paise": int(credit_paise),
        "debit_paise": int(debit_paise),
        "note": note,
        "prev_hash": prev_hash,
    }
    row["entry_hash"] = _entry_hash(prev_hash, row)
    entries.append(row)
    return row


def audit_vault_layers(root: Path = ROOT) -> dict[str, Any]:
    spec_path = root / "config" / "sovereign-treasury-100-layer-vault.json"
    if not spec_path.is_file():
        return {"ok": False, "layer_count": 0, "reason": "missing_vault_spec"}
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    domains = spec.get("domains") or {}
    all_layers = [layer for group in domains.values() if isinstance(group, list) for layer in group]
    unique_layers = set(all_layers)
    boundaries = spec.get("boundaries") or {}
    safe_bounds = all(boundaries.get(k) is False for k in ("stores_bank_or_card_numbers", "auto_transfers_money", "auto_trades", "authorizes_payout"))
    ok = len(all_layers) == 100 and len(unique_layers) == 100 and safe_bounds
    return {
        "schema": "KHATTRI_SOVEREIGN_TREASURY_AUDIT_V1",
        "ok": ok,
        "domain_count": len(domains),
        "layer_count": len(all_layers),
        "unique_layer_count": len(unique_layers),
        "safe_boundaries_enforced": safe_bounds,
        "honesty_boundaries": {
            "auto_transfers_money": False,
            "stores_bank_credentials": False,
        },
    }


def main() -> int:
    report = audit_vault_layers(ROOT)
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

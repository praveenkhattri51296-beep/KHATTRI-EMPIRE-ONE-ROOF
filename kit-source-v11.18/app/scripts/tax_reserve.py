#!/usr/bin/env python3
"""Section 44ADA CA Tax-Reserve + 50/30/20 ledger — Stage 1, non-secret.

A planning ledger for an Indian professional's presumptive income. Section
44ADA deems 50% of gross receipts as profit; this module estimates the tax on
that deemed profit (new-regime slabs, simplified) and splits the post-tax
income by the 50/30/20 rule (needs / wants / savings). It is a RESERVE
planner, not tax advice and not a filing.

Non-secret by construction:

* It reads ONLY an income figure the Owner types (or a small local JSON the
  Owner writes). It never opens the trading/finance vault, never reads a
  credential, never touches a bank or broker account.
* `trading_finance_access` stays False in every output. This module cannot
  see trading data even if it wanted to — there is no code path to it.
* No network. Pure arithmetic. Writes ONE local ledger JSON.

Usage:
    python -I -B app/scripts/tax_reserve.py --gross 1200000
    python -I -B app/scripts/tax_reserve.py --income-file runtime/income.json

Exit codes: 0 ledger written, 1 refused (bad input), 2 write failure.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_TAX_RESERVE_V1"

# Section 44ADA: 50% of gross receipts is deemed profit for professionals.
DEEMED_PROFIT_RATE = 0.50

# New-regime slabs (FY 2024-25), simplified: (upper_limit, rate). No rebate,
# surcharge or marginal relief — this is a reserve estimate, not a return.
SLABS = (
    (300_000, 0.00),
    (700_000, 0.05),
    (1_000_000, 0.10),
    (1_200_000, 0.15),
    (1_500_000, 0.20),
    (float("inf"), 0.30),
)
CESS_RATE = 0.04

# 50/30/20 split of post-tax income.
NEEDS_RATE, WANTS_RATE, SAVINGS_RATE = 0.50, 0.30, 0.20

MAX_GROSS = 1_000_000_000  # sanity ceiling; larger input is refused, not clamped


def clean_path_arg(raw: object) -> str:
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def path_problem(raw: object) -> str | None:
    text = "" if raw is None else str(raw)
    for ch in text:
        if ch in ('"', "'"):
            return "embedded_quote"
        if ord(ch) < 32 or ch == "\x7f":
            return "control_character"
    return None


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except Exception:
        return '"<unprintable>"'


def estimate_tax(deemed_profit: float) -> dict:
    """Slab tax on deemed profit, plus cess. Returns a breakdown."""
    tax = 0.0
    lower = 0.0
    breakdown = []
    for upper, rate in SLABS:
        if deemed_profit <= lower:
            break
        taxable = min(deemed_profit, upper) - lower
        amount = taxable * rate
        if amount > 0:
            breakdown.append({"slab": f"{lower:,.0f}-{upper:,.0f}", "rate": rate,
                              "tax": round(amount, 2)})
        tax += amount
        lower = upper
    cess = tax * CESS_RATE
    return {
        "base_tax": round(tax, 2),
        "cess": round(cess, 2),
        "total_tax": round(tax + cess, 2),
        "slabs": breakdown,
    }


def build_ledger(gross: float) -> dict:
    deemed = gross * DEEMED_PROFIT_RATE
    tax = estimate_tax(deemed)
    post_tax = gross - tax["total_tax"]
    needs = post_tax * NEEDS_RATE
    wants = post_tax * WANTS_RATE
    savings = post_tax * SAVINGS_RATE
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "section": "44ADA",
        "gross_receipts_inr": round(gross, 2),
        "deemed_profit_rate": DEEMED_PROFIT_RATE,
        "deemed_profit_inr": round(deemed, 2),
        "estimated_tax": tax,
        "tax_reserve_inr": tax["total_tax"],
        "post_tax_income_inr": round(post_tax, 2),
        "rule_50_30_20": {
            "needs_50_inr": round(needs, 2),
            "wants_30_inr": round(wants, 2),
            "savings_20_inr": round(savings, 2),
        },
        "disclaimer": ("Reserve estimate only (44ADA deemed profit, simplified "
                       "new-regime slabs, no rebate/surcharge). Not tax advice; "
                       "confirm with a CA before filing."),
        "trading_finance_access": False,
        "secrets_read": 0,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def _read_gross(args) -> tuple[float | None, str]:
    if args.income_file:
        path = Path(clean_path_arg(args.income_file)).expanduser()
        if not path.is_file():
            return None, "income_file_missing"
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return None, f"income_file_unreadable:{type(exc).__name__}"
        value = doc.get("gross_receipts_inr") if isinstance(doc, dict) else None
    else:
        value = args.gross
    try:
        gross = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None, "gross_not_a_number"
    if gross != gross or gross < 0:  # NaN or negative
        return None, "gross_invalid"
    if gross > MAX_GROSS:
        return None, "gross_above_sanity_ceiling"
    return gross, "ok"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="44ADA tax-reserve + 50/30/20 ledger (non-secret).")
    ap.add_argument("--gross", default=None, help="Annual gross receipts in INR")
    ap.add_argument("--income-file", default=None,
                    help='Local JSON with {"gross_receipts_inr": ...}')
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None,
                    help="Output path (default <runtime>/tax-reserve-ledger.json)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    if (args.gross is None) == (args.income_file is None):
        print("TAX_RESERVE_REFUSED reason=exactly_one_of_gross_or_income_file_required", flush=True)
        return 1
    for label, raw in (("gross", args.gross), ("income-file", args.income_file),
                       ("runtime", args.runtime), ("out", args.out)):
        if raw is not None:
            problem = path_problem(clean_path_arg(raw))
            if problem is not None:
                print(f"TAX_RESERVE_REFUSED reason={problem} arg={label}", flush=True)
                return 1

    gross, reason = _read_gross(args)
    if gross is None:
        print(f"TAX_RESERVE_REFUSED reason={reason}", flush=True)
        return 1

    ledger = build_ledger(gross)
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    out = Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / "tax-reserve-ledger.json"
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"TAX_RESERVE_WRITE_FAILED err={type(exc).__name__} path={_diag_path(out)}", flush=True)
        return 2

    print(f"TAX_RESERVE_OK path={_diag_path(out)} gross={ledger['gross_receipts_inr']:,.0f} "
          f"deemed={ledger['deemed_profit_inr']:,.0f} tax_reserve={ledger['tax_reserve_inr']:,.0f} "
          f"needs={ledger['rule_50_30_20']['needs_50_inr']:,.0f} "
          f"wants={ledger['rule_50_30_20']['wants_30_inr']:,.0f} "
          f"savings={ledger['rule_50_30_20']['savings_20_inr']:,.0f} "
          f"trading_finance_access=False secrets_read=0", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

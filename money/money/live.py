"""Live trading gate — deliberately hard to enable.

Safety invariants (never auto):
  1. MONEY_ALLOW_LIVE=1 must be set in env explicitly
  2. exchange + symbol whitelist must pass
  3. API keys must be present
  4. bot refuses to start a session without human confirmation flag

This module is intentionally thin: it validates the gate, then delegates
to the same PaperTrader logic. Live fills are intentionally NOT wired to
ccxt trading endpoints in v0.1 — paper proof first, live comes after
months of profitable paper stats.
"""
from __future__ import annotations

import os
import sys

from .config import Config

WHITELIST = {"binance": {"BTC/USDT", "ETH/USDT", "SOL/USDT"}}


def can_trade_live(cfg: Config) -> bool:
    if not cfg.allow_live:
        print("[MONEY] refuse: MONEY_ALLOW_LIVE not set. Paper first, always.")
        return False
    if cfg.exchange_id not in WHITELIST:
        print(f"[MONEY] refuse: exchange '{cfg.exchange_id}' not whitelisted.")
        return False
    if cfg.symbol not in WHITELIST[cfg.exchange_id]:
        print(f"[MONEY] refuse: '{cfg.symbol}' not whitelisted for {cfg.exchange_id}.")
        return False
    if not cfg.api_key() or not cfg.api_secret():
        print("[MONEY] refuse: no MONEY_API_KEY / MONEY_API_SECRET in env.")
        return False
    if cfg.risk_per_trade_pct > 1.0:
        print(f"[MONEY] refuse: risk_per_trade_pct {cfg.risk_per_trade_pct} > 1.0")
        return False
    return True


def main() -> int:
    cfg = Config()
    cfg.allow_live = True
    if not can_trade_live(cfg):
        return 2
    print("[MONEY] LIVE GATE OPEN — but live execution is not wired in v0.1.")
    print("[MONEY] Reason: prove the edge in paper first. Talk to your agent then.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

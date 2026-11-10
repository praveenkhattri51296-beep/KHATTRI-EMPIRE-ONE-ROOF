"""Config for Money bot. CLI flags override file, env overrides both for secrets."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict


@dataclass
class Config:
    # --- market ---
    symbol: str = "BTC/USDT"
    interval: str = "1h"
    exchange_id: str = "binance"
    days_backtest: int = 365

    # --- strategy ---
    ema_fast: int = 9
    ema_slow: int = 21
    rsi_period: int = 14
    rsi_min: float = 55.0
    atr_period: int = 14
    atr_stop_mult: float = 2.5
    max_hold_hours: int = 72

    # --- risk (THE most important section) ---
    risk_per_trade_pct: float = 1.0      # 1% of equity per trade — the 1% rule
    daily_loss_limit_pct: float = 5.0    # circuit breaker: stop the bot for the day
    max_positions: int = 1

    # --- costs ---
    taker_fee_pct: float = 0.1
    slippage_pct: float = 0.05

    # --- runtime ---
    paper_equity: float = 1000.0
    poll_minutes: int = 60
    state_file: str = "money/state.json"

    # --- alerts ---
    telegram_token: str = ""
    telegram_chat_id: str = ""

    # --- live gate (must be explicitly enabled, never auto) ---
    allow_live: bool = False

    def api_key(self) -> str:
        return os.environ.get("MONEY_API_KEY", "")

    def api_secret(self) -> str:
        return os.environ.get("MONEY_API_SECRET", "")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["telegram_token"] = "***" if self.telegram_token else ""
        return d


def load_config(path: str = "money/config.json", **overrides) -> Config:
    cfg = Config()
    if os.path.exists(path):
        with open(path) as f:
            data = json.load(f)
        for k, v in data.items():
            if k in Config.__dataclass_fields__ and k != "telegram_token":
                setattr(cfg, k, v)
    # env secrets
    if os.environ.get("MONEY_TELEGRAM_TOKEN"):
        cfg.telegram_token = os.environ["MONEY_TELEGRAM_TOKEN"]
    if os.environ.get("MONEY_TELEGRAM_CHAT"):
        cfg.telegram_chat_id = os.environ["MONEY_TELEGRAM_CHAT"]
    for k, v in overrides.items():
        if v is not None and hasattr(cfg, k):
            setattr(cfg, k, v)
    return cfg

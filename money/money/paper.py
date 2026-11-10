"""Paper trading engine: live prices, virtual money, same risk rules as live."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from .config import Config
from .exchange import Exchange
from .strategy import generate_signals
from .risk import RiskManager
from .notify import Notifier


class PaperTrader:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.ex = Exchange(cfg.exchange_id)
        self.risk = RiskManager(cfg)
        self.notifier = Notifier(cfg.telegram_token, cfg.telegram_chat_id)
        self.entry_price = None
        self.qty = 0.0
        self.entry_stop = 0.0
        self.entry_ts = None
        self.signal_cursor = 0  # signals already consumed (position-aware)

    def load_state(self) -> None:
        try:
            with open(self.cfg.state_file) as f:
                st = json.load(f)
            self.risk.equity = st.get("equity", self.cfg.paper_equity)
            self.risk.daily_start = self.risk.equity
            if st.get("position"):
                self.entry_price = st["position"]["price"]
                self.qty = st["position"]["qty"]
                self.entry_stop = st["position"]["stop"]
                self.entry_ts = st["position"]["ts"]
        except FileNotFoundError:
            pass

    def save_state(self) -> None:
        st = {
            "equity": self.risk.equity,
            "updated": datetime.now(timezone.utc).isoformat(),
            "position": (None if self.entry_price is None else {
                "price": self.entry_price, "qty": self.qty,
                "stop": self.entry_stop, "ts": self.entry_ts}),
        }
        with open(self.cfg.state_file, "w") as f:
            json.dump(st, f, indent=2)

    def step(self) -> None:
        now = int(time.time())
        since = now - self.cfg.poll_minutes * 60 - 3600
        df = self.ex.ohlcv(self.cfg.symbol, self.cfg.interval, since * 1000, limit=200)
        if df.empty:
            return
        self._manage_open_position(df)
        if self.entry_price is None and self.risk.can_trade():
            sigs = generate_signals(df, self.cfg)
            for sig in sigs:
                if sig.side == "long":
                    risk_usdt = self.risk.equity * self.cfg.risk_per_trade_pct / 100
                    stop_dist = sig.price - sig.atr_stop
                    if stop_dist <= 0:
                        continue
                    qty = min(risk_usdt / stop_dist, self.risk.equity * 3.0)
                    self.entry_price, self.qty = sig.price, qty
                    self.entry_stop = sig.atr_stop
                    self.entry_ts = now
                    self.notifier.send(
                        f"🟢 LONG {self.cfg.symbol} @ {sig.price:.2f} qty={qty:.5f} "
                        f"stop={sig.atr_stop:.2f} ({sig.reason})")
                    break  # one position at a time
        self.save_state()

    def _manage_open_position(self, df) -> None:
        if self.entry_price is None:
            return
        close = df["close"].to_numpy()
        ts = df["ts"]
        last = len(close) - 1
        # stop hit on any candle in this batch
        for i in range(last + 1):
            if close[i] <= self.entry_stop:
                self._close(ts.iloc[i], self.entry_stop, "stop_hit")
                return
        # time stop: 72h max holding
        if self.entry_ts and now_age(ts.iloc[last], self.entry_ts) >= self.cfg.max_hold_hours * 3600:
            self._close(ts.iloc[last], close[last], "time_stop")

    def _close(self, ts, price, reason: str) -> None:
        fee = self.cfg.taker_fee_pct / 100
        pnl = (price * (1 - fee) - self.entry_price * (1 + fee)) * self.qty
        self.risk.on_trade_result(pnl)
        self.notifier.send(
            f"🔴 CLOSE {self.cfg.symbol} @ {price:.2f} pnl={pnl:+.2f} USDT ({reason}) "
            f"equity={self.risk.equity:.2f}")
        self.entry_price = None
        self.qty = 0.0
        self.entry_stop = 0.0
        self.entry_ts = None
        if self.risk.stop_trading_today:
            self.notifier.send("⛔ Daily loss limit hit. Bot paused for today.")

    def run_forever(self) -> None:
        self.notifier.send(f"💰 Money bot started — paper mode, {self.cfg.symbol} {self.cfg.interval}")
        while True:
            try:
                self.step()
            except Exception as e:
                print(f"[MONEY] step error: {e}")
            self.save_state()
            time.sleep(self.cfg.poll_minutes * 60)


def now_age(ts, since_ts) -> float:
    return (ts.timestamp() if hasattr(ts, "timestamp") else float(ts)) - since_ts

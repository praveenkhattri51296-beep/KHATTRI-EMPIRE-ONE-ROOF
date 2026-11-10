"""Market data access via CCXT. Public candles need no API key."""
from __future__ import annotations

import time
import pandas as pd
import ccxt


class Exchange:
    def __init__(self, exchange_id: str = "binance", api_key: str = "", api_secret: str = ""):
        self.id = exchange_id
        self.ex = ccxt.binance() if exchange_id == "binance" else getattr(ccxt, exchange_id)()
        if api_key:
            self.ex.apiKey = api_key
        if api_secret:
            self.ex.secret = api_secret
        if self.ex.rateLimit is not None and not self.ex.rateLimit:
            self.ex.rateLimit = 1200

    def ohlcv(self, symbol: str, interval: str, since_ms: int, limit: int = 1000) -> pd.DataFrame:
        """Fetch candles since since_ms, auto-paginating if needed."""
        rows: list[list] = []
        since = since_ms
        while True:
            batch = self.ex.fetch_ohlcv(symbol, interval, since=since, limit=limit)
            if not batch:
                break
            rows = batch if not rows else rows + batch
            since = batch[-1][0] + 1
            if len(batch) < limit:
                break
            time.sleep(0.15)  # rate-limit respect, free
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
        return df.drop_duplicates(subset="ts").reset_index(drop=True)

    def fetch_recent(self, symbol: str, interval: str, days: int) -> pd.DataFrame:
        since = self.ex.milliseconds() - days * 24 * 3600 * 1000
        return self.ohlcv(symbol, interval, since)

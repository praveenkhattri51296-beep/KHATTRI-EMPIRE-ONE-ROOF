"""Paper-only scanner/buzz/trading trio derived from the owner's Drive guide.

Source: Drive `Claude_AI_Trading_Team_Setup.pdf` (MSB INTEL, @msbintel) -- three
bots that work together: a scanner (free Binance public data), a buzz tracker
(free CoinGecko trending + headlines), and a paper trader with fake money.

Design split for safety and testability:
  * This module is PURE LOGIC -- data comes in, decisions come out.  It performs
    no network calls and holds no credentials; fetching lives in the caller
    (laptop monitor or a future CI job using the same public endpoints).
  * It never places orders.  `paper_decide` returns *intent* dicts for the
    existing paper book; live exchange interaction remains DISABLED by contract.
  * Every risk rule from the guide is enforced here and pinned by tests:
      - buy only when scanner flags AND buzz score >= 7
      - risk no more than 1% of balance per trade
      - stop loss and take-profit on every trade
      - realistic fee applied to every trade
      - maximum 10 trades per day
"""

from __future__ import annotations

import math
from typing import Dict, List, Sequence, Tuple

# Guide thresholds (Bracketed values in the PDF are pinned here).
SCANNER_MOVE_PCT = 3.0          # ">3% in the last hour"
SCANNER_VOLUME_MULT = 2.0       # "volume at least2x their daily average"
BUZZ_BUY_THRESHOLD = 7          # "buzz score of7 or higher"
MAX_RISK_PCT = 1.0              # "Risk no more than1% of the balance per trade"
MAX_TRADES_PER_DAY = 10         # "Maximum10 trades a day"
STOP_LOSS_PCT = 2.0             # guide requires a stop on every trade
TAKE_PROFIT_PCT = 4.0           # guide requires a take-profit on every trade
DEFAULT_FEE_BPS = 10.0          # realistic taker fee (0.10%) charged per side
FAKE_START_BALANCE = 1000.0     # "fake $1,000 balance"

_EPS = 1e-9


# ---------------------------------------------------------------------------
# Bot1 -- The Scanner (pure)
# ---------------------------------------------------------------------------

def scan_coins(snapshots: Sequence[Dict[str, object]],
               move_pct: float = SCANNER_MOVE_PCT,
               volume_mult: float = SCANNER_VOLUME_MULT) -> List[Dict[str, object]]:
    """Flag coins with |1h move| >= move_pct AND volume >= volume_mult * daily avg.

    Each snapshot: {"symbol", "move_1h_pct", "volume", "avg_volume_24h"}.
    Returns flagged coins with their move and the scan time (caller-supplied
    clock -- this function stays deterministic for tests).
    """
    if move_pct <= 0 or volume_mult <= 0:
        raise ValueError("move_pct and volume_mult must be > 0")
    flagged: List[Dict[str, object]] = []
    for snap in snapshots:
        symbol = str(snap.get("symbol", "")).strip()
        move = float(snap.get("move_1h_pct", 0.0))
        vol = float(snap.get("volume", 0.0))
        avg = float(snap.get("avg_volume_24h", 0.0))
        if not symbol:
            raise ValueError("each snapshot needs a symbol")
        if avg <= 0 or vol < 0:
            continue  # unusable row: skip, never flag on bad data
        if abs(move) >= move_pct and vol >= volume_mult * avg:
            flagged.append({
                "symbol": symbol,
                "move_1h_pct": move,
                "volume_ratio": round(vol / avg, 4),
                "scanned_at_utc": snap.get("scanned_at_utc"),
            })
    return flagged


# ---------------------------------------------------------------------------
# Bot2 -- The Buzz Tracker (pure)
# ---------------------------------------------------------------------------

def buzz_score(trending_rank: int | None, headline_hits: int,
               x_mentions: int = 0) -> Tuple[int, str]:
    """Score0-10 with a one-line reason (guide contract).

    Inputs are counts the caller gathered from free sources (CoinGecko
    trending, public headlines; X mentions only when an official API key
    exists -- never scraped).
    """
    if headline_hits < 0 or x_mentions < 0:
        raise ValueError("counts must be >=0")
    score = 0
    parts: List[str] = []
    if trending_rank is not None:
        if trending_rank < 0:
            raise ValueError("trending_rank must be >=0 or None")
        # Top-10 trending = strong signal, decaying to0 by rank50.
        trend_pts = max(0, 5 - trending_rank // 10)
        if trend_pts:
            score += trend_pts
            parts.append(f"trending#{trending_rank}(+{trend_pts})")
    headline_pts = min(4, headline_hits * 2)   #0 headlines=0,1=2,2+=4
    if headline_pts:
        score += headline_pts
        parts.append(f"headlines{headline_hits}(+{headline_pts})")
    if x_mentions:
        x_pts = min(2, x_mentions // 5)        # official-API mentions only
        if x_pts:
            score += x_pts
            parts.append(f"x_mentions{x_mentions}(+{x_pts})")
    score = max(0, min(10, score))
    reason = " | ".join(parts) if parts else "no signal"
    return score, reason


# ---------------------------------------------------------------------------
# Bot3 -- Paper trader (pure; returns intents, never orders)
# ---------------------------------------------------------------------------

def paper_decide(flags: Sequence[Dict[str, object]],
                 buzz: Dict[str, Tuple[int, str]],
                 balance: float,
                 day_trade_count: int,
                 fee_bps: float = DEFAULT_FEE_BPS,
                 stop_pct: float = STOP_LOSS_PCT,
                 take_pct: float = TAKE_PROFIT_PCT) -> Dict[str, object]:
    """Combine scanner + buzz into paper intents under every guide rule.

    Returns {"intents": [...], "skipped": [...], "daily_limit_hit": bool}.
    Each intent carries risk<=1%, stop, take-profit, fee model and size --
    but NO exchange field.  The paper book owns execution.
    """
    if balance < 0:
        raise ValueError("balance must be >=0")
    if day_trade_count < 0:
        raise ValueError("day_trade_count must be >=0")
    if not (0 < stop_pct < take_pct):
        raise ValueError("need0 < stop_pct < take_pct")

    remaining = MAX_TRADES_PER_DAY - day_trade_count
    intents: List[Dict[str, object]] = []
    skipped: List[Dict[str, object]] = []

    for flag in flags:
        symbol = str(flag.get("symbol", ""))
        score, reason = buzz.get(symbol, (0, "no buzz row"))
        if score < BUZZ_BUY_THRESHOLD:
            skipped.append({"symbol": symbol, "why": f"buzz {score} < {BUZZ_BUY_THRESHOLD}: {reason}"})
            continue
        if len(intents) >= max(0, remaining):
            skipped.append({"symbol": symbol, "why": f"daily cap {MAX_TRADES_PER_DAY} reached"})
            continue
        # Risk no more than1% of balance: stop-distance defines position notional.
        risk_amount = balance * (MAX_RISK_PCT / 100.0)
        stop_distance = stop_pct / 100.0
        notional = risk_amount / stop_distance
        notional = min(notional, balance)          # never exceed whole balance
        fee = notional * (fee_bps / 10_000.0)      # per-side realistic fee
        intents.append({
            "symbol": symbol,
            "side": "BUY",
            "notional": round(notional, 2),
            "risk_amount": round(risk_amount, 2),
            "stop_loss_pct": stop_pct,
            "take_profit_pct": take_pct,
            "fee_per_side": round(fee, 4),
            "buzz_score": score,
            "buzz_reason": reason,
            "mode": "PAPER_ONLY",
            "live_orders": 0,
        })
    return {
        "intents": intents,
        "skipped": skipped,
        "daily_limit_hit": len(intents) >= MAX_TRADES_PER_DAY or remaining <= 0,
        "paper_only": True,
        "live_orders": 0,
    }


def settle_trade(intent: Dict[str, object], entry_price: float,
                 exit_price: float) -> Dict[str, object]:
    """Settle one paper intent after fees (guide: 'profit or loss after fees')."""
    if entry_price <= 0:
        raise ValueError("entry_price must be >0")
    notional = float(intent["notional"])
    fee = float(intent["fee_per_side"])
    direction = 1 if str(intent.get("side", "BUY")).upper() == "BUY" else -1
    gross = direction * notional * ((exit_price - entry_price) / entry_price)
    net = gross - 2.0 * fee          # entry + exit fee
    return {"symbol": intent.get("symbol"), "gross": round(gross, 4),
            "fees": round(2.0 * fee, 4), "net": round(net, 4)}


# ---------------------------------------------------------------------------
# Honest grading (guide: "Don't sugarcoat it")
# ---------------------------------------------------------------------------

def honest_report(settlements: Sequence[Dict[str, object]]) -> Dict[str, object]:
    """Grade the paper run: totals, win rate, P&L after fees, biggest loss."""
    n = len(settlements)
    if n == 0:
        return {"total_trades": 0, "win_rate_pct": None, "net_pnl": 0.0,
                "biggest_loss": 0.0, "note": "no trades yet -- no sugarcoating either way"}
    nets = [float(s.get("net", 0.0)) for s in settlements]
    wins = sum(1 for x in nets if x > 0)
    total = sum(nets)
    # The guide's honesty clause: would this realistically make money after fees?
    verdict = "profits after fees (sample too small to trust)" if total > 0 and n < 30 else (
        "profits after fees" if total > 0 else "loses money after fees")
    if total <= 0:
        verdict = "loses money after fees" if n else verdict
    return {
        "total_trades": n,
        "win_rate_pct": round(100.0 * wins / n, 2),
        "net_pnl": round(total, 4),
        "biggest_loss": round(min(nets), 4),
        "honest_verdict": verdict,
        "note": "paper results; fees included; not financial advice",
    }

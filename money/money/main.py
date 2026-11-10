"""Money CLI: backtest | paper | status."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

from .config import load_config


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="money", description="Money trading bot — paper-first, risk-first")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--symbol", default=None)
        sp.add_argument("--interval", default=None)
        sp.add_argument("--config", default="money/config.json")

    sp = sub.add_parser("backtest", help="run strategy on history")
    common(sp)
    sp.add_argument("--days", type=int, default=None)
    sp.add_argument("--synthetic", action="store_true", help="offline demo on generated data")

    sp = sub.add_parser("paper", help="paper trade live prices (default mode)")
    common(sp)
    sp.add_argument("--once", action="store_true", help="single poll cycle (for cron)")

    sp = sub.add_parser("status", help="show current state")
    sp.add_argument("--config", default="money/config.json")

    args = p.parse_args(argv)
    cfg = load_config(args.config, symbol=args.symbol, interval=args.interval)

    if args.cmd == "backtest":
        from .backtest import run_backtest
        days = args.days or cfg.days_backtest
        if args.synthetic:
            from tests.test_core import synth_df
            df = synth_df(max(days * 24, 500), trend=0.3, swing=0.12)
            print("[MONEY] synthetic offline mode — real data runs on your server.")
        else:
            from .exchange import Exchange
            ex = Exchange(cfg.exchange_id)
            df = ex.fetch_recent(cfg.symbol, cfg.interval, days)
        if df.empty:
            print("No data fetched."); return 1
        res = run_backtest(df, cfg)
        ret = (res.final_equity / res.start_equity - 1) * 100
        print(f"\n=== MONEY BACKTEST — {cfg.symbol} {cfg.interval} ({days}d, {len(df)} bars) ===")
        print(f"Start equity : {res.start_equity:>12.2f} USDT")
        print(f"End equity   : {res.final_equity:>12.2f} USDT  ({ret:+.2f}%)")
        print(f"Buy & hold   : {res.buy_hold_pct:>+11.2f}%")
        print(f"Trades       : {res.trades:>12d}   win rate: {(res.wins/res.trades*100 if res.trades else 0):.1f}%")
        print(f"Profit factor: {res.profit_factor:>12.2f}")
        print(f"Max drawdown : {res.max_drawdown_pct:>11.2f}%")
        print(f"Cost model   : {cfg.taker_fee_pct}% fee both sides + {cfg.slippage_pct}% slippage")
        if res.trade_log:
            print("\nLast 5 trades:", json.dumps(res.trade_log[-5:], indent=1))
        print("\nVerdict: " + ("edge looks positive → paper trade it 📈"
                              if ret > 0 and res.trades >= 20 else
                              "no proven edge → do NOT go live ❌"))
        return 0

    if args.cmd == "paper":
        from .paper import PaperTrader
        tr = PaperTrader(cfg)
        tr.load_state()
        if args.once:
            tr.step()
        else:
            tr.run_forever()
        return 0

    if args.cmd == "status":
        cfg_state = "money/state.json"
        try:
            with open(cfg_state) as f:
                st = json.load(f)
            print(f"Updated : {st['updated']}")
            print(f"Equity  : {st['equity']:.2f} USDT")
            pos = st.get("position")
            print(f"Position: {pos if pos else 'flat'}")
        except FileNotFoundError:
            print("No state yet — bot not run yet.")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

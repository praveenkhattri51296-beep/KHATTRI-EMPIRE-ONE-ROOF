# Money 💰

Automated crypto trading bot — **pro trader 1% mindset**: risk-first, backtest before live, paper trade first, never risk more than 1% per trade.

> ⚠️  honesty first: no bot makes money while you sleep on day 1. 90%+ of retail bots bleed to death. This bot is built like the 1% do it: small risk, hard stops, daily loss circuit breaker, full backtest + paper proof before any real money.

## What it does

- **Backtest** — runs strategy on historical data with real fees + slippage, reports win rate, drawdown, profit factor.
- **Paper trade (default)** — trades real live prices 24/7 with virtual money. Prove the edge before risking real capital.
- **Live trade** — requires explicit `MONEY_ALLOW_LIVE=1` + your exchange keys + confirmed config. Whitelists exchange + symbol.
- **Telegram alerts** — every signal, fill, and daily summary to your phone.
- **Remote daemon** — `scripts/run_paper.sh` runs it under nohup 24/7 on any server.

## Strategy (default: trend + momentum + ATR stop)

- Entry: fast EMA(9) crosses above slow EMA(21) AND RSI(14) > 55 (trend filter)
- Long only (spot). Optional short in futures.
- Exit: EMA cross back OR ATR(14) trailing stop (2.5×ATR) OR max holding 72h
- Fees: 0.1% taker both sides (Binance spot)
- Risk: 1% of equity per trade, daily loss limit 5% → bot stops for the day

## Quick start

```bash
cd money
pip install -r requirements.txt

# 1) prove the strategy works on history first
python -m money.main backtest --symbol BTC/USDT --days 365

# 2) paper trade live prices 24/7 (no keys needed)
python -m money.main paper --symbol BTC/USDT --interval 1h

# 3) only when paper is profitable for weeks: real money
#    check the gate: MONEY_ALLOW_LIVE=1 python -m money.live
#    live execution is deliberately NOT wired in v0.1 — prove the edge first.
```

## Remote 24/7 (the "sleep and earn" part — but legit)

```bash
nohup ./scripts/run_paper.sh > money.log 2>&1 &
```

Log file, state file, daily summary. Check `python -m money.main status`.

## Config

Copy `config.example.json` → `config.json`. All fields optional; CLI flags override.

## Tests

```bash
python -m pytest tests/ -q   # offline, no network needed
```

## GitHub

Main repo: `praveenkhattri51296-beep/youtube-uploader` → folder `money/`

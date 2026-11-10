#!/usr/bin/env bash
# Run Money paper bot 24/7 under nohup. Safe default: paper mode, no API keys.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p money
nohup python3 -m money.main paper > money/money.log 2>&1 &
echo "Money paper bot started (pid $!). Log: money/money.log"
echo "Check status: python3 -m money.main status"

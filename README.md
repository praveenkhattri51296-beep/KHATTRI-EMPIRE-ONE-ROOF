# YouTube Uploader — Creator Control Plane

A secure, local-first automation layer around the existing content bank and publish queue.

## What is ready

- parallel health agents for integrity, content stock, queue, credentials and policy
- SQLite WAL memory with locked owner facts
- tamper-evident hash-chained audit log
- live read-only dashboard
- bounded autonomous cycles for safe/reversible work
- fail-closed external publishing and destructive actions
- GitHub Actions heartbeat with persisted status artifact
- no third-party Python dependency for the control plane

Start with [`START-HERE.md`](START-HERE.md), then run `python main.py run`.

## Security model

Credentials are checked by presence only and never returned in reports. The dashboard binds to `127.0.0.1` unless explicitly changed. Its local safe-cycle endpoint requires both an ephemeral process token and a fresh, one-time, fail-closed command envelope defined in `config/operator-command-contract.json`. It is not a Drive mailbox or laptop bridge and cannot publish externally. Official OAuth/API credentials remain mandatory for any separately authorized YouTube, Instagram/Meta, Dropbox or other account action.

## Tests

```bash
python -m unittest discover -s tests -v
python -m compileall -q autopilot main.py
```

## Full one-command cycle

```bash
python main.py autopilot
```

This runs tests first, repairs stale local scheduling, replenishes original concept drafts, rebuilds rights/QC/analytics/backup manifests, runs all agents, verifies memory audit integrity and writes `reports/OWNER-REPORT.md`. Public release remains protected by `scripts/release_gate.py` and two independent production locks.

## Production unlock sequence

A release occurs only when all are true: media exists, QC passes, rights evidence is approved, `external_publish` is enabled, GitHub variable `ENABLE_PRODUCTION_PUBLISH` exactly matches the documented lock, official OAuth secrets exist, and authenticated channel identity matches `EXPECTED_CHANNEL_ID`. Uncertain uploads are not blindly retried.

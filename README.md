# YouTube Uploader — Creator Control Plane

A secure, local-first automation layer around the existing content bank and publish queue.

## What is ready

- parallel health agents for integrity, content stock, queue, credentials and policy
- SQLite WAL memory with locked owner facts
- tamper-evident hash-chained audit log
- live read-only dashboard
- bounded autonomous cycles for safe/reversible work
- fail-closed external publishing and destructive actions
- scheduled GitHub Actions audit (the current workflow does not upload a status artifact)
- no third-party Python dependency for the control plane

Start with [`START-HERE.md`](START-HERE.md), then run `python main.py run`.

## Security model

Credentials are checked by presence only and never returned in reports. The dashboard binds to `127.0.0.1` unless explicitly changed; keep it local. Its status and memory APIs and local safe-cycle endpoint require the ephemeral process token shown in the server terminal. Enter it in the page's inline form; it is held in tab-scoped session storage, not a URL. Owner detail pages use a separate HttpOnly, SameSite=Strict process-session cookie, while the landing page, lock-screen shell and package downloads remain unauthenticated. Clearing a session removes this browser's cookie; it does not revoke copies of the cookie. Restarting the server rotates both process tokens. Plain HTTP is not encrypted, so do not expose the dashboard to an untrusted network; the cookie is marked Secure when the terminating proxy indicates HTTPS.

The safe-cycle endpoint additionally requires a fresh one-time envelope defined in `config/operator-command-contract.json`. The controller checks STOP and explicitly disabled publish/destructive settings at cycle entry and serializes cycles within one controller. STOP does not interrupt an already-running cycle; checks and replay claims are process-local, not a cross-process transaction. A backwards wall-clock jump is rejected until the clock catches up; the process-local guard does not prove the clock is accurate. It is not a Drive mailbox or laptop bridge and cannot publish externally. Official OAuth/API credentials remain mandatory for any separately authorized YouTube, Instagram/Meta, Dropbox or other account action.

## Tests

```bash
python -m unittest discover -s tests -v
python -m compileall -q autopilot main.py
```

## Full one-command cycle

```bash
python main.py autopilot
```

This runs tests first, repairs stale local scheduling, mirrors existing long-form proposals, refreshes rights/QC/analytics reports and a reviewed-source digest manifest, runs agents, verifies memory audit integrity and writes `reports/OWNER-REPORT.md`. The digest manifest is not a backup or restore proof. Full tests can rebuild tracked packages, so run them in a disposable same-branch checkout rather than a working checkout containing changes you need to preserve.

## Release boundary

The CLI and YouTube workflow are dry-run only and do not upload. The legacy `scripts/release_gate.py` deliberately remains blocked even when its configuration and environment switches are enabled: it cannot independently verify exact final-media decode, QC, rights and owner approval. Generic file presence, flags or a saved report are not that evidence. A future release path needs a separately reviewed exact-candidate evidence verifier, lawful rights and consent, owner authorization, official platform controls and authenticated channel identity; do not infer that such a path exists or is currently ready.

# YouTube Uploader — Creator Control Plane

A secure, local-first automation layer around the existing content bank and publish queue.

## What is ready

- parallel health agents for integrity, content stock, queue, credentials and policy
- SQLite WAL memory with locked owner facts
- tamper-evident hash-chained audit log
- live read-only dashboard
- bounded autonomous cycles for safe/reversible work
- fail-closed external publishing and destructive actions
- a configured six-hour GitHub Actions trigger and a proposed main current-tree regression audit; the historical full audit remains restricted to PR #64, and no status artifact is uploaded
- no third-party Python dependency for the control plane

Start with [`START-HERE.md`](START-HERE.md), then run `python main.py run`.

## Health Doctor scope

`python scripts/owner_doctor.py --scoped-preflight` reads only the fixed local workflow file and reports static wiring. It exits nonzero because static text does not prove a running audit. It does not read state, contact providers, or change files. The doctor's bounded in-memory SHA-256 comparison can check caller-supplied bytes against separate pins; it neither authenticates provider origin nor proves pin authority, freshness, automation, backups, or repair. Drive/Dropbox/GitHub unattended SHA-256 auditing and cloud self-healing are not verified or deployed by this change.

The proposed `main-scoped-audit` replaces the main event's intentionally failing **full**-audit attempt with a different, narrower check: current-tree GitHub metadata and nine named non-protected source files, plus bounded synthetic doctor, ultimate-status and verifier tests. The job downloads only those exact blob IDs after checking known protected aliases, does not fetch history or upload logs/artifacts, strips the test environment and rechecks the ref on a separate runner. It is not OS/network isolation, full-suite coverage, a protected-data audit, live provider monitoring or repair. The old full audit remains restricted to its PR #64 delegation. Until this change is merged and a main run succeeds, the new main audit is not deployed. An owner-dispatched Arena-branch run is only a candidate preview and cannot replace the trusted-base PR guard.

Legacy doctor mode and `ultimate_status.py` invoke other checks that can read protected material and require separately authorized full-audit scope; neither is a safe scoped preflight. The ultimate report uses bounded, fresh child stdout for its generated gate reports and blocks on failed or invalid children rather than trusting old report files. It validates all seven production receipt rows and their counts together; even a complete local receipt claim is not independent final-media release proof. An ultimate-status exit code of zero means report generation succeeded, **not** that an `ATTENTION` report or its non-child blockers are ready. This does not authenticate those children, their static inputs or their side effects. Unknown archive-test, privacy and child-mutation outcomes are represented as `null`, not proof of safety or failure. A structurally valid local restore receipt is still self-asserted and remains unverified; arbitrary child diagnostics and malformed receipt values are not echoed by the doctor.

Both derived report pairs are staged and read back before atomic **per-file** replacement; each pair is not a transaction and concurrent races are not eliminated. Safe scoped reads, receipt reads and report regeneration fail closed where required directory-file-descriptor and no-follow operations are unavailable; native Windows has not been verified. Ultimate mission-score schema version 3 replaces the misleading `six_production_receipts` milestone with `production_receipts`: it summarizes the seven exact local-gate rows within their fixed point budget, not independent evidence or production readiness.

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

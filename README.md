# YouTube Uploader — Creator Control Plane

A secure, local-first automation layer around the existing content bank and publish queue.

## Selected source capabilities — not deployment proof

- health-agent source for integrity, content stock, queue, credentials and policy
- SQLite WAL memory with locked owner facts
- tamper-evident hash-chained audit log
- dashboard source protected by a process-local token, not verified device identity
- bounded cycle source, currently held before write-capable actions
- fail-closed external publishing and destructive actions
- a configured six-hour GitHub Actions trigger; the full main audit is intentionally paused before checkout until a separate main-scope guard is implemented, and no status artifact is uploaded
- no third-party Python dependency for the control plane

## Safety holds

- **Windows Guardian and Control Center:** the updated source entrypoints are
  disabled and automatic cleanup has been removed/disabled locally. Historical
  Guardian V4 and Control Center V1.9 packages and installed copies are
  unchanged and may still have unsafe cleanup. Do not install, run or remove
  those copies using their scripts. Source review and Windows tests are still
  required; this working-tree mitigation is not a deployment.
- **Local secret vault:** do not use its CLI or Python API with real credentials.
  Local synthetic-only mitigations include refusing `--consume-inputs`, linked
  inputs and duplicate entries, plus cooperative locking and bounded reads.
  Races, noncooperating writers, filesystem trust and recovery remain unresolved;
  older copies are unchanged. See [`docs/SECRET-VAULT.md`](docs/SECRET-VAULT.md).
- **Personal Vault V2:** the custom `.pvault` format is experimental and must
  not be used with real data. The Windows setup/GUI/automation/removal source is
  held; historical ZIPs and installed copies are unchanged. A narrow Linux
  restore-race mitigation is synthetic-tested only. See
  [`personal-vault/README.md`](personal-vault/README.md).
- **Protected packages:** legacy package and Owner Safe Archive verification
  entrypoints now block before reading historical artifacts in the source
  checkout. The tests use fabricated fixtures only. This is not a universal I/O
  sandbox: legacy hygiene/status tools, broad test discovery and scanners still
  require separate scope review and must not be run against protected content.

The write-capable local controller cycle is currently held; `python main.py run`
is not a 24/7 deployment and does not release the hold.

## Simple owner vault and future projects

[`docs/OWNER-VAULT-AND-PROJECTS.md`](docs/OWNER-VAULT-AND-PROJECTS.md) gives an
owner-operated Drive vault plan. The owner prefers laptop-only setup; the
iPhone app and Face ID are not required. The owner reports laptop drives C, D,
E, F and G. They are candidates, not verified device observations; the updated
laptop guidance requires no particular vault mount letter. A previously reported
virtual mount was unavailable, and actual vault access, cloud sync and recovery remain
unverified. No laptop connection or 24/7 host is set up here. The
[laptop credential-discovery draft](docs/LAPTOP-CREDENTIAL-DISCOVERY.md) is on
safety hold: its CLI cannot scan real devices, and no credentials were moved.
`autopilot/project_registry.py` is a separate, unintegrated SQLite metadata
prototype; it cannot create projects or prove security isolation.

## CH1 continuity prototype

[`docs/CH1-CONTINUITY.md`](docs/CH1-CONTINUITY.md) describes a separate local-only
checker for the six selected CH1 preview/voice files and declared English-only,
no-dubbing metadata, plus an offline comparator for manually supplied provider
metadata. A session-only same-host observer can supervise one local watcher,
check its output and emit fixed-code exceptions, but it sends no notifications
and does not restart itself. The prototype is not integrated into the existing
controller, deployed on a durable host, connected to cloud storage, or a
content-generation or publishing system. The supplied snapshot and heartbeat
are unauthenticated; results do not prove cloud health, media language, rights,
approval, YouTube access, an independent alert or continuous uptime. Release
remains on hold.

## Railway/VPS shadow draft

[`deployment/README.md`](deployment/README.md) describes local-only Railway/VPS
**hosting-smoke** templates and a separate draft that packages the existing CH1
local observer; neither is an ecosystem deployment. The expanded disposable
Guardian selection passed 448 tests twice, including synthetic CH1/CH2 planning,
vault, archive-guard, staging, shadow and dashboard checks. The archive tests use
fabricated fixtures, never protected historical archives. Existing services,
secrets and data were not deployed or changed. The updated dashboard source holds
both historical package-download
routes before a file read, and the page marks them held; old/deployed copies are
unchanged. Do not expose the dashboard publicly. Hosted CI, a real host, isolated
workers, alerting and recovery remain unverified.

## Health Doctor scope

`python scripts/owner_doctor.py --scoped-preflight` reads only the fixed local workflow file and reports static wiring. It exits nonzero because static text does not prove a running audit. It does not read state, contact providers, or change files. The legacy doctor's `*_legacy_step_present` checks mean command text is present in the audit job; they do not claim those steps ran on schedule. The doctor's bounded in-memory SHA-256 comparison can check caller-supplied bytes against separate pins; it neither authenticates provider origin nor proves pin authority, freshness, automation, backups, or repair. Drive/Dropbox/GitHub unattended SHA-256 auditing and cloud self-healing are not verified or deployed by this change.

Legacy doctor mode and `ultimate_status.py` invoke other checks that can read protected material and require separately authorized full-audit scope; neither is a safe scoped preflight. The ultimate report now uses bounded, fresh child stdout for its generated gate reports and blocks on failed or invalid children rather than trusting old report files. This does not authenticate those children, their static inputs or their side effects. Unknown archive-test, privacy and child-mutation outcomes are represented as `null`, not proof of safety or failure. Restore-receipt timestamps must include an explicit time zone; timezone-free dates are rejected instead of being silently treated as UTC. A structurally valid local restore receipt is still self-asserted and remains unverified, and timestamp validation cannot authenticate the machine clock or provider; arbitrary child diagnostics and malformed receipt values are not echoed by the doctor.

Both derived report pairs are staged and read back before atomic **per-file** replacement; each pair is not a transaction and concurrent races are not eliminated. Safe scoped reads, receipt reads and report regeneration fail closed where required directory-file-descriptor and no-follow operations are unavailable; native Windows has not been verified. Ultimate mission-score schema version 3 replaces the misleading `six_production_receipts` milestone with `production_receipts`: it summarizes the seven exact local-gate rows within their fixed point budget, not independent evidence or production readiness.

## Quality report boundary

The local quality report rejects malformed or duplicate-key configuration, bank, rights and queue JSON, duplicate episode or queue slugs, and linked or oversized fixed input files before replacing its derived report. Missing optional rights or queue data is treated as unapproved, not as proof. On an input error callers must treat the exception as blocked; a previously saved report remains on disk and may be stale. These checks are not a transaction across inputs or a final-media, rights, human-QC or release verifier; the legacy release gate remains blocked.

## Security model

Credentials are checked by presence only and never returned in reports. The dashboard binds to `127.0.0.1` unless explicitly changed; keep it local. Its status and memory APIs and local safe-cycle endpoint require the ephemeral process token shown in the server terminal. Enter it in the page's inline form; it is held in tab-scoped session storage, not a URL. Owner detail pages use a separate HttpOnly, SameSite=Strict process-session cookie; the landing page and lock-screen shell remain unauthenticated. The local source now holds the two historical package-download routes before reading their files, including for authenticated sessions; old/deployed copies remain unchanged. Clearing a session removes this browser's cookie; it does not revoke copies of the cookie. Restarting the server rotates both process tokens. Plain HTTP is not encrypted, so do not expose the dashboard to an untrusted network; the cookie is marked Secure when the terminating proxy indicates HTTPS.

The safe-cycle endpoint additionally requires a fresh one-time envelope defined in `config/operator-command-contract.json`. The controller checks STOP and explicitly disabled publish/destructive settings at cycle entry and serializes cycles within one controller. STOP does not interrupt an already-running cycle; checks and replay claims are process-local, not a cross-process transaction. A backwards wall-clock jump is rejected until the clock catches up; the process-local guard does not prove the clock is accurate. It is not a Drive mailbox or laptop bridge and cannot publish externally. Official OAuth/API credentials remain mandatory for any separately authorized YouTube, Instagram/Meta, Dropbox or other account action.

## Selected synthetic tests

```bash
python3 -B scripts/test_guardian_fixtures.py
python3 -B scripts/test_personal_vault_fixtures.py
```

These copy explicit source allowlists into disposable fixtures; they are not a
full suite, a hosted CI pass or a deployment test. Do not run broad discovery,
legacy package builders/verifiers, hygiene or ultimate-status commands against
this checkout while protected historical scope is held.

## Full one-command cycle

`python main.py autopilot` is currently held before full test discovery; the
write-capable controller cycle is also held. The older intended sequence of
queue repair, proposal mirroring, reports and agents is not running merely
because source files or a schedule exist. A digest manifest is not a backup or
restore proof.

## Release boundary

The CLI and YouTube workflow are dry-run only and do not upload. The legacy `scripts/release_gate.py` deliberately remains blocked even when its configuration and environment switches are enabled: it cannot independently verify exact final-media decode, QC, rights and owner approval. Generic file presence, flags or a saved report are not that evidence. A future release path needs a separately reviewed exact-candidate evidence verifier, lawful rights and consent, owner authorization, official platform controls and authenticated channel identity; do not infer that such a path exists or is currently ready.

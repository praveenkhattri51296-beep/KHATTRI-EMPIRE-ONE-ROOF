# YouTube Uploader — Creator Control Plane

A secure, local-first automation layer around the existing content bank and publish queue.

## KHATTRI SUPREME V1 — start here

[1‑Tap Start Here](kit-source-v11.23/1-TAP-START-HERE.md) is the common map for the current kit, Windows startup, proof and separate archives. The branch launcher reuses existing pending prep after a pinned native check; it does not install, start tasks or publish. Native cutover has not been verified.

The sole V1 rules reference is [FILE-04 · KHATTRI SUPREME V1 — Consolidated 24/7 Online-Offline Auto-Live & One-Tap Master (V1)](https://drive.google.com/file/d/1TX9rfq_lBSsQ8CF6-EMjAhBrVzPElUyr/view), in the [existing FILE-04 folder](https://drive.google.com/drive/folders/1F00jQpDxFatbN6v_AeOGa20UIQaSjuOy). Verify the object and content pin in `config/operator-command-contract.json` before using **S001**. S002 onward, [original FILE 04](https://drive.google.com/file/d/153apZwoAoIuR6vneJrMHz2_BAAUuNLpJ/view), its [retired folder](https://drive.google.com/drive/folders/1SCcQWx6k9uZIrPVEyidW3YrTnLbwbByi) and the [Owner Chat Log](toonbaazi/UNIFIED-CH1-CH2-MASTER/OWNER-CHAT-LOG.md) are history only; no fallback.

Agents own routine checks and unchanged HOLDs without repeat Owner prompts. The Owner's unattended publishing design GO is recorded once. Per-run prompting may be removed only inside a later reviewed, active signed scope; this pin does not turn on auto-upload, publish or One-Tap.
The [V1 project and laptop kit map](docs/OWNER-VAULT-AND-PROJECTS.md#master-ecosystem-index--canonical-vault-owner_scoped_pr_validation_v1)
is navigation. Neither code nor a linked document proves activation.

## Selected source capabilities — not deployment proof

- health-agent source for integrity, content stock, queue, credentials and policy
- SQLite WAL memory with locked owner facts
- tamper-evident hash-chained audit log
- dashboard source protected by a process-local token, not verified device identity
- bounded cycle source, currently held before write-capable actions
- fail-closed external publishing and destructive actions
- a configured six-hour GitHub Actions trigger; the full main audit is intentionally paused before checkout until a separate main-scope guard is implemented, and no status artifact is uploaded
- no third-party Python dependency for the control plane

The write-capable local controller cycle is currently held; `python main.py run` is not a 24/7 deployment and does not release the hold.

## Safety holds & experimental prototypes

- **Windows Guardian and Control Center:** the updated source entrypoints are disabled and automatic cleanup has been removed/disabled locally. Historical Guardian V4 and Control Center V1.9 packages and installed copies are unchanged and may still have unsafe cleanup; do not install, run or remove those copies using their scripts.
- **Local secret vault:** do not use its CLI or Python API with real credentials. Local synthetic-only mitigations include refusing `--consume-inputs`, linked inputs and duplicate entries, plus cooperative locking and bounded reads. Races, noncooperating writers, filesystem trust and recovery remain unresolved; older copies are unchanged. See [`docs/SECRET-VAULT.md`](docs/SECRET-VAULT.md).
- **Personal Vault V2:** the custom `.pvault` format is experimental and must not be used with real data. The Windows setup/GUI/automation/removal source is held; historical ZIPs and installed copies are unchanged. See [`personal-vault/README.md`](personal-vault/README.md).
- **Protected packages:** legacy package and Owner Safe Archive verification entrypoints now block before reading historical artifacts in the source checkout; tests use fabricated fixtures only.
- **Simple owner vault & project registry:** [`docs/OWNER-VAULT-AND-PROJECTS.md`](docs/OWNER-VAULT-AND-PROJECTS.md) documents an owner-operated Drive vault plan. `autopilot/project_registry.py` is a separate, unintegrated SQLite metadata prototype; it cannot create projects or prove security isolation.
- **Experimental guardian probe & retry policy:** [`docs/EXPERIMENTAL-GUARDIAN.md`](docs/EXPERIMENTAL-GUARDIAN.md) covers the isolated `autopilot/guardian_probe.py` and `autopilot/guardian_retry_policy.py` prototypes (synthetic fixtures only, not deployed).
- **Deployment drafts:** [`deployment/README.md`](deployment/README.md) contains isolated shadow-probe and CH1 observer staging templates (synthetic fixtures only, not deployed).

## CH1 continuity prototype

[`docs/CH1-CONTINUITY.md`](docs/CH1-CONTINUITY.md) describes a separate local-only checker for the six selected CH1 preview/voice files and declared English-only, no-dubbing metadata, plus an offline comparator for manually supplied provider metadata. A session-only same-host observer can supervise one local watcher, check its output and emit fixed-code exceptions, but it sends no notifications and does not restart itself. The prototype is not integrated into the existing controller, deployed on a durable host, connected to cloud storage, or a content-generation or publishing system. The supplied snapshot and heartbeat are unauthenticated; results do not prove cloud health, media language, rights, approval, YouTube access, an independent alert or continuous uptime. Release remains on hold.

## Health Doctor scope

`python scripts/owner_doctor.py --scoped-preflight` reads only the fixed local workflow file and reports static wiring. It exits nonzero because static text does not prove a running audit. It does not read state, contact providers, or change files. The legacy doctor's `*_legacy_step_present` checks mean command text is present in the audit job; they do not claim those steps ran on schedule. The doctor's bounded in-memory SHA-256 comparison can check caller-supplied bytes against separate pins; it neither authenticates provider origin nor proves pin authority, freshness, automation, backups, or repair. Drive/Dropbox/GitHub unattended SHA-256 auditing and cloud self-healing are not verified or deployed by this change.

Legacy doctor mode and `ultimate_status.py` invoke other checks that can read protected material and require separately authorized full-audit scope; neither is a safe scoped preflight. The ultimate report now uses bounded, fresh child stdout for its generated gate reports and blocks on failed or invalid children rather than trusting old report files. This does not authenticate those children, their static inputs or their side effects. Unknown archive-test, privacy and child-mutation outcomes are represented as `null`, not proof of safety or failure. Restore-receipt timestamps must include an explicit time zone; timezone-free dates are rejected instead of being silently treated as UTC. A structurally valid local restore receipt is still self-asserted and remains unverified, and timestamp validation cannot authenticate the machine clock or provider; arbitrary child diagnostics and malformed receipt values are not echoed by the doctor.

Both derived report pairs are staged and read back before atomic **per-file** replacement; each pair is not a transaction and concurrent races are not eliminated. Safe scoped reads, receipt reads and report regeneration fail closed where required directory-file-descriptor and no-follow operations are unavailable; native Windows has not been verified. Ultimate mission-score schema version 3 replaces the misleading `six_production_receipts` milestone with `production_receipts`: it summarizes the seven exact local-gate rows within their fixed point budget, not independent evidence or production readiness.

## Quality report boundary

The local quality report rejects malformed or duplicate-key configuration, bank, rights and queue JSON, duplicate episode or queue slugs, and linked or oversized fixed input files before replacing its derived report. Missing optional rights or queue data is treated as unapproved, not as proof. On an input error callers must treat the exception as blocked; a previously saved report remains on disk and may be stale. These checks are not a transaction across inputs or a final-media, rights, human-QC or release verifier; the legacy release gate remains blocked.

## Security model

Credentials are checked by presence only and never returned in reports. The dashboard binds to `127.0.0.1` unless explicitly changed; keep it local. Its status and memory APIs and local safe-cycle endpoint require the ephemeral process token shown in the server terminal. Enter it in the page's inline form; it is held in tab-scoped session storage, not a URL. Owner detail pages use a separate HttpOnly, SameSite=Strict process-session cookie, while the landing page and lock-screen shell remain unauthenticated. The local source now holds the two historical package-download routes before reading their files, including for authenticated sessions; old/deployed copies remain unchanged. Clearing a session removes this browser's cookie; it does not revoke copies of the cookie. Restarting the server rotates both process tokens. Plain HTTP is not encrypted, so do not expose the dashboard to an untrusted network; the cookie is marked Secure when the terminating proxy indicates HTTPS.

The safe-cycle endpoint additionally requires a fresh one-time envelope defined in `config/operator-command-contract.json`. The controller checks STOP, explicitly disabled publish/destructive settings, a cooperative cross-process root lock, and an unconditional write-cycle hold at cycle entry. STOP does not interrupt an already-running cycle; checks and replay claims are process-local, not a cross-process transaction. A backwards wall-clock jump is rejected until the clock catches up; the process-local guard does not prove the clock is accurate. It is not a Drive mailbox or laptop bridge and cannot publish externally. Official OAuth/API credentials remain mandatory for any separately authorized YouTube, Instagram/Meta, Dropbox or other account action.

## Full one-command cycle

`python main.py autopilot` is currently held before full test discovery; the write-capable controller cycle is also held. The older intended sequence of queue repair, proposal mirroring, reports and agents is not running merely because source files or a schedule exist. A digest manifest is not a backup or restore proof. Do not run broad test discovery against a checkout while protected historical scope is held; run explicitly scoped tests instead.

## Release boundary

The GitHub YouTube workflow is dry-run only. Separately, repository-root `main.py` contains a guarded, network-capable resumable CH1 upload executor exposed by the `ch1-upload` CLI path. This is source capability only—not evidence of execution, authorization, valid Owner consent for a live slot, or live channel state. The CH1 gate pins a signing-key fingerprint in source; that is not live consent or proof of installation. The executor still requires an interactive Owner terminal. Committed publish/schedule flags remain false. Do not run, schedule, or enable publishing pending policy reconciliation, exact authorization and independent review. The legacy `scripts/release_gate.py` remains blocked even when its configuration and environment switches are enabled: it cannot independently verify exact final-media decode, QC, rights, and Owner approval. Generic file presence, flags, or a saved report are not that evidence.

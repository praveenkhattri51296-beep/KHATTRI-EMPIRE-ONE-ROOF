KHATTRI SUPREME V1 — LAPTOP KIT / READ FIRST

Sole V1 target rules reference (V1 Master):
  https://docs.google.com/document/d/1ikVzqwWN40Dly8a2-kh258lvqWYHwHfHS6BgKqsOAnY/edit
Check the exact non-trashed Drive ID, parent and text/plain export size and
SHA-256 in app/config/operator-command-contract.json. The old FILE-04
baseline and shorter same-title Doc are history, not fallbacks. Drift only
defers dependent work; running safety gates and live authorizations remain.
Historical references, not startup targets:
  FILE 04: https://drive.google.com/file/d/153apZwoAoIuR6vneJrMHz2_BAAUuNLpJ/view
  Its retired folder (not the current FILE-04): https://drive.google.com/drive/folders/1SCcQWx6k9uZIrPVEyidW3YrTnLbwbByi
GitHub main is the code source. Bundled config describes this build, not a
new rules authority; VERSION.json identifies the build, not the live laptop.

1-TAP START HERE (pending prep, not a new setup)
  1-TAP-START-HERE.md is navigation only. The installed 0-ONE-TAP-V1.cmd
  runs existing pending Stage-1 topic/idea prep only after exact installed
  bytes, the saved V1 release/route, the logon definition and fresh native
  observer evidence match. The current worker, scheduler, updater and mirror
  must also still be running in their expected Windows Jobs. These are local
  read-only checks before prep and each output, not remote uptime proof.
  The launcher never starts a task, updater or second watcher.
  The existing canonical Windows junction is accepted only if its target is
  the known physical CORE-LIVE legacy directory. The mirror and Stage-1 use
  that same install, without creating, following or repairing any other link.
  It uses the same inputs and result names as the running scheduler. Matching
  outputs are reused; collisions stay in place; only this run's temp is removed.
  STOP (including CONTROL_PLANE_STOP), PAUSE, security halt and rollback
  markers still win. Nothing is published.
  Paper trading freshness comes only from the existing redacted nightly quote
  and its source time. Stale/missing is unverified, not offline; no trading
  system, orders, account or lock is read or changed by 1-Tap.
  A matching task configuration is not an observed sign-in. No archive or test
  build may be used as the click target. Native cutover remains separately held.

OWNER OFFLINE: APPROVED PREP AND MONITORING ONLY
  Agents and system own checks, mismatch diagnosis, and bounded rechecks of
  the same approved inputs. Keep an unchanged HOLD in the system status, not
  another Owner prompt. Unaffected approved prep may continue on a verified
  running host; never bypass STOP, PAUSE, rollback, or security halt. Only
  surface a specific reserved decision once its prerequisites are ready.
  Owner absence, a GO flag, or a green check is not publish authorization.
  Current execution locks keep CH1 public Go-Live manual, CH2/IG/FB prep-only
  and trading/finance locked. The Master pin does not change them.
  Storage is capacity-report-only. V1 Master Section 17 is mirrored in
  app/config/retention-policy.json for metadata review only; no move/purge.
  Scheduled storage/thermal work does not compress, dedupe, erase or
  cold-route old files, and the owner does not start
  the worker scratch sweeper. Existing logs, releases and backups stay put.
  The pinned CH1 verifier checks signed scope; it does not attest a running
  publisher or grant unattended access. Actual Owner-offline publishing would
  require a separately reviewed execution path with verified advance signed
  consent, exact asset/slot/account/host and explicit UTC window/limits. The
  design GO is recorded; no repeat or per-run prompt inside an active scope,
  but do not activate from this guide. Across restarts, reconcile prior
  results and use explicit UTC with IST +05:30 display; never clock-force,
  rollover, or replay expired scope. Keep RULE 15 isolation.
  No 24/7 uptime or publish claim until there is fresh device/provider proof.
  Version-change notes below describe old source and observations, not
  instructions to reactivate historical updaters, folders, or GO routes.

ONE-TIME UPDATE REVIEW (read-only)
  The archived v11.38 updater looks for the old folder and old ZIP names.
  It cannot discover the new pair just because the files are on Drive. Do not
  recreate that folder, rename releases as a workaround, or install a second kit.
  On the reviewed local Drive Desktop V1 path, check that 01-CORE-KIT holds
  exactly one release trio and that 03-RUNTIME-PROOF and 09-VERSION-HISTORY
  are the existing separate folders. From a trusted staged kit (replace
  the bracketed values):

  python -I -B "<staged kit>\app\scripts\kit_version.py" --kit-root "<existing laptop kit>" --review-v1-home "<synced V1 folder>" --expect-version <release version> --release-sha256 <trusted ZIP SHA-256> --expect-main-commit <reviewed 40-character GitHub main commit>

  Obtain the hash and exact main commit independently of the candidate.
  A wrong commit, split feed, conflict copy, missing path or mismatched README
  holds review. This command never searches history/tests, moves files or
  verifies installed bytes. It does not run or reconfigure the updater, write
  status, install the kit or prove a live bridge. Never point an updater at
  history or Dropbox copies. On this candidate's existing CORE-LIVE install,
  the updater watch checks only the saved pinned 01-CORE-KIT feed against
  installed bytes and reports status. The scheduler, backup and health reuse
  that bound comparison instead of discovering a legacy ZIP folder or running
  an updater dry-run. A split feed, linked or replaced input, or missing pin
  leaves the feed unverified. A local match is not offsite delivery.
  Scheduled backup checks compare fixed files with the newest recognized
  backup's manifest, without copying the whole backup or executing its code.
  This does not verify a full restore or the 3-2-1-1-0 standard.
  Watch mode never installs, scans history or falls back to a legacy feed.
  Manual apply is a separate, reviewed action; this
  status is not approval for it. Before an approved cutover, verify the real
  route, exact release, backup and rollback; require fresh device and Drive
  evidence before reporting deployment. No archive or test authorizes publish.

READ-ONLY INSTALLED FILE CHECK (after an approved install)
  Use the same trusted checker and pins with --verify-installed-v1-home in
  place of --review-v1-home. Set --kit-root to the reviewed absolute physical
  CORE-LIVE kit path, not a Drive folder, junction or shortcut. A copied
  VERSION.json alone cannot pass: this compares the fixed kit-file set with
  the pinned release, including the updater, guards, both worker paths and
  six shipped policy files (schedule, operator, device bridge, intervention
  budget, charter, and retention/Section 17). Missing or changed policy bytes
  hold the readback.
  It does not enumerate the install, read keys or other local settings,
  start a process, or upload proof.
  A local timestamped match is not fresh device/Drive proof or Go-Live.

ONE V1 STATUS FILE / AUTOMATIC RECONNECT
  During the approved cutover, stop the old watcher and verify the laptop's
  Drive Desktop account and folder against this existing proof folder:
  https://drive.google.com/drive/folders/14rr3k4X3Ywi5iSAmMpohnIaAxC498Qs2
  From the approved kit folder, --detect-only previews the local candidate.
  After review and before starting the watcher, bind that exact path once:
  python -I -B app\scripts\laptop_runtime_mirror.py --bind-dest "<reviewed local proof folder>"
  Binding is local-only. The watcher writes a single SYSTEM-MANIFEST.json in
  that folder. It retries safely if Drive disappears; a different folder,
  multiple V1 homes, or a conflict never becomes a fallback. If the path or
  folder identity changes permanently, review it again rather than replacing
  the binding automatically. STOP, PAUSE, security halt and rollback still win.
  Tests and raw reports stay in place. Check the timestamps and freshness
  limits, not just the last reported state. The watcher rechecks the reported
  01-CORE-KIT route and its immediate layout automatically. A watcher scanning
  the whole V1 home, a split feed or an ambiguous copy is not that exact route.
  Normal reporting resumes when the same bound route and fresh reports match.
  Without release pins this checks layout and reported status, not kit bytes.

OPTIONAL INSTALLED BYTE READBACK IN THE SAME STATUS FILE
  After an approved install, with the watcher stopped, add the same three
  trusted release pins to the local --bind-dest command. The bind checks the
  installed files before saving the pins. An existing same-folder binding
  keeps its writer; a new release pin needs that same explicit local review.
  The watcher compares the fixed kit files only when fresh reports agree and
  the updater reports up_to_date on the exact feed. A mismatch or outage
  never applies a repair or copies another kit. Restored matching inputs are
  rechecked on the next pass. No vault, settings, keys or raw reports sync.

  Native Windows receipt (read-only): the already-bound, pinned Windows
  watcher adds a per-process windows_observer_run_id to matching readback.
  Native proof writes require the existing supervisor Job. Worker, scheduler
  and updater must each report publishing OFF. From the approved install:
  python -I -B app\scripts\laptop_runtime_mirror.py --capture-windows-receipt --expect-version <version> --expect-main-commit <commit> --release-sha256 <release SHA-256>
  This prints one redacted JSON document, or a hold with a null run ID. It
  does not write, enroll the device, start tasks or manufacture proof from
  Linux or stale data. The ID correlates mirror runs, not publisher identity.

  For provider readback, download the one exact SYSTEM-MANIFEST.json from
  the reviewed proof folder only if there is no conflict. Keep the original
  bytes. Read the object's ID, revision, SHA-256 and modified time from the
  provider and recheck the same metadata after download. From a trusted
  staged script, verify with the run ID and SHA-256 from the same independent
  native capture. Neither the provider digest nor the run ID alone can pass.
  python -I -B app\scripts\laptop_runtime_mirror.py --review-proof "<download>\SYSTEM-MANIFEST.json" --expect-version <version> --expect-main-commit <commit> --release-sha256 <release SHA-256> --receipt-sha256 <provider SHA-256> --provider-modified-utc <provider UTC> --expect-windows-run-id <native run ID> --expect-local-receipt-sha256 <native receipt SHA-256>
  For an independently delivered Dropbox copy, replace --receipt-sha256
  with --receipt-dropbox-content-hash and use that revision's content_hash
  and server_modified. Do not copy between providers or reformat a receipt.
  A later file revision, even with the same run ID, is not the captured one.

  Inclusive max ages: readback 90s, worker 180s, scheduler 120s, updater 300s.
  The native receipt stores UTC Z. Valid offsets in source reports and
  provider metadata are compared as instants, not substituted into the receipt.
  A recent sync timestamp cannot renew any old signal or readback.
  Freshness is checked after reading and before handoff. If times are out
  of order, check the laptop and observer clocks and read back the exact
  object again; do not edit old timestamps or widen the freshness window.
  A pass checks one unsigned report, not device identity, uptime or approval.
  The kit needs a real running laptop and Drive Desktop. None of these checks
  changes the updater, grants remote control or authorizes install or publish.

HISTORICAL KIT NOTES (not current device status)
KHATTRI SOVEREIGN CORE v11.23 — LAPTOP KIT (respawn command as one verbatim string: the popup bug really dies here)

WHAT CHANGED IN v11.23 — SPAWN COMMAND STRING (V11.22 FIX DID NOT SURVIVE CMD)
  Why: v11.22 quoted the title but passed it as a LIST arg — list2cmdline
  rewrote it to start \"TITLE\" (backslash-quotes cmd.exe cannot parse),
  so the 11.22 epoch refresh popped the SAME "cannot find" error and the
  sidecars died again (Drive stale, proven by mirror code: first pass is
  immediate and throttle-free, so silence means dead).
  G1. _sidecar_start_cmd now returns ONE string, passed verbatim to
      CreateProcess: cmd /c start "TITLE" /min + list2cmdline(python tail)
      — byte-shape-identical to 1-START's live-proven sidecar launches.
      Pinned character-exact by tests, including spaced-path quoting.
  G2. Heartbeat sidecar_epoch gains "spawned": {title: verified-detail},
      so Drive itself proves every respawn verified — no more blind trust.
  G3. Zero-regression: only worker + banner + README differ vs v11.22; all
      9 scripts byte-identical (chain-of-custody pin).

WHAT CHANGED IN v11.22 — SIDECAR RESPAWN FIX (LIVE-PROVEN BUG)
  Why: the v11.18 boot (photo proof) showed the epoch refresh kill all 5
  sidecars and then fail every respawn with Windows popups "cannot find
  'KHATTRI-...'": the worker's spawn command passed the console title
  UNQUOTED, so cmd tried to RUN the title as a program. Sidecars stayed
  dead (mirror stale, no auto-update) while the worker looked fine.
  F1. _sidecar_start_cmd quotes the title exactly like 1-START does
      (start "TITLE" /min ...), pinned byte-exact by tests. Every future
      version-boot refresh now really respawns the sidecars.
  F2. The runner verifies each spawn via tasklist WINDOWTITLE polling and
      receipts launched_verified vs launched_unverified — the epoch receipt
      can never again blindly claim "launched" for a dead sidecar.
  F3. Zero-regression: only worker + banner + README differ vs v11.21; all
      9 scripts byte-identical (chain-of-custody pin incl. boot_preflight).

WHAT CHANGED IN v11.21 — SMART 8090 PREFLIGHT (NO MORE "ALREADY LIVE" DEAD-END)
  Why: re-running 1-START while an older-version or stale worker held :8090
  just exited with "Already LIVE", forcing manual Task Manager kills.
  P1. New app/scripts/boot_preflight.py runs at every 1-START boot: it reads
      this kit's own runtime/heartbeat.json + live VERSION.json and the
      :8090 listener PID. Port free -> launch. Same version + fresh
      heartbeat + PID match -> refuse ("Already LIVE", as before). Older
      version or stale heartbeat (>15 min) with PID match -> cleanly
      terminate that worker (graceful taskkill, forced if needed, image
      verified python.exe) + its 5 sidecar consoles, wait for :8090 to free,
      then launch automatically. Zero manual Task Manager for same-kit cases.
  P2. Fail-closed, never cross-kit: unknown squatter PID, another kit folder's
      worker, unreadable version, or owner halt flags (STOP/PAUSE/
      SECURITY-HALT) -> refuse or proceed exactly like the old guard; the
      preflight only ever kills a worker proven to be this kit's own.
  P3. Zero-regression: worker + all 8 sidecars byte-identical to v11.20
      (chain-of-custody pin); only 1-START guard + kit_version inventory +
      banner + README differ, plus the one new preflight script.

WHAT CHANGED IN v11.20 — TRADING PAPER STATUS, STRICTLY READ-ONLY DISPLAY
  What: dashboard (127.0.0.1:8090) gains a "Trading Paper" card and
  nightly-status.json gains "trading_paper_status", both quoting one file
  written by the owner's separate paper-trading process:
  G:\My Drive\KHATTRI-BLIND-OUTPUT\trading-status.json. Missing file shows
  null/UNKNOWN ("not_reported"); garbage shows "report_invalid" — zero fake
  greens, and the dashboard card stays neutral unless explicitly reported.
  T1. RULE 15 Zero-Mix + trading_finance_access=false strictly intact: the
      quoter is read-only (one bounded read, never writes/signals/executes),
      drops sensitive-looking keys (key/secret/token/...) and all nested
      objects, keeps at most 24 short scalars, and cannot influence the
      loop. No trade command, no key, no new HTTP input exists anywhere.
  T2. Honesty extras: "paper_only" is true only when the file explicitly
      says mode == "paper"; a non-paper mode renders amber, never green.
      Worker + nightly carry identical quoters pinned by the same fixtures.
  T3. Zero-regression: only worker + nightly_status + banner + README differ
      vs v11.19; all other sidecars byte-identical (chain-of-custody pin).

WHAT CHANGED IN v11.19 — PER-CYCLE SIDECAR SUPERVISION (NO SILENT DEATH)
  Why: v11.15 epoch respawns sidecars at boot only. A sidecar dying mid-run
  (observed: mirror + updater dead while worker stayed alive) went silent —
  cloud went stale, auto-update stopped, heartbeat still said ok:true.
  S1. Worker stats each proof-backed sidecar's status file every cycle
      (mirror/nightly/scheduler/updater; microseconds when green) and
      relaunches stale ones with the exact 1-START spawn command (zero
      drift): kill-by-window-title + minimized respawn, the proven epoch
      sequence. STOP/PAUSE/SECURITY-HALT always wins: halted loops are
      observed, never respawned. Per-sidecar cooldowns forbid respawn loops.
  S2. Heartbeat gains an explicit "supervisor" field (green/degraded/halted/
      boot_grace + per-sidecar proof ages) — no more ok:true while a sidecar
      is silently dead. Keep-awake stays unsupervised by design: no proof
      file exists, and supervision without proof would be a claim, not a fact.
  S3. Zero-regression: boot epoch logic behavior-identical (shared spawn
      builder), all 8 sidecar scripts byte-identical to v11.17/v11.18.

WHAT CHANGED IN v11.18 — WINDOW-CLOSE SELF-HEALING (KEEP-ALIVE TASK)
  Why: v11.17 proved the worker lives inside the 1-START window while the 5
  sidecars own theirs — closing 1-START kills the worker (heartbeat freezes)
  while sidecars stay fresh. v11.18 closes that last gap with zero new
  daemons and zero process killing.
  K1. 10-KEEPALIVE.cmd (new) — every 5 minutes via Task Scheduler: if
      STOP/PAUSE/SECURITY-HALT exists, or :8090 is LISTENING (worker alive),
      it does nothing. Only when the worker is truly absent does it relaunch
      1-START minimized (whose own double-launch guard dedupes races) and
      append one line to runtime/keepalive.log. Never kills, never deletes.
  K2. 3-INSTALL now registers BOTH tasks (logon auto-start +
      5-minute keep-alive, both /RL LIMITED, no admin); 4-REMOVE deletes
      both. One-time re-run of 3-INSTALL picks up the keep-alive.
  K3. Audit: v11.0-v11.17 items re-verified present (24/24 markers + full
      suite); only the 3 installer .cmd + banner + README + manifest differ.

WHAT CHANGED IN v11.17 — CLOUD-VS-LAPTOP TRUTH, ONE EXACT FIELD
  Why: v11.16 proved fresh sidecars can hide a stale worker loop. The nightly
  report now carries cloud_vs_laptop_24x7: laptop liveness (heartbeat),
  Drive-mirror freshness (.mirror-status), the private-cloud pool report
  (storage-pool), and the exact scheduler job set actually running — with a
  fixed-vocabulary verdict (laptop_live/stale/unknown × cloud_mirrored/stale/
  unknown). Read-only, additive only: every v11.16 byte, job, and test still
  passes unchanged (zero regression, pinned by the suite).

WHAT CHANGED IN v11.16 — HISTORICAL ONLY, NOT CURRENT RETENTION
  Do not reactivate the old log compression, duplicate removal or cold routing.
  Why: v11.15 woke the loop up; v11.16 keeps a small laptop lean forever.
  P1. STORAGE POOL (new, daily) — scans C:/D:/E:/F:/G: free space, routes cold
      ledger archives to KHATTRI-COLD/ on the freest drive (sha-verified moves
      with receipts), gzips logs older than 7 days (round-trip verified),
      deletes only byte-identical dupes. Live ledger/state/flags/backups/
      vaults/secrets are never touched; every candidate passes the L5 firewall.
  P2. PAGEFILE WATCH — thermal reports Windows pagefile (or Linux swap) health,
      strictly read-only; info-only note when RAM is high with no virtual RAM.
      Throttle levels untouched.
  P3. LOW-RAM STAGGER — Stage-1 runs sequential with settle pauses; at >=85%
      RAM, heavy modules with Owner inputs defer honestly (ram_deferred) while
      the light ch2 quote still runs. Inputs never touched, retried next run.
  P4. ZERO RE-SIGNING — the verified Owner signature bundle
      (KHATTRI-BLIND-OUTPUT/SAFE-UPLOAD-TO-DRIVE/) is hashed before every
      update/rollback, copied into the backup, verified byte-identical after,
      and receipted (hash-only) in runtime/SIGNATURE-PRESERVED.json, so
      owner_signature_bound stays true with no Owner re-run. Local only —
      the mirror still refuses every .pem/.key (RULE 10).
  P5. CLEAN ARCHIVING — after each verified update, older runtime/backup-*
      folders move (rename, never delete; newest 2 stay live) into
      runtime/archive/ with a receipt; Drive mirrors this with
      ARCHIVE/OLD_VERSIONS (latest 2 versions at root).
  Sidecar epoch-restart from v11.15 ships byte-identical (zero regression).
  Proven in sandbox: scheduler --once 7/7; pool compress/dedupe/route honest;
  updater applies 11.15.0 -> 11.16.0 end-to-end.

KHATTRI SOVEREIGN CORE v11.15 — LAPTOP KIT (activation release: worker refreshes stale sidecars on first boot)

WHAT CHANGED IN v11.15 — THE WORKER WAKES THE NEW CODE UP BY ITSELF
  Why: v11.14 applied cleanly but its new scheduler/thermal/mirror never ran —
  the updater swaps FILES while the five sidecar consoles keep the OLD code in
  memory. The worker is the only component that restarts itself after an update,
  so now its first boot on a new version kills the stale KHATTRI-* consoles and
  spawns fresh ones from the live kit (SIDECAR-EPOCH.json receipt, epoch state
  in the heartbeat). Zero manual relaunch, zero duplicates, retry-capped.
  U1. WORKER-ONLY CHANGE — all v11.14 sidecar code ships byte-identical; this
      release exists purely to ACTIVATE it. scheduler/thermal/mirror/probe
      untouched since v11.14 (verified in tests).
  Proven in sandbox: epoch refreshes 5 sidecars then goes silent; partials retry
  x3 then abandon loudly; updater applies 11.14.0 -> 11.15.0 end-to-end.

KHATTRI SOVEREIGN CORE v11.14 — LAPTOP KIT (7 layers LIVE + stage-1/e4d on schedule + RAM triage + no double-launch)
Built from GitHub by the deterministic kit builder (tools/build_laptop_kit.py):
kit source = kit-source-v11.14/ in this repo + worker.py from
deployment/ch1_ch2_worker/worker.py (no worker change; worker is
byte-identical to v11.11/v11.12/v11.13)
Package date (UTC): 2026-11-21

WHAT CHANGED IN v11.14 — STAGE-1 + E4(D) JOIN THE 24/7 LOOP, RAM NAMES ITSELF, NO DOUBLE WINDOWS
  Why: v11.13 proved every guard reports, but the Stage-1 suite and the E4(d)
  hook never ran on schedule (heartbeat showed report_missing), a 4GB laptop
  gave no RAM triage, and a second 1-START double-click spawned duplicate
  sidecars. v11.14 wires the loop shut with zero manual steps.
  T1. SCHEDULER RUNS STAGE-1 + E4(D) — stage1_suite.py (all 6 modules) and the
      new e4d_probe.py run hourly; heartbeat stage1/e4d states go LIVE.
  T2. E4(D) PROBE, OWNER-GATED — first READY CH1 slot quoted from the locked
      schedule (worker state set, zero drift); optional runtime/e4d-request.json
      pins win; --execute hard-refused; Phase-1 dry-run only, 0 uploads.
  T3. THERMAL NAMES TOP-5 RAM + SAFE RELIEF — top_processes by name in every
      report; relief = own gc.collect() + own EmptyWorkingSet only. Never kills,
      never touches user apps. Before/after mem % always reported.
  T4. MIRROR COVERS 12 + RESULT-OPTIONAL — stage1-suite.json, hook + probe
      receipts join the required set; the Phase-2 result rides optional.
  T5. 1-START DOUBLE-LAUNCH GUARD — refuses a second window while :8090 is
      LISTENING. One worker, one scheduler, zero duplicates.
  T6. DETERMINISTIC BUILDER — future kits build from GitHub with one command
      and byte-identical output for identical inputs (see builder notes below).
  Proven in sandbox: scheduler --once runs all six jobs; probe finds S04_NEW and
  writes BLOCKED_CONSENT live; updater applies 11.13.0 -> 11.14.0 end-to-end;
  mirror copies 12 with firewall clean; two builds = identical zip bytes.

WHAT CHANGED IN v11.13 — NO SIDECAR CAN DIE SILENTLY ANYMORE + GUARDS RUN ON SCHEDULE
  Why: v11.12 proved the update path (11.7.0 -> 11.12.0 applied live), but two
  sidecars never wrote their first file and left zero evidence. v11.13 makes
  every silent death impossible and puts the periodic guards on a schedule.
  S1. CRASH RECEIPTS ON ALL 10 SIDECARS — auto-updater, nightly-status,
      mirror, integrity, thermal, backup, suite, health-doctor, keep-awake
      and the new scheduler each wrap main() so ANY escaping death writes a
      one-line runtime/<name>-crash.log (error type + argv, no traceback, no
      secrets) instead of vanishing. The mirror copies crash logs to Drive.
  S2. BACKSLASH-QUOTE KILLED AT THE SOURCE — 1-START + 9-APPLY now pass
      --kit-root "<kit>." (trailing dot, same folder), so the cmd.exe
      trailing-backslash artifact cannot occur for any sidecar, ever.
  S3. SOVEREIGN SCHEDULER (app/scripts/sovereign_scheduler.py, new sidecar)
      One --watch loop runs integrity --once (900s) + thermal (300s) +
      suite (3600s) + backup rehearsal (21600s) in-process, writes
      runtime/scheduler-status.json every tick (per-job runs/rc/errors),
      never dies on a bad job, and also carries a crash receipt.
  S4. MIRROR COVERS 9 REPORTS + 10 CRASH LOGS — scheduler/integrity/
      thermal/backup/suite reports join the required set; crash logs ride
      as optional (copied when present, silent when absent, never fatal).
  S5. 9-APPLY AUTO-FALLBACK — when auto-detect finds no sync folder it now
      retries by re-detecting the Drive Desktop source (any mounted letter).
      Recovery is one double-click, zero typing.
  Proven in sandbox: all 10 crash receipts fire on a forced death; scheduler
  --once runs all four jobs with honest states; 11.12.0 -> 11.13.0 applied by
  the v11.12 updater; mirror copies 9 + 2 crash logs with firewall clean.

WHAT CHANGED IN v11.12 — THE UPDATER CAN NO LONGER DIE SILENTLY
  Why: a v11.7 laptop sat through v11.8/v11.9/v11.10/v11.11 without updating.
  Cause, proven from the shipped code: (1) sync-root detection accepted the
  FIRST existing root even when the kit folder was absent there, so --watch
  could idle forever on a nonexistent path; (2) the --watch loop EXITED on
  any refused pass, so one torn zip mid Drive-sync killed the watcher
  permanently; (3) no pass ever wrote observable state (minimized console
  only). The nightly writer had the same silent-death shape.
  Fixes (kit-only, all update gates byte-identical: SHA-256 every file,
  staged VERSION agree + check_kit, backup + atomic swap, runtime/ never
  touched, rollback on failure):
  U1. DETECTION PROVES THE KIT FOLDER (app/scripts/auto_updater.py)
      A sync root only counts when KHATTRI SUPREME V1 exists (legacy alias accepted)
      under it; roots without it are skipped, and the sync dir is
      re-detected on EVERY watch pass (Drive mounts move).
  U2. WATCH NEVER EXITS ON A BAD PASS — a refused/failed/crashed pass is
      logged, counted (consecutive_failures), and retried next pass. Only
      Ctrl+C stops the loop. Zero-byte (mid-sync placeholder) zips are
      skipped, never chosen.
  U3. EVERY PASS WRITES runtime/auto-updater-status.json (schema
      KHATTRI_AUTO_UPDATER_STATUS_V1: current_version, sync_dir,
      detect_reason, decision, candidates_seen, last_applied) and the
      mirror copies it to Drive, so the watcher's state is visible from
      the phone instead of hidden in a minimized window.
  U4. NIGHTLY WRITER CANNOT DIE SILENTLY (app/scripts/nightly_status.py)
      A build failure writes an honest in-band error file
      (status=error, nothing invented) and the loop retries next pass.
  U5. ONE-CLICK RECOVERY (9-APPLY-PENDING-UPDATE.cmd, new): runs a single
      verified --once pass with on-screen APPLIED / UP_TO_DATE /
      NO_SYNC_DIR / NO_CANDIDATE / REFUSED guidance. After APPLIED, close
      the 1-START window and double-click 1-START again so the new
      sidecars launch.
  Recovery for a stuck laptop (one command, then re-run 1-START):
      9-APPLY-PENDING-UPDATE.cmd  (Drive Desktop source auto-detected)
  Proven in sandbox: v11.7-installed kit jumped 11.7.0 -> 11.12.0 in one
  verified pass (backup holds 11.7.0, runtime preserved, restart flag
  written); torn-zip pass refused then applied on retry without a watcher
  restart; decoy sync roots without the kit folder are skipped.

WHAT CHANGED IN v11.11 — ALL 7 SOVEREIGN LAYERS, 100% built + wired + tested
  L1. FILE-INTEGRITY GUARD & AUTO-RECOVERY (app/scripts/integrity_guard.py)
      Boot + periodic (--watch) verify of EVERY .py/.cmd/config file against
      pinned SHA-256 (manifest + SHA index), including planted-file
      detection. Drift heals from the newest verified local snapshot (only
      files the snapshot proves byte-identical to the pins; atomic
      replace); unrecoverable tamper writes runtime/SECURITY-HALT.flag and
      the worker + watchdog stop for a human. The START launcher proves
      integrity before anything else starts. Honest limit: a snapshot can
      only repair files UNCHANGED since its version — versioned-file damage
      needs the Drive zip (human restore).
  L2. VAJRA CHAIN + TPM 2.0 + BLIND CHECK — the worker ledger already
      hash-chains + verifies every append (unchanged). tpm_readiness.py adds
      read-only Win32_TPM SpecVersion/IsActivated/IsEnabled (booleans only)
      plus a verify-only Ed25519 blind-ceremony probe (pubkey + attestation
      + signature + manifest; openssl verify; private key NEVER touched,
      zero password prompts).
  L3. THERMAL/POWER/STORAGE GOVERNOR — thermal_guard.py adds AC/battery
      sampling (wmic/sysfs, unknown where absent) with low-battery backoff,
      and enforces a 128 MB cap on kit-owned runtime/scratch/ (oldest
      first, symlinks never touched, counts logged). Backoff still via
      THROTTLE.flag, honored by the worker.
  L4. SANDBOX RESTORE REHEARSAL — backup_verify.py now restores the newest
      backup into a TEMP sandbox copy and verifies the COPY (proving the
      bytes actually restore; sandbox always removed; honest in-place
      fallback if the copy fails).
  L5. ZERO-LEAK SECRET FIREWALL (app/scripts/secret_firewall.py) — filename
      + extension + PEM/KDBX/OAuth/DPAPI/Cryptomator headers + Shannon
      entropy. Wired into runtime mirror (blocks tainted telemetry from
      Drive), safe_cleanup (superset of its sniff), bridge --hash (tainted
      files never hashed/listed). Kind codes only — bytes never printed.
      Repo git is covered by the existing CI secret scanner.
  L6. CRASH-SAFE UPDATER + ROLLBACK — every apply now writes
      UPDATE-HEALTH-REQUIRED.json; the first worker boot proves the new kit
      or writes ROLLBACK-REQUESTED.flag + exits 2, and the START loop runs
      auto_updater --rollback (newest VERIFIED backup back live, failed code
      parked in runtime/failed-*/, live Owner secrets win, markers consumed,
      max 2 tries then human). runtime/ + PAUSE/STOP + blind output + keys
      still preserved across every swap.
  L7. UNIFIED COMMAND CENTER — worker dashboard http://127.0.0.1:8090/
      (already the launcher default) gains a Sovereign-layers section +
      /sovereign API quoting all 7 layers fresh every cycle (missing =
      not_reported, never green). Drive nightly-status.json continues via
      the runtime mirror (now firewall-gated).

  UPGRADE: let the running 11.10 kit self-update from the synced Drive
  folder (verified in sandbox: staged -> applied + health marker, backup
  holds 11.10.0, runtime preserved, restart flag written, KIT_CURRENT
  11.11.0; rollback + boot-probe paths also proven in sandbox).

KHATTRI SOVEREIGN CORE v11.10 — LAPTOP KIT (system/security/vault/self-healing)
Built from GitHub main commit: bd439d5 (PR #162 merged) + arena/4c1a0fca
working tree (thermal throttle, audit chain, TPM/backup checks, health
doctor, system suite, vault hardening)
Package date (UTC): 2026-11-20

WHAT CHANGED IN v11.10 — 100% laptop/system layers, zero channel features
  1. AUTO-COOLING / THERMAL & RESOURCE GUARD
     (app/scripts/thermal_guard.py) — samples CPU %, memory %, disk % and
     package temperature (WMI thermal zone on Windows, sysfs on Linux;
     "unavailable" where the laptop exposes nothing — honest, never faked).
     Thresholds CPU 70/85, mem 80/90, disk 90/95, temp 75/85 C. First hot
     sample only watches; a second agreeing sample (or the flag already set)
     throttles — critical heat acts at once. Writes
     runtime/thermal-guard.json and maintains runtime/THROTTLE.flag (present
     = back off, absent = normal). The worker honors the flag: cycle sleep
     x4 + heavy staging SHA-256 audit skipped, heartbeat carries
     throttled=true, escort line notes it — all resume automatically when
     the guard clears the flag. Never a halt, never a pause. Run every
     15 minutes from Task Scheduler:
       python -I -B app/scripts/thermal_guard.py --once
     Stdlib-only, zero network, no admin rights.

  2. VAULT & KEY FINDER HARDENING — laptop_secret_candidates.py now also
     excludes .kdbx/.kwallet + id_ecdsa/id_dsa BEFORE any metadata is read
     (the REAL_LAPTOP_SCAN_HELD safety hold is untouched: still held, still
     metadata-only). safe_cleanup.py (v11.10) additionally refuses folders
     by CONTENT: every file's first 8 KiB is sniffed for PEM armor, KeePass
     magic, and AWS/GitHub/Slack/Google token prefixes; a match refuses the
     whole folder with a kind CODE only — matched bytes are never printed,
     logged, or stored. Rollback now also refuses to restore into a
     protected zone or over a symlink. Still dry-run by default, still
     archive-only, still manifest + reverse.

  3. TRINETRA/VAJRA FOUNDATIONS (no backdoor, no password collection)
       * audit_receipts.py — append-only SHA-256 hash-chain ledger
         (runtime/system-audit.jsonl). --append seals one event,
         --verify replays the chain (exit 2 + entry number on tamper).
         The thermal guard and system suite seal their transitions here.
       * tpm_readiness.py — READ-ONLY TPM/device-identity check. Asks the
         OS only for presence booleans (Get-Tpm on Windows, /dev/tpm* +
         sysfs on Linux). Never reads serials, keys, PCRs, or anything
         identifying; writes runtime/tpm-readiness.json (ready /
         not_observed). Pairs/trusts nothing — pairing stays an Owner
         ceremony.
       * backup_verify.py — 3-2-1-1-0 verification, local reads only:
         newest runtime/backup-* passes a real kit_version restore
         rehearsal; the synced Drive folder's newest zip + SHA index pair
         is fully re-hashed (streamed); heartbeat/ledger freshness; the
         offline leg is Owner-attested via
         runtime/offline-backup-receipt.json {"media","stored_utc"}. No
         Drive API, no passwords, no keys. Needs --sync-dir for the Drive
         leg, else that leg honestly reports not_configured.

  4. OFFLINE HEALTH DOCTOR + SYSTEM SUITE + WATCHDOG WIRING
       * health_doctor.py — one verdict (healthy/attention/critical) over
         worker liveness, ledger growth, disk free, thermal, backup, TPM,
         audit chain, and updater dry-run. Read-only; exit 0/2/1.
       * system_suite.py — runs all five in order into
         runtime/system-suite.json (ok/partial/pending per module) and
         seals the run in the audit chain. Every failure recorded, never
         fatal:
           python -I -B app/scripts/system_suite.py --sync-dir "<synced Drive folder>"
       * nightly-status gains a "system" block (suite/health/thermal) and
         the worker heartbeat gains throttled + flag presence.
       * The existing auto-updater + watchdog are unchanged and still safe:
         SHA-256 verified, backup before apply, restart hook. This kit was
         proven to self-update 11.9 -> 11.10 in the sandbox (see below).

  UPGRADE: copy this zip's folder next to the old kit, or let the running
  11.9 kit self-update from the synced Drive folder (verified in sandbox:
  staged -> applied, backup-*/11.9.0 kept, runtime + heartbeat preserved,
  restart flag written, KIT_CURRENT 11.10.0).

KHATTRI SOVEREIGN CORE v11.9 — LAPTOP KIT
Built from GitHub main commit: bd439d5 (PR #162 merged: worker Stage-1 ops
surfacing) + arena/7241cdab working tree (Phase-2 executor result surfacing)
Package date (UTC): 2026-11-20

WHAT CHANGED IN v11.9
  1. PHASE-2 EXECUTOR (app/scripts/legal_uploader_executor.py) — the ONLY kit
     code allowed to reach YouTube, and the ONLY execution path for E4(d). One
     slot, one PRIVATE upload, or refusal. Guards in order: Owner halt flags,
     real-terminal-only engine guard (refuses CI/non-TTY/missing confirmation,
     NO override), full Phase-1 offline gate re-run, consent quota ledger,
     legal plan (delete false, RULE 11 English-only, thumb 1280x720 scrubbed,
     privacy FORCED private), token exchange + granted-scope firewall,
     https-only resumable session (single attempt, never retries), streamed
     video PUT + thumbnail. Declared network: oauth2.googleapis.com +
     googleapis.com/upload/youtube/v3 ONLY — no endpoint override exists.
     No delete/update/wipe/public path exists. Secrets never printed/stored.
     Success writes runtime/legal-uploader-result.json + appends
     runtime/legal-uploads-ledger.jsonl. Sandbox-proven: all refusals fire
     (halt/CI/non-TTY/env/gate/quota/plan), full flow verified against stubs
     (real bytes streamed, quota enforced, receipt secret-free). Real upload
     still UNPROVEN: 0 uploads until the Owner runs it in a real terminal.

  2. STAGE-1 SUITE NOW COVERS 6 MODULES — pillar_package (via
     runtime/stage1-ideas.json, exactly-3-word ideas), tax_reserve (via
     runtime/stage1-tax.json), and the new ch2_prep reporter join ctr_doctor
     + igfb_prep + exif_scrubber. ch2_prep quotes the tb-s01e01 boards
     (selection/cast/rights checklist, report-only); nightly-status CH2
     pillar now reflects it. All 6 verified in the sandbox.

  3. RESULT SURFACING — nightly-status shows e4d_executor_result (missing
     until a real upload succeeds); the worker heartbeat + report carry the
     same receipt quote for Owner review.

KHATTRI SOVEREIGN CORE v11.8 — LAPTOP KIT
Built from GitHub main commit: 116e582 (PR #161 merged: FILE 04 Section E4
gate-derived publish authority + worker security-halt marker + auto-updater
restart hook + Stage-1 ops surfacing)
Package date (UTC): 2026-11-20

WHAT CHANGED IN v11.8
  1. E4(d) LEGAL-UPLOADER HOOK, PHASE 1 (app/scripts/legal_uploader_hook.py) —
     consent-first offline pre-flight for one CH1 slot. Same order and same
     pinned values as GitHub main: Ed25519 consent verify (OpenSSL), exact
     consent claims vs the locked schedule, private-vault OAuth probe
     (presence-only, secrets never printed), upload+readonly scope firewall,
     asset/thumbnail hash binding, privacy forced private. Default run writes
     runtime/legal-uploader-hook.json and exits 0 READY / 3 BLOCKED. --execute
     always refuses (phase_1_dry_run_only): no executor ships, E4(d) stays
     unproven, uploads_performed stays 0. Zero network.

  2. STAGE-1 SUITE RUNNER (app/scripts/stage1_suite.py) — wires ctr_doctor +
     igfb_prep + exif_scrubber into one runtime/stage1-suite.json. Feed it
     Owner inputs (runtime/analytics.json, runtime/stage1-topics.json,
     runtime/stage1-images/); missing inputs record pending, never fail.
     The worker heartbeat and nightly-status quote the suite for Owner review.

  3. WORKER + NIGHTLY-STATUS SURFACING — the worker adds read-only
     stage1_suite / e4d_legal_hook summaries to its cycle report + heartbeat
     (claims are surfaced, never adopted: worker publish stays false).
     nightly-status shows the suite verdict, per-pillar IG/FB prep state, the
     hook state, and the post-merge Stage-2 blocker (consent + vault OAuth +
     Phase 2 executor still needed).

  4. BUILT FROM MERGED MAIN 116e582 — VERSION.json now pins the real merged
     main commit (v11.7 pinned the pre-merge branch head 5b91a3b).

WHAT CHANGED IN v11.7
  1. BRIDGE AUTO-UPDATER (app/scripts/auto_updater.py) — the kit now updates itself.
     The START watchdog launches it as a sidecar (--watch, 300s). It reads ONLY the
     local synced Drive folder KHATTRI SUPREME V1 (legacy alias 00-KHATTRI-LAPTOP-24X7-CORE-V11) (zero network, zero
     remote backdoor) for a newer Khattri-Sovereign-Core-v11.X-Laptop-Kit.zip +
     SHA256-KHATTRI-SUPREME-V1.X.txt. Before anything on disk changes it verifies: the zip
     version is STRICTLY newer than VERSION.json, and EVERY file inside the zip
     SHA-256-matches the index (streamed, in memory). It then extracts, re-checks
     VERSION.json + kit_version.check_kit, backs the current kit up to
     runtime/backup-<version>-<ts>/, swaps atomically (runtime/, PAUSE.flag, STOP,
     KHATTRI-BLIND-OUTPUT/, .secure/, credentials and *.pem are preserved), and
     runs a post-swap self-check. Self-check failure = automatic rollback, no
     restart. Success writes runtime/AUTO-UPDATE-APPLIED.json and
     runtime/RESTART-FOR-UPDATE.flag; the worker clears the flag and exits 2 so
     the watchdog restarts it with the new code. You never swap folders by hand
     again — drop a newer zip in the synced folder and the kit upgrades itself.

  2. MIRROR TARGET FIXED — heartbeat.json, khattri_v11_ledger.jsonl and
     nightly-status.json now copy into the telemetry SUBFOLDER (runtime /
     KHATTRI-BLIND-OUTPUT, Drive folder 1uHhr6rudqBtoHv7LlWy46UWLcED37s1F)
     instead of the My Drive root. The mirror searches the sync root for the
     folder that already holds heartbeat.json (bounded, offline); if none
     exists it creates <sync root>/runtime. No more telemetry dumped in root.

  3. STAGE 1 MODULES BUILT (all report-only, zero network, Zero-Mix):
       - ctr_doctor.py      3-Hour CTR Auto-Rescue Doctor: Thumbnail A/B spec,
                            Title B (English-only), 60-min + 24h velocity boosters
                            for any CH1 video 3h+ old under 4% CTR.
       - pillar_package.py  3-Word Idea -> 10x Pillar Package: one idea becomes
                            a 10-element package per pillar (CH1/CH2/IG/FB).
       - igfb_prep.py       IG/FB God-Tier Pre-GO Prep: 1080x1920, 3-sec hook,
                            5-8 hashtags, FB dual-format (vertical + landscape).
       - exif_scrubber.py   EXIF/Owner-leak scrubber (JPEG/PNG, copy-only) +
                            False-Strike SHA-256 counter-proof receipts.
       - tax_reserve.py     Section 44ADA tax-reserve + 50/30/20 ledger.
                            Non-secret: trading_finance_access stays False,
                            reads only an Owner-typed income figure.
     Each writes one JSON to runtime/. None publishes. None touches a vault.

  4. FILE 04 Section E4 is now IN THE KIT — the worker ships the gate-derived
     publish authority (RULE 9/33): no static publish_authorized=false lock,
     per-slot authority derived at the upload gate from Ed25519 Owner consent.
     The worker is a read-only monitor and still never publishes.

CARRIED FORWARD FROM v11.6 (all still active)
  0. (v11.7 items above)

WHAT CHANGED IN v11.6 (previous)
  1. Windows path quoting FIXED (the KIT_MANIFEST_MISSING bug). When the kit lives at
     a path with spaces, or the .cmd passes a %KIT_DIR% ending in a backslash
     (cmd.exe + C runtime turn `"D:\kit\"` into `D:\kit"`), kit_version.py,
     nightly_status.py and laptop_runtime_mirror.py now strip matched quote pairs,
     orphan trailing quotes and surrounding whitespace before touching the disk.
     Diagnostics JSON-encode paths, so a path can never again print with an extra
     quote that was never part of the real path. Embedded quotes / control
     characters are rejected fail-closed (KIT_PATH_INVALID) instead of mis-statting.
     Regression-tested: '"D:\KIT LIVE\"', trailing backslash-quote, double quotes,
     tab/newline padding, path with spaces.

  2. SECURITY HALT marker — the watchdog can now tell WHY the worker stopped.
     worker.py leaves runtime\SECURITY-HALT.flag (fixed token only:
     ledger_integrity_tamper_detected | dead_man_switch_env_hook; never a path,
     never a secret) on a genuine security halt. 1-START-LIVE-24X7-CORE-V11.cmd
     halts the watchdog on that file — a human must inspect the ledger and delete
     the flag before restart. Kill switches (STOP / PAUSE.flag) and an interrupted
     window (Ctrl+C / closed console) behave exactly as before: halt vs restart.

  3. Auto-version progression is one command, not a ritual:
        python -I -B app\scripts\kit_version.py --kit-root . --bump 11.7.0 ^
            --main-commit <sha> --notes "..."
     It refuses non-increases and malformed versions, rewrites VERSION.json atomically
     (previous_version auto-captured), and re-hashes every APP_FILE. Future merged
     upgrades bump cleanly; stale kits keep flagging via --expect-version.

  4. nightly-status.json is now per-pillar truthful about Stage 2:
        stage1.pillars[] = CH1 (ready/total of 6 slots) + CH2/IG/FB state
        "pre_staged_not_wired_in_kit" (never invented green)
        stage1.owner_pause = true when STOP / PAUSE.flag exists (stage1 -> paused)
        stage1.security_halt.marker_present when runtime\SECURITY-HALT.flag exists
        stage2.ch1  = standing GO by RULE 9/33 (RULE 11 English-only) BUT
                      state "standing_go_code_blocked" — replacing the static
                      publish_authorized=false needs the reviewed bootstrap lane
        stage2.ch2 / instagram / facebook = OWNER-FINAL-GO-<PILLAR>.flag detection,
                      report-only — no uploader is wired, a flag never publishes
        owner_final_go_rule states the 1-tap rule for CH2/IG/FB out loud

  5. Shipped without __pycache__ (.pyc files from the build host are gone).

CARRIED FORWARD FROM v11.3 / v11.4 / v11.5 (all still active)
  - All 8 .cmd files are CRLF (cmd.exe mis-parsed LF-only files).
  - The readiness-ledger write survives OSError from an external drive.
  - Heartbeat write failures print HEARTBEAT_WRITE_FAILED instead of vanishing.
  - The Drive telemetry mirror auto-detects the sync folder (registry, %USERPROFILE%,
    G:/H:/I:... "My Drive") and copies heartbeat + ledger + nightly-status every 60s —
    even when the kit is unzipped on D:\. Override with 8-MIRROR-RUNTIME-TO-DRIVE.cmd "G:\My Drive\..."
  - Startup preflight for both runtime sinks; kit_version.py prints staleness at boot.
  - v11.5 VERSION.json manifest + stale detection (a kit cannot certify itself).

HISTORICAL TWO-STAGE SNAPSHOT — REFERENCE ONLY, NOT A LIVE STATUS
  STAGE 1 — PREP DESIGN AT THE TIME (current uptime not established).
    The worker's queue_advance_plan() evaluates all 6 CH1 slots against 7 clearances
    (asset present, hash matches, English-only, no dubbing, backup title, thumbnail,
    publish date not passed) and reports how many are ready. In v11.5 it was 3 of 6.

    NOT BUILT YET, and this kit does not pretend otherwise:
      3-Hour CTR Auto-Rescue Doctor (Thumbnail A/B, velocity boosters),
      3-Word -> 10x pillar package generator,
      IG/FB god-tier prep (1080x1920 masters, hashtag sets, funnel),
      EXIF/owner-leak scrubber, false-strike counter-proof receipts,
      CA tax-reserve ledger for IG/FB.
    Those are real features, not switches. RULE 16/17/18/19 describe them as intended
    capability; building them is weeks of work, not a config flag.

  STAGE 2 — HISTORICAL E4 PROPOSAL, NOT CURRENT AUTHORITY.
    The earlier standing-GO reading of RULE 9 / RULE 33 is superseded by
    the current FILE 04 HOLD. These were the noted code locks at the time:
      - scripts\ch1_launch_schedule_gate.py hard-asserts publish_authorized is False,
      - its 10 red-team attacks include escalate_publish_authorized,
      - config\ch1-youtube-launch-schedule.json pins it false,
      - worker.py raises ch1_publish_lock_breached on true,
      - tests\test_ch1_launch_schedule_gate.py asserts all of it,
      - and this v11.23 kit package contains NO videos.insert uploader (the separate repository-root main.py has a guarded resumable upload path; its presence is not proof of use).
    FILE 04, Section E4: replacing that with a gate-derived + owner_final_go_lock
    model is a CONTROL change that needs the reviewed bootstrap identity
    (BOOTSTRAP_PR / BOOTSTRAP_BRANCH in scripts\scoped_pr_validation.py), not a normal
    scoped PR. Each attempt from a normal PR fails with
    "changed path outside scoped inputs". A normal PR may not even add kit-build\.

    CH2 / Instagram / Facebook standby GO flags were detected for reports
    only, not used as authorization. The separate repository-root guarded
    resumable uploader is not evidence of live consent or unattended operation.

  HISTORICAL BOOTSTRAP PROPOSAL — NO OWNER ACTION REQUESTED:
    The old proposal referenced PR #86/#87 and a gate change. Do not reuse
    that authorization or equate green QA with Owner consent. A PR merge alone
    cannot authorize publishing. Do not hand-edit the static flag.

  STOP / PAUSE.flag holds the whole owned group, including the mirror and
  scheduler. Security halt, rollback request and pending update/restart
  markers also hold startup. A re-launch never clears them. Ctrl+C stops the
  current owner; existing tasks may retry, so use STOP or PAUSE to stay stopped.

CURRENT WINDOWS OWNERSHIP (source behavior; not native or provider proof)
  The existing manual Start and both existing task names enter the same
  supervisor in the foreground. A Windows-wide V1 mutex is acquired before
  boot, writes or spawn. Normal starts do not re-register tasks, migrate files
  or create/repair any alias. Only an already reviewed canonical directory or
  its exact existing legacy junction is accepted. Windows 10+ and a working
  user-level Python install are required. The explicit existing task installer
  uses IgnoreNew and does not run either task. No extra service or PM2 setup.

  Use a reviewed ZIP built with tools/build_laptop_kit.py, not the raw source
  directory. The builder overlays the canonical worker at both shipped paths.
  If either worker is missing or differs from the packaged digest, startup
  holds before import; the older source snapshots are not fallback launchers.

  There is one worker and at most one process for each existing sidecar role.
  The kernel assigns each new role to its own kill-on-close Job before code
  runs. The supervisor drains that Job before replacement; a worker exit or
  lost progress drains the whole generation first. Backoff is monotonic. A
  stale proof can signal lost progress; it never identifies a process to kill.
  A foreign listener or a recognized legacy Python command holds startup,
  even when an old heartbeat looks good. That read-only check covers exact
  known install paths, not every launcher, path or PM2 app on the laptop.

  During an approved cutover, verify and quiesce old tasks and loops locally
  (including any older launcher or independently managed PM2 entry). Don't
  close or kill an unidentified process. Only the new owner's Job members
  can be stopped by this kit. A pre-ownership orphan needs separate native
  verification. Neither this repo nor the V1 status receipt can prove that
  native cleanup has happened.

  #6 and #8 are status/preview only. #9 is a hold; it neither applies a
  release nor starts a process. The running updater remains an observer of
  the pinned feed. The updater's old apply and rollback flags hold on every
  OS. Startup and One-Tap preserve pending update, restart and rollback
  markers and leave backups alone. The legacy per-file swap is not restart-safe
  if interrupted. If the kit integrity check finds drift, the current guard
  holds and preserves existing halt markers. It does not run or copy files
  from backups. A reviewed stopped recovery and native rollback rehearsal
  are still required; don't clear a marker just to make startup pass.
  No clock settings change: receipts use UTC (+00:00/Z); display and schedules
  retain IST (Asia/Kolkata, +05:30) where already configured.

VERIFY (read-only; not permission to start the laptop loop)
  python -I -B app\scripts\kit_version.py --kit-root .
  python -I -B app\scripts\core_supervisor.py --once
  certutil -hashfile app\deployment\ch1_ch2_worker\worker.py SHA256

SECURITY
  No .pem, no token, no private key inside this zip. wipe=false,
  trading_finance_access=false, CH1 English-only, Zero-Mix — all unchanged.
  owner-priv.pem belongs only in Cryptomator My-Vault-01.

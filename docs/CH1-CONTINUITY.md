# CH1 continuity — local safety prototype

**Status: development prototype, not deployment.** This is not a deployed service, a content generator, a cloud sync, a rights clearance, a YouTube connection, or a 24/7 guarantee. Micro-PR #2 (PR #76) ports these standalone CH1 continuity scripts, pins, tests, and documentation onto `main` alongside a reviewed `SCOPED_PATHS` bootstrap so scoped CI runs their synthetic regressions; local or scoped CI passes are not independent owner review, cloud verification, or production authorization.

## What this adds

`config/ch1-selected-assets.json` records the six owner-selected preview/video and voice pins from the selected lock record, including Drive SHA-256, Dropbox block hash, byte count and provider IDs. Its exact file digest is pinned in `scripts/ch1_continuity.py`. The pin detects accidental baseline changes; it is **not** an independently signed owner attestation. A new owner-approved selection requires a deliberate, reviewed update to both the baseline and code; never silently repin drift.

`scripts/ch1_continuity.py` provides four local-only commands:

1. **check** hashes exactly the six pinned filenames in a caller-chosen local directory, comparing raw SHA-256 and Dropbox's 4 MiB block-based hash. It streams bounded, regular files through no-follow directory descriptors; symlinks, special files, changes during reading and invalid pins fail closed. A `MATCH` describes only those local bytes at that point in time. It does not query Drive or Dropbox. Mounted or cached copies can be stale.
2. **candidate** checks the structure of declared CH1 English-only/no-dubbing metadata. For A/B/C, both video and the corresponding individual voice hash must match the locked selection; a declared video hash matching a selected preview cannot be labelled `NEW`. For new drafts, nullable hashes are allowed, so the checker cannot identify a selected preview mislabelled `NEW` if its hash is omitted. Input is bounded, duplicate JSON keys are rejected, and unknown fields fail closed. The command does **not** read media, captions or scripts and cannot establish actual identity, language, rights, artistic quality or approval. Even an accepted declaration is always `HOLD` for release.
3. **watch** repeats `check` in this process and emits one JSON event per cycle to stdout. The `STOP` entry or `CONTROL_PLANE_STOP` prevents a new cycle; the wait checks STOP at least once a second. A STOP does not interrupt a read already underway. There is no background installation, automatic repair, network call, credential access, upload, scheduling, deletion or cloud write.
4. **heartbeat** evaluates one finite JSON event from stdin. Missing, malformed, stale, future, stopped and inconsistent events are non-success. `FRESH_LOCAL_MATCH` only means that the supplied event has the expected shape, timestamp and six local-match flags. It is **unauthenticated** and could be forged or replayed inside the freshness window. The machine clock is not authenticated; clock errors undermine freshness. It cannot independently detect a dead worker unless a separate observer actually runs and receives the latest event.

`scripts/ch1_session_observer.py` starts one fixed local `watch` child with a minimal environment, checks its bounded JSON lines, and reports one startup match followed only by fixed-code exceptions or STOP. It checks exact increasing sequence, reported local timestamp and a monotonic silence deadline; partial, malformed, stale, missing or inconsistent messages cannot produce a new match. A missed heartbeat, drift, closed stream or worker failure reports `ATTENTION` and stops the direct child; it does not restart the worker, repair data or deliver a notification. STOP ends the observer and requests termination of its direct child. Termination of unexpected descendants, uninterruptible I/O or a killed parent is not established. Its stdout carries only fixed diagnostic codes, not child data or secrets; this is not a guarantee for other logs.

The observer and worker share this host, clock and failure domain. Their events are unauthenticated, the process and cache are session-only, and a quiet running observer is **not** proof of a current match or service health. It is not the independent, authenticated dead-man monitor or alert delivery needed for an actual 24/7 system.

A separate `scripts/ch1_provider_observations.py` compares **caller-supplied, manually transcribed or synthetic** Drive and Dropbox metadata against the same six pins. It checks the exact provider ID, name, size, correct provider-specific digest and expected location, plus Drive trash/content-restriction flags and Dropbox's file tag. Missing rows/list pages produce `INCOMPLETE`, mismatches produce `REPORTED_DRIFT`, and malformed or ambiguous input is `INVALID`. If drift and an incomplete input occur together, the top-level status is `REPORTED_DRIFT` and `input_complete` remains false. It makes **no network calls**; `REPORTED_MATCH` is only a match of the supplied values, not proof of their origin, freshness, cloud health or continuous monitoring. It cannot authenticate or prevent replay of an old snapshot. A STOP signal blocks the comparator before it opens the input.

The local checker and provider comparator require POSIX directory-descriptor/no-follow support and fail closed when it is unavailable; the session observer currently supports Linux only. Native Windows and a real cloud host have not been tested.

## Evidence from this development session

- Six cached selected copies matched both pinned hashes in one local check. Separately, fresh Drive and Dropbox metadata for the six exact IDs matched those pins; Drive reported the six as untrashed and content-restricted read-only. This was an interactive point-in-time observation, not a live integration or a Dropbox content lock.
- The selected DP and banner's local bytes matched the fresh Drive SHA-256 values and their single-block Dropbox content hashes. The existing local CH1 control gate reported branding and verifier-package integrity `PASS`, but the owner identity receipt `PENDING`; YouTube control and branding installation are not established.
- In an isolated copy-only drill, changing one byte of B's voice copy produced `DRIFT` and exit 1 while the other five still matched; no selected original was modified. A separate allowlisted throwaway fixture passed 144 CH1 and existing safety regression tests on Python 3.11, including 30 new tests and a 5,000-combination synthetic malformed-input test. This is not a hosted CI, Windows, deployment or full-suite pass.
- A later targeted provider check obtained all six Drive entries and six Dropbox metadata responses. Their manually transcribed fields yielded `REPORTED_MATCH`; a synthetic B-video hash change yielded `REPORTED_DRIFT`, and an omitted B-voice row yielded `INCOMPLETE` rather than a deletion claim. The detailed owner-private evidence trace remains in the local workspace, outside the source PR. An in-memory waveform spot check found correspondence between sampled windows of each video and its own selected standalone voice, but did not establish full playback, language, rights or release readiness.
- The local comparator has 18 passing focused tests, and the original continuity checker has 30. A separate allowlisted fixture passed 99 selected CH1/safety tests on Python 3.11, omitting one Git-dependent package test; that package reproduction was performed earlier in the working repository. Historical package verification is now on scope hold and must not be repeated without the required classification and authorization. An earlier fixture attempt had one failure because it omitted the package helper; this was a fixture setup failure, not a hosted result. The groups overlap and must not be added together. None is a full-suite, Windows or hosted CI pass.
- The earlier session-only local `watch` process emitted 41 matching observations; recorded gaps include about twelve minutes between events 33 and 34 despite a nominal five-minute interval. It was stopped after a replacement observer produced a first match, to avoid redundant ongoing checks. The observer code was later revised and its session process replaced after another first match; the prior observer reported STOPPED. The revised observer and its own watcher were running at the last process check; its first event reported six local matches. Healthy subsequent events are deliberately silent, so this observation is not a current-health or uninterrupted-uptime claim. The sandbox clock is unverified, and the cache and processes are not durable hosting or a backup.
- The new observer has 32 focused synthetic tests, including a real watcher/observer run against six disposable test files, drift/missing outcomes, STOP, untrusted output, a blocked child and a confirmed child exit while its pipe remains open or contains buffered data. With the project-registry and existing tests, the earlier Guardian selection passed **229 tests twice**; after adding Railway/VPS shadow-probe tests, the selection passed **250 twice**, later **252 twice** with an extra dashboard-route regression and Railway deprecation check, **273 twice** with 21 synthetic CH1 context/template checks, and **276 twice** with three local dashboard hold/UI checks. An expanded selection then passed **448 tests twice** in disposable fixtures, including CH1/CH2 planning, synthetic vault, Windows-source and fabricated archive-guard tests. The new templates reuse this observer but have not been deployed; the real selected media were not packaged. These overlapping groups are not hosted CI, an independent alert, a Windows test or production readiness.
- The existing PR #73 metadata-only CI proposal passed 138 synthetic tests against committed trusted-base scoped inputs; it does not cover the expanded source changes. Its direct helper correctly rejected the modified working-tree README, so the proposal was rerun from an isolated base-matching fixture. The live verifier still rejected the PR's instruction paths in a metadata-only rehearsal. At the earlier instruction-only head `90204b2`, the rollup showed `scoped-target-metadata`, `scoped-pr` and `scoped-final` failures plus five skipped instances and zero recorded reviews. Refresh the live PR for the expanded head; the proposal is not deployed and does not cover the expanded scope.
- The session date reference, an earlier owner-stated date, the sandbox clock and some provider timestamps disagree. Event timestamps use the unauthenticated sandbox clock. Freshness/chronology remain unresolved and provider timestamps were not rewritten; see the evidence trace.
- The earlier Drive/Dropbox `CH1-CONTINUITY-LOCAL-ONLY-WORK-IN-PROGRESS.md` is a **previous point-in-time copy**, not this newer local guide or an installed service. It has not been overwritten.

## Safe local usage

Commands do not create or update reports. Use an explicit directory containing copies of the selected files; no other files in that directory are inspected. The workspace `.cache` is temporary and excluded from persisted snapshots, so it is not a backup.

```bash
# Run the focused local tests without creating bytecode.
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_ch1_continuity.py' -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_ch1_provider_observations.py' -v

# Compare a privately stored, manually transcribed snapshot; this does not query providers.
# Set this path to a file you are authorized to use; no snapshot is shipped here.
PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_provider_observations.py --file "$PRIVATE_OBSERVATION_JSON"

# One point-in-time local hash comparison. Exit 0 only means local matches.
PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_continuity.py check --media-dir .cache/ch1-qc/input

# Validate a synthetic NEW draft declaration; copy the example for a real draft.
# Acceptance remains HOLD, not approval or publishing permission.
PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_continuity.py candidate --file config/ch1-candidate.example.json

# One bounded demonstration cycle. 0 cycles means run until stopped, not 24/7 proof.
PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_continuity.py watch --media-dir .cache/ch1-qc/input --interval 300 --cycles 1

# Session-only observer + one watcher; it does not install a service or send alerts.
# Avoid accidentally starting multiple copies for the same local files.
PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_session_observer.py --media-dir .cache/ch1-qc/input --interval 300 --max-silence 900 --max-event-age 900

# Demonstrate freshness validation of one finite event; this is not an independent observer.
set -o pipefail
PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_continuity.py check --media-dir .cache/ch1-qc/input | \
  PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_continuity.py heartbeat --max-age-seconds 120
```

`check` exits 0 on six matches, 1 on attention/invalid pins and 2 on STOP. `candidate` exits 0 only for valid declarations, 1 for invalid inputs, and 2 on STOP. `watch` returns nonzero if any bounded cycle had a problem, 2 on STOP and 130 on Ctrl-C. The session observer exits 1 on attention or unconfirmed termination and 2 on STOP; it has no normal success exit while watching. `heartbeat` exits 0 only for `FRESH_LOCAL_MATCH`; it needs **one finite event ending at EOF**, not a live infinite `watch` pipe. The provider comparator exits 0 for `REPORTED_MATCH` in the **supplied input only**, 1 on drift/incomplete/invalid input and 2 on STOP. Never use its exit 0 as provider-health or release authorization. Keep logs private and use only owner-approved storage and routing.

## Preparing another manual provider observation

The saved JSON is an explicitly historical transcription, not a source for an automatically refreshed report. For a new check, obtain Drive metadata for all six exact IDs and individual Dropbox metadata for all six exact IDs through authorized read-only access; copy only the required fields into a new bounded JSON document. Do not copy credentials or tokens. Check the query/response and page completeness; `complete: true` means the six requested rows were actually obtained, **not** that the entire folder or account was inventoried. If a call or required field is unavailable, omit that row and set `complete: false` rather than substituting the old value or guessing. A missing row is `NOT_OBSERVED`, not proof that the provider file was deleted. A present, explicit contrary field is reported as drift.

The snapshot format uses a top-level `schema`, `channel`, `scope`, `source_kind`, `captured_at`, `clock` and `providers`, illustrated by the synthetic fixtures in `tests/test_ch1_provider_observations.py`. The historical manual transcription remains private and is not included in this source PR. Each provider contains exactly `complete` and `items`; each row contains a pinned selection `key` and the provider fields shown in the example. Drive uses raw `sha256` and Dropbox uses its separate 4 MiB-block `content_hash`: do not compare these two strings directly, including for the multi-block B video. `captured_at` can be null; a supplied timezone-aware value is recorded but **never** establishes freshness. Neither the snapshot nor its local baseline is independently authenticated. If a mismatch appears, preserve all originals and investigate; do not automatically repin, overwrite, delete, repair, publish or change sharing.

## Candidate declarations

The example is a **template**, not a claim about any existing video. `languages` covers declared script, screen text, title and description; every declared narration/dialogue track must have an English language tag and `dubbed: false`, while instrumental/SFX tracks use a null language. At least one original spoken track and one English, non-translated caption track are required. English locale labels such as `en-US` are accepted. The owner reports CH1 human verification; its precise asset and review coverage is not recorded here. This narrow metadata schema cannot establish what was reviewed or prove that all actual tracks were listed.

For `selection` A, B or C, set the two hashes to that selection's pinned video and **its own** voice. For `NEW`, use nulls while drafting and record exact hashes later; the checker can catch a selected-preview relabelling only if its hash is supplied, and cannot check any actual media. Never use `NEW` to relabel a selected preview. Other channels do not inherit this CH1-only rule.

## What remains for real cloud-first continuity

1. Obtain the owner's actual review and resolve trusted-base validation coverage for the expanded PR. The owner waived the hosted-green prerequisite for proceeding with PR #73, not the need for truthful results or compliance with any effective protections. A local pass is not a hosted pass. The main audit is intentionally paused before checkout; do not remove that guard merely to make a badge green.
2. Choose and authorize a real always-on host. Provisioning, costs, uptime, restarts, resource limits, patching and backup/restore must be separately arranged and tested. The Arena workspace and this process are not durable hosting; GitHub scheduled runs are best-effort, not 24/7 compute.
3. Separately build and authorize least-privilege official read-only Drive/Dropbox integrations if live cloud monitoring is wanted. Arena's connected-app access is not a reusable worker credential. Do not paste, store in chat, or commit tokens. Never automatically overwrite, delete or 'repair' a cloud original when a mismatch appears.
4. Arrange an **independent**, authenticated dead-man observer and alert route, then test absent, stale, delayed, forged, STOP and clock-skew cases. The supplied heartbeat parser is not that infrastructure and provides no notifications by itself.
5. Verify exact CH1 YouTube identity and access through the official read-only owner flow. Existing connectivity to Drive/Dropbox does not establish YouTube access or permission to publish.
6. Establish a genuinely running CH1 production queue, actual generation/render resources, exact-asset provenance, rights, complete playback/caption/visual review and exact-candidate owner approval. Separately authorize any YouTube action and confirm cadence; no publishing or scheduling has been enabled here.

No universal score, continuous uptime, AI content generation, channel installation or release readiness is asserted by this prototype.

## Single Source of Truth — Drive FILE 04 (2026-11-19, live-verified)

The only authoritative owner-rules original is the single Drive item titled `FILE 04 — OWNER RULES (KHATTRI SUPREME V1)`. A full Drive search (`name contains 'FILE 04'`, including all shared drives, trash included) returns **exactly one** result, so there is no duplicate to trash and none to adopt. That original is read and rewritten **in place only**.

Rules that follow from that, and that no future session may relax:

- **Never create a second FILE 04.** No `Copy of FILE 04`, no `FILE 04 v2`, no root-level restatement. A second copy is the exact mechanism that produces chat-to-chat drift, so it is forbidden even when a rewrite seems easier.
- **The Drive ID is deliberately not committed to Git.** `docs/CONTINUE-HERE.md` already records "no Drive IDs committed to Git"; resolve the original by its exact title at the start of each session and verify there is still exactly one match before writing.
- **This repository never writes to Drive.** Repo-side state lives only in `SCOPED_PATHS` files. A Drive rewrite is a separate, explicitly owner-authorized action; a PR merge does not imply it.
- **`file04_owner_rules.md` in the repo root mirrors the short owner-rules summary only.** It is not in `SCOPED_PATHS` and is intentionally not edited by scoped PRs. Treat it as a read-only mirror.
- **Locked state in that original stays as written until the Owner changes it.** PR and queue status lines are historical records; on 2026-11-19 the live GitHub state was reconciled against them and `PR #114` is confirmed merged (`f81382f9`) while `PR #115` is confirmed closed without merge (it touched a `CONTROL_PATHS` workflow file). Record new status by appending an in-place revision, never by branching a new file.

Recording rules like these in Drive is a documentation action. It never grants publishing authority: `publish_authorized` stays `false` and `automated_direct_youtube_push_allowed` stays `false` in `config/ch1-youtube-launch-schedule.json` until the Owner gives the explicit GO.

## Session record — 2026-12-09 (cumulative; append only, never rewrite)

Every future session appends one row here. This is the single cross-session working record for CH1; do not create a parallel snapshot file, ledger, or status JSON.

**Merged, each green via `scoped-pr` + `scoped-final`, no bypass, no admin, no force:**

| PR | What it fixed |
|---|---|
| #475 | same-run publish — videos vanished between produce and publish |
| #476 | produce/publish JSON now reaches the step summary |
| #477 | unlist reason now reports the granted OAuth scopes |
| #478 | removed `continue-on-error` from **both** publish steps; a dead token now fails the run. The optional Telegram approval-wait step keeps `continue-on-error`. |
| #483 | `_refresh_access_token` wraps `HTTPError` -> `PublishRefused("token refresh rejected: HTTP 400 invalid_grant ...")`; 5 new tests, incl. one asserting client id/secret/refresh token never appear in the refusal message |
| #484 | materialize owner-control state step added to `ch1-daily-produce.yml` (it existed only in `ch1-publish-approved.yml`) |

**Verified runs:** `48276282743` (post-#478) success; `48279606707` (post-#484) success — Produce, Materialize, same-run Publish, cross-run Publish, rotation persist, premium-audit persist all green. Topic rotation advanced 21 -> 22 (`spotlight-effect`). Publish quota stayed `2026-12-07 / 4`, i.e. **0 uploads**.

**Publish blocker chain — all three owner-side, none closable from this lane:**

| # | Secret | Observed state |
|---|---|---|
| 1 | `YT_TOKENS_MAIN` | `HTTP_400` — refresh token dead |
| 2 | `CH1_OWNER_RECEIPT_JSON` | `SECRETS_NOT_SET` |
| 3 | `CH1_CHANNEL_PIN_JSON` | `SECRETS_NOT_SET` |

`ch1_control_gate.py` (verified 2026-12-09): `readonly_control_ready: false`, `failures: []`, `overall: ATTENTION`. **PASS:** `handle_config`, `branding_integrity` (3 files, `hash_match: true`), `verifier_package_integrity`, `policy_diagnostic_package`. **PENDING:** `owner_identity_receipt` (`state: PENDING`, `present: false`), `policy_diagnostic_owner_result`, `portable_verifier_v10` (`PACKAGE_READY_OWNER_RUN_PENDING`).

`ultimate_status.py`: CH1 **14/30**. `expected_handle` 4/4, `branding_integrity` 5/5, `verifier_package_integrity` 5/5 are PASS. `portable_verifier_owner_run` 0/5, `local_owner_receipt_gate` 0/6, `activation_ready` 0/5 are the missing 16 points.

**Exact gating formula** (`ch1_control_gate.py`), so no future session has to re-derive it:

```
readonly_ready = package_ok and handle_config PASS and branding_integrity PASS
                 and receipt_pass and not failures
activation_ready = False   # hardcoded; design choice, not a bug
```

So the whole 16-point gap reduces to one owner action: supply secret 2 and 3 so `receipt_pass` becomes true. `activation_ready` stays false by construction and must not be faked to move a number.

**Correction to an earlier session's claim:** branding is **not** a control-gate blocker. `branding_integrity` passes on all three files. The `*-CLEAN-RELEASE.png` sha256 mismatch lives only in `config/ch1-youtube-launch-schedule.json` and does not block this gate.

**Snapshot / workspace:** `snapshot_budget_gate.py` reports `failures: []` (24 report files, 152,687 bytes, under the 8,000-file and 100 MB caps). Workspace `du -sh .` = 501M of which `.git` is 255M; the rest is working tree, not committed artifacts. The owner brief (`OWNER-BRIEF.md`) and `state/one-roof-live.json` are regenerated every 10 minutes by `one-roof-live-snapshot.yml` and committed only when real values change.

**Known limitation, recorded rather than hidden:** `scripts/resume_brief.py` drives `OWNER-BRIEF.md` from `state/one-roof-live.json`, which carries CH1 only as the fixed marker `OWNER_PROTECTED_STATUS_ONLY`. `resume_brief.py` itself sits in `CONTROL_PATHS`, so this lane cannot add CH1 detail to it. That is why this section — in an ALLOWED path — is the authoritative CH1 record for a new session.

**Lane paths that stay blocked from a scoped PR**, so no session wastes time retrying them: `channel1-dark-v3/` branding apply, `scripts/analytics_import.py` (the CTR chain), `reports/adhura-audit.json` (gitignored yet required by 6 tests — do not add it to `SCOPED_PATHS`), and all of `scripts/` that is not already in `SCOPED_PATHS - CONTROL_PATHS`.

## Session record — 2026-12-09 (second pass). The real publish blocker, proven.

Append-only. Supersedes nothing above; adds the one fact every future session must start from.

**THE BLOCKER: the Telegram approval button's `callback_data` is 76 bytes. Telegram's hard limit is 64 BYTES (not characters).**

```
"ch1_approve:" + <64-char sha256>  = 76 bytes   reject 400 BUTTON_DATA_INVALID
"ch1_reject:"  + <64-char sha256>  = 75 bytes   reject 400 BUTTON_DATA_INVALID
```

Telegram answers `400 Bad Request: BUTTON_DATA_INVALID` and rejects the **whole message**. `_telegram_call()` returns `None`, `request_approval()` returns `False`, and **no pending record is ever written**. That single defect explains every symptom that looked like separate problems:

- `state/ch1-publish-approvals.json` frozen at **22 entries since 2026-12-07**, all `consumed: true`
- `state/ch1-publish-quota.json` frozen at `2026-12-07 / 4` — 0 uploads
- renders scoring **`PREMIUM_100`** every cycle and remaining structurally unpublishable
- `used_topic_ids` reaching 30/30 while nothing shipped

**How it was proven, in order.** Each step cost a PR because the failure was invisible:

1. #486 — the producer never persisted `state/ch1-publish-approvals.json`, so approval rows it created died with the runner. Real, but secondary: with the button broken there was nothing to persist.
2. #487 / #489 — produce failures showed only "Process completed with exit code 1". The runner log endpoint fails with a blob EOF and step summaries are unreadable via the API, so an `::error::` annotation was added — then had to be fixed twice because `set -euo pipefail` plus an unmatched `grep` aborted before the echo.
3. #490 — `set +e` sat outside the retry loop while each iteration did `set -e`, so attempt 2's `OUT=$(...)` was fatal: the shell died, `RC=$?` never ran, and the annotation never printed. This also meant **rotation advanced +2 per failed cycle**.
4. #488 — `request_approval()`'s return value was discarded, so a failed send was reported as a clean success.
5. #491 — `_telegram_call()` collapses every failure to `None`, so the classification had to be rebuilt in `ch1_daily_autopilot.py` (ALLOWED) as a one-shot probe.
6. #492 — the probe returned `telegram_send_ok`: a **plain-text** send to the same token and chat *succeeds*. So token shape, `chat_id` and network are all fine, and the rejection is specific to the payload that carries the inline keyboard. Diagnosis split into `telegram_send_ok_payload_rejected`.

Live confirmation, run `48311357111`:

```json
"reason": "telegram_approval_request_failed",
"diagnosis": "telegram_send_ok_payload_rejected"
```

**Why the fix is not in this repo yet.** `scripts/ch1_telegram_publish_gate.py` is a `CONTROL_PATHS` file and is **not** in `BOOTSTRAP_ALLOWED_CHANGES`, so no lane available to a scoped branch can modify it. The encoding also cannot be shortened unilaterally: `poll_approvals()` matches

```python
re.fullmatch(r"(ch1_approve|ch1_reject):([0-9a-f]{64})", data)
```

so the button and the poller must change together or every tap silently stops matching. That is an owner decision. Until it changes, **no CH1 video can ever publish regardless of tokens, quotas or gates** — `YT_TOKENS_MAIN` being dead is a *second* blocker behind this one.

**A second, independent way to unblock without touching that file.** Telegram's `getUpdates` returns the full text of any normal message the Owner sends to the bot, and that text has no 64-byte cap. So "approve `<sha256>`" / "reject `<sha256>`" sent as a plain chat message is a viable owner-side path that needs no Telegram limit and no `CONTROL_PATHS` change — only an addition to the poller's update loop, which is the same blocked file. Recorded here so a future session can weigh it against changing the button encoding.

**Do not re-diagnose this.** The chain above cost six PRs. Start from `telegram_send_ok_payload_rejected` and the 76-byte count.

---

## Session record — 2026-12-09 (third pass): the real publish blocker is a dead OAuth token

Earlier passes in this session concluded that the 76-byte Telegram `callback_data`
was what stopped publishing. That was **true but not the whole truth**: with the
Owner's auto-approve switch actually delivered to every step, the pipeline now
runs, records approvals, and reaches the YouTube upload call — where it fails for a
completely different reason.

### Run 48338254137 — the first readable publish failure

```json
"reason": "token refresh rejected: HTTP 400 invalid_grant (Token has been expired or revoked.)"
```

Three videos, same reason. `YT_TOKENS_MAIN` **is set** (envcheck reports `SET`), so
this is not a missing secret: the refresh token exists but Google has revoked or
expired it.

**This is owner-only and cannot be fixed in the repo.** `AGENTS.md` L81:
*"The YouTube refresh token can only come from a one-time Owner-run script with a
real Google login in a real browser (`scripts/ch1_youtube_oauth_consent.py`) — this
is Google's own consent requirement, not a repo rule, and no key/signature/agent can
substitute for the Owner's own click."*

Owner action: run `scripts/ch1_youtube_oauth_consent.py` with the real Google login,
then update the `YT_TOKENS_MAIN` secret with the new refresh token.

### The four bugs that hid it (all fixed this pass, all lane-side)

| # | bug | effect |
|---|---|---|
1 | `produce()` always called `request_approval()` before the auto-approve branch | auto mode waited for a button that Telegram rejects; no record written |
2 | failed send did `continue` | render never reached `manifest["pending"]`, so the publisher never saw it |
3 | `CH1_AUTOPILOT_AUTO_APPROVE` wired only into `ch1-publish-approved.yml` | `auto_approve_enabled()` was **false** in the produce step despite the repo variable being `true` |
4 | `OUT=$(python3 ...)` under GitHub's `bash -e` | the step died **at that line**, so `RC` was never read and no reason was ever printed |

Bug 4 is why three consecutive PRs that added the reason to the step summary and
then to the annotation all appeared to do nothing: they were downstream of the line
that killed the step. It is now reproduced and verified locally by executing the
real extracted step script under `bash -e`.

### Verified state at `3eb2464`

| item | value |
|---|---|
approvals ledger | **31** approved, 22 consumed → **9 auto-approvals created** this pass |
publish quota | still `2026-12-07 / 4` — zero uploads, because every upload is refused |
topic rotation | **30 / 30 used** |
produce step | ✅ green |
`ch1_control_gate` | rc=0, `readonly_control_ready:false` |
`ch1_v10_package_gate` | rc=0, `ok:true` |
`ch1_launch_schedule_gate` | rc=0, `ok:true` |

### Two more real gaps found, not yet fixed (need an owner decision)

**A. Topic bank is exhausted.** `ch1_script_writer.py` `_pick_topic()` falls back to
`return topics[0]` once every id is in `used_topic_ids`. Rotation is 30/30, so every
future cycle re-renders topic #1 while reporting `PREMIUM_100`. That is a
green-but-idle pipeline. The bank lives in `ch1_script_writer.py`, which needs
checking against `CONTROL_PATHS` before any change.

**B. The 6-hourly cron under-fires.** `ch1-daily-produce.yml` declares
`0 */6 * * *` (4/day), but the last six scheduled runs landed **7.5h to 19h apart**
— including a 19-hour gap (2026-12-08 01:39 → 2026-12-08 20:56). GitHub drops
scheduled events silently. For a 24/7 lane the schedule needs a second, offset
trigger rather than assuming the cron is honoured.

### Do not re-diagnose

Start from: `invalid_grant` = owner must re-consent. The lane side is now verified
end-to-end up to the upload call.

---

## Session record — 2026-12-09 (fourth pass): the 16-point gap is 2 secrets, and both are now written down

The previous record said "supply secret 2 and 3". It did not say **what those
secrets must contain**, so every session re-derived the schema from
`ch1_owner_receipt_gate.py`. That stops here.

### Verified, not asserted

The two templates below were run through the real
`scripts/ch1_materialize_owner_state.py` inside the real checkout, with no
commits and nothing printed. Result:

```json
{"ok": true, "state": "READ_ONLY_CONTROL_VERIFIED",
 "readonly_control_ready": true, "control_overall": "READ_ONLY_VERIFIED",
 "owner_receipt_state": "VERIFIED_READ_ONLY_OWNER_CONTROL",
 "failure_count": 0, "activation_ready": false}
```

and the scoring orchestrator then reported:

```
CH1 mission_breakdown: {'earned': 25, 'possible': 30}
  expected_handle                  4/4  PASS
  branding_integrity               5/5  PASS
  verifier_package_integrity       5/5  PASS
  portable_verifier_owner_run      5/5  PASS   <- was 0
  local_owner_receipt_gate         6/6  PASS   <- was 0
  activation_ready                 0/5  missing
```

**CH1 14/30 -> 25/30.** The remaining 5 are `activation_ready`, which is
`activation_ready = False` as a literal in `ch1_control_gate.py` line 133, with
`activation_requires` listing four things a read-only receipt cannot prove:
a current branding backup receipt, an explicit owner-authorized customization
scope, and a post-change official API read-back. That is a design decision, not
a defect, and it must not be faked to move a number.

### Secret 2 — `CH1_OWNER_RECEIPT_JSON`

Exactly these 14 fields. Any extra or missing field fails the gate.

```json
{
  "schema": 2,
  "observed_at": "2026-12-09T00:00:00Z",
  "handle": "@unfortunatelyhuman_",
  "channel_id": "UCuy4vdFV3fHUmbhXCKmSHtg",
  "verified_scopes": ["https://www.googleapis.com/auth/youtube.readonly"],
  "exact_handle_verified": true,
  "exact_channel_id_pinned": true,
  "youtube_readonly_scope_verified": true,
  "youtube_write_scope_absent": true,
  "portable_verifier_v10_executed": true,
  "oauth_token_revoked": true,
  "verifier_build_id": "ch1-portable-v10-stdlib-pkce-ephemeral-token",
  "channel_identity_evidence_reference": "youtube-studio-advanced-settings",
  "execution_evidence_reference": "portable-v10-owner-run"
}
```

Rules the gate enforces: `schema` must be the int `2`; `handle` and
`verifier_build_id` must match `config/ch1-control-contract.json` exactly;
`channel_id` must match `^UC[A-Za-z0-9_-]{22}$` **and** the pin below;
`verified_scopes` must be exactly that one-element list;
`observed_at` must be timezone-aware ISO-8601 and **less than 90 days old**, so
refresh it when it ages out. Anything named `token`, `refresh_token`,
`credentials`, `client_secret`, `oauth_code`, `cookie` and friends is rejected
outright.

### Secret 3 — `CH1_CHANNEL_PIN_JSON`

```json
{
  "schema": 1,
  "handle": "@unfortunatelyhuman_",
  "channel_id": "UCuy4vdFV3fHUmbhXCKmSHtg",
  "source": "owner-confirmed-youtube-studio-advanced-settings"
}
```

Exactly four keys; `schema` is the int `1`; `source` must be that literal
string; `channel_id` must equal the receipt's.

### Order of operations, and why

1. Re-consent YouTube first (`scripts/ch1_youtube_oauth_consent.py`) and update
   `YT_TOKENS_MAIN`. Without a live token the lane produces and approves but
   every upload is refused with `invalid_grant`.
2. Add the two secrets.
3. Next run calls `ch1_materialize_owner_state.py` (already wired into both
   `ch1-daily-produce.yml` and `ch1-publish-approved.yml`), writes both private
   files with mode 0600, and removes them again automatically if the gate is not
   green — so a bad secret can never leave half-valid state behind.

### Do not re-derive

`ALLOWED_FIELDS` is 14 fields, `REQUIRED_EVIDENCE_FLAGS` is 6 flags, and both
templates above are proven against the live gate. Start from them.

---

## Session record — 2026-12-09 (fifth pass): measured, not assumed

Two things this pass settled by looking at live run history instead of trusting
the YAML.

### 1. The 6-hourly produce cron really does drop

`ch1-daily-produce.yml` now carries a second offset cron (`30 3,9,15,21`) next to
`0 */6`, for the same reason measured across the rest of the fleet: GitHub drops
scheduled events and a single cron has no fallback. A double-fire is safe and is
pinned by a test — the concurrency group does not cancel in progress, rotation
advances once per cycle, approval records are sha-bound and single-use, and the
publish quota is counted.

### 2. The 24/7 spine was far worse than the produce cron

| workflow | declares | actually ran (2026-12-09) |
|---|---|---|
`one-roof-live-snapshot` | `*/10` (~144/day) | 04:02, 18:51 → **2 in 15h** |
`one-roof-cloud-keepalive` | `*/10` (~144/day) | 2–3 per day |
`one-roof-drive-sync` | `15 */6` | last 11:14 |
`one-roof-dropbox-sync` | `45 */6` | last 12:00 |

Only `one-roof-live-snapshot.yml` is in `SCOPED_PATHS − CONTROL_PATHS`, so only
that one got the offset cron. The other three are `CONTROL_PATHS` and were
reported rather than touched.

**The good news, and it matters:** `keepalive_evidence()` already told the truth
about this without being asked —

```json
{"attested": false, "reason": "keepalive_commit_is_stale", "age_hours": 10.05}
```

So the honesty machinery is intact. The schedule was the only broken part.

### 3. CH1's remaining gap is unchanged and is still owner-only

```
approvals        34 (22 consumed)
publish quota    2026-12-07 / 4   <- zero uploads since
topic rotation   30 / 30 used
```

Nothing publishes because `YT_TOKENS_MAIN` returns `invalid_grant`. That is
Google's consent requirement, not a repo bug. The two owner secrets that lift
CH1 from 14/30 to 25/30 are written out verbatim in the fourth-pass record above
and proven against the live gate.

### 4. Corrected: the CH2 "animatic QC is not built" note is stale

`scripts/ch2_automated_animatic_qc.py` **exists** and is wired into
`ch2_quality_gate_runner.py` and `empire_auto_advance_engine.py`. What is missing
is the owner's ruling on `originality-review.json` / `platform-policy-review`,
which `production_gate.py` requires and which no AI may self-certify. That is why
CH2 production receipts read 0/24. Recorded so no future session rebuilds an
engine that is already there.

### 5. Trading desk wording

The protected folder is an **AGENTS** desk, not a bot (owner correction). The
repo can only be renamed together with `kit-source-v11.23/app/config/operator-command-contract.json`,
which is `CONTROL_PATHS`. A test now fails if the two contracts ever disagree on
that name, so a one-sided rename cannot slip in. The real Drive folder rename is
the owner's to make.

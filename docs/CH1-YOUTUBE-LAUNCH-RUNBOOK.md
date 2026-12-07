# CH1 (`@unfortunatelyhuman_`) Live YouTube Setup, Unlist, V3 Thumbnails & Lifetime Guardrail Runbook

> **Current execution: HOLD.** The [one V1 rule reference and identity HOLD](../README.md#khattri-supreme-v1--start-here)
> is separate from runtime authorization. CH1 public Go-Live remains manual;
> CH2, Instagram and Facebook remain prep-only. These are the unchanged code
> locks, not an authorization inferred from a Doc. A verified signature is
> exact-scope evidence, not a substitute for policy, account or host checks.
> FILE 04 v19's older wording is historical; do not treat it as a fallback rulebook.

> **Historical status snapshot (2026-11-20 / PR #161), not current authorization:**
> Sections E4(a)-(c) were reported as implemented and committed slots were reported
> false. Current source contains a guarded network-capable root uploader and the
> CH1 consent gate verifies a signed approval against the previously approved
> Ed25519 public key. The public key itself is not approval or device attestation. Deployment, policy precedence, consent/vault
> contents, laptop state and historical uploads are not established by this
> snapshot. Preserve the old E4 description as history only; do not treat a
> `publish_authorized` flag or old “zero uploads/no consent” wording as proof.

## 1. Lifetime Owner Guardrails (Gate-Derived Fail-Closed)

Enforced by `config/ch1-youtube-launch-schedule.json` and `scripts/ch1_launch_schedule_gate.py`:
- `publish_authorized = false` per committed slot at rest. A verified signature from the approved key is required for exact-slot consent; an arbitrary supplied key cannot prove Owner identity. Actual live consent and vault usability are unknown. Do not infer authorization from a flag or old policy claim.
- `automated_direct_youtube_push_allowed = false`.
- `delete_existing_videos_allowed = false` / `unlist_only_policy = true` (old/mismatched channel videos are **Unlisted only**, never permanently deleted).
- `locked_originals_immutable = true` (locked A CLEAN, B DARK-VOICE-V3, C FIRST-PIC-V3 videos, their 3 voices, and original DP/Banner remain byte-for-byte untouched).
- `english_only_no_dubbing = true` (`en-US`, no dubbing, no translated captions).

## 2. Clean Branding, Drive Cleanup & DP-Matched V3 Thumbnails

1. **Google Drive `01-YouTube-CH1` Cleanup:**
   - 15 old superseded/rejected drafts, old voice samples, and pre-V3 thumbnails archived safely into `99-ARCHIVE-OLD-DRAFTS` (zero permanent deletion).
   - Ready-to-apply ordered shortcuts, 1-Tap Copy Launch Pad (`00-OPEN-IN-BROWSER-CH1-STUDIO-LAUNCH-PAD.html`), and Unlist/Sudhar Guide placed inside `00-APPLY-ON-YOUTUBE-STUDIO-NOW`.
2. **Metadata-Scrubbed Clean Branding Derivatives** (originals untouched):
   - Profile DP (`800x800`): `unfortunately-human-profile-800-CLEAN-RELEASE.png`
   - Channel Banner (`2560x1440`, safe crop `1235x338`): `unfortunately-human-banner-2560x1440-CLEAN-RELEASE.png`
3. **Clean DP-Matched `1280x720` V3 Release Thumbnails** (`< 2 MB`, metadata stripped, uploaded to Drive `01-YouTube-CH1` and shortcutted inside `00-APPLY-ON-YOUTUBE-STUDIO-NOW`):
   - Slot 1 (`S01_A`): `EP01-A-the-quiet-no-V3-THUMBNAIL-1280x720-CLEAN.png`
   - Slot 2 (`S02_B`): `EP01-B-the-pause-V3-THUMBNAIL-1280x720-CLEAN.png`
   - Slot 3 (`S03_C`): `EP01-C-the-exit-V3-THUMBNAIL-1280x720-CLEAN.png`

## 3. Vision, Retention (30–35s) & `'You/Your'` Hook Schedule

- **48-Hour Global Prime-Time Cadence:** `8:30 PM IST` (`15:00 UTC`) inside the `19:30-22:00 IST` (`14:00-16:30 UTC`) crossover window.
- **Psychological Hook Lock:** Every slot's `primary_title` and `backup_title` uses direct-address `'You/Your'` framing without armchair diagnosis or fearbait.
- **30–35s Retention Pacing:** Enforced for new upcoming Shorts (`S04_NEW`, `S05_NEW`, and beyond), while locked previews A (`24.33s`), B V3 (`25.00s`), and C V3 (`22.80s`) stay untouched.
- **Verification command:** `PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_launch_schedule_gate.py --summary-only`

## 4. Honest Execution Boundary & Sovereign Defense Layer

This audit did not test for physical TPM/HSM hardware, authenticate to YouTube Studio/Data API, inspect protected OAuth vault contents, or probe external alert channels. Therefore hardware, live-login, token, and alert-channel presence are **not verified here**; absence of such credentials is not established. No YouTube API/Studio write, branding change, or unlisting was performed by this audit. Source code contains a network-capable uploader, but deployment and execution are unknown. Any channel changes require separately resolved policy/Owner identity and an explicitly authorized, reviewed session; do not treat this runbook paragraph as execution authority.

Implemented local fail-closed defenses (honestly scoped, zero fake hardware or live-push claims):
1. **Hardware Enclave Probe & Native OpenSSL Vault Lock Monitor (`deployment/ch1_ch2_worker/worker.py`):** Probes `/dev/tpm*` honestly (`hardware_enclave_bound = false` in cloud sandboxes), scans root and key subdirectories (`autopilot/`, `config/`, `credentials/`, `deployment/`, `scripts/`, `toonbaazi/`) to block any plaintext OAuth or excluded-pillar (`trading`, `instagram`, `facebook`) token files, and supports `--vault-path <outside-repo-vault>` calling `autopilot.secret_vault.locked_status()` read-only (`0700` dir, `0600` file, `O_NOFOLLOW`, zero passphrase in worker memory, zero secrets exposed).
2. **Offline 3-Tier Adversarial Audit (`scripts/ch1_launch_schedule_gate.py --adversarial-audit --summary-only`):** Runs Tier 1 Generator → Tier 2 Compliance Auditor → Tier 3 Red-Team (10 deterministic exploit/bypass attacks); blocks 10/10 attacks and never auto-modifies repository code (`auto_self_modify_repo = false`).
3. **Local Dead-Man Switch & Pre-Append Tamper-Proof Audit Ledger (`deployment/ch1_ch2_worker/worker.py`):** Halts immediately (`exit 2`) on kill-switches, unauthorized write env hooks (`AUTO_PUBLISH`, `ZERO_TOUCH_YOUTUBE_PUSH`, `YOUTUBE_WRITE_AUTHORIZED`), or any 1-byte tamper detected before appending to `--ledger-path <outside-repo-jsonl>`. Runtime `--vault-path` and `--ledger-path` are strictly blocked from residing inside the Git repository, while `publish_authorized = false` and `zero_touch_youtube_push_enabled = false` remain locked under Owner Khattri's lifetime boundary rule.

### Historical Local Pairing Example — NOT APPROVED TO RUN
This command block is preserved from an earlier proposal, not an instruction for this audit or a claim that a vault exists. Current policy precedence, Owner identity/trust anchor, and local device/vault state are unresolved or unverified. Do not initialize, open, or modify a real vault or passphrase file from this runbook without separate explicit Owner authorization and independent review; no command below was run by this audit.

```bash
# Historical proposal only — not approved for execution in this audit.
# 1. Initialize real OpenSSL AES-256 + HMAC vault outside repo (passphrase file chmod 600, >=16 bytes)
python3 scripts/vault_control.py init --vault "$HOME/.ch1_ch2_vault/vault.enc" --passphrase-file "$HOME/.ch1_ch2_vault/pass.txt"

# 2. Run air-gapped CH1+CH2 readiness monitor verifying real vault lock + hash-chained ledger (zero passphrase in worker)
python3 -I -B deployment/ch1_ch2_worker/worker.py --vault-path "$HOME/.ch1_ch2_vault/vault.enc" --ledger-path "$HOME/.ch1_ch2_vault/audit.jsonl" --summary-only
```

## Platform Schedule Table (as committed, 2026-11-19)

CH1 times are the live values in `config/ch1-youtube-launch-schedule.json` (Global Crossover window, `19:30–22:00 IST` / `14:00–16:30 UTC`). CH2, Instagram and Facebook rows come from the new `cross_platform_staging` block and are **pre-staged only** — they are not scheduled, not authorized, and no scheduler will act on them.

| Channel / platform | Slot | Format | Day offset | IST | UTC | Language | Authorized |
|---|---|---|---|---|---|---|---|
| CH1 | `S01_A` | short | +1 | 20:30 | 15:00 | en-US | no |
| CH1 | `S02_B` | short | +3 | 20:30 | 15:00 | en-US | no |
| CH1 | `S03_C` | short | +5 | 20:30 | 15:00 | en-US | no |
| CH1 | `S04_NEW` | short (30–35s) | +7 | 20:30 | 15:00 | en-US | no |
| CH1 | `S05_NEW` | short (30–35s) | +9 | 20:30 | 15:00 | en-US | no |
| CH1 | `L01_NEW` | long (8:06) | +12 | 20:30 | 15:00 | en-US | no |
| CH2 | `CH2_PRIME_1` | episode | — | 18:30 | 13:00 | hi-IN | no |
| Facebook | `FB_STANDBY_1` | standby | — | 20:30 | 15:00 | en-US | no |
| Instagram | `IG_STANDBY_1` | standby | — | 19:30 | 14:00 | en-US | no |

Cadence: CH1 `1 long → next day 2 shorts`, `shorts_cadence_hours = 48`. CH2 stays gated on exact take selection, table read, animatic QC, rights clearance and Owner final clip review.

### What "pre-staged" does and does not mean

Pre-staged means format, metadata, language/air-gap rules, thumbnails and target time-slots are written down, validated and drift-checked. It does **not** mean a queue exists that will fire on its own:

- `publish_authorized`, `auto_upload_enabled`, `scheduler_active` and `performance_tracking_active` are `false` for every non-CH1 platform, and `scripts/ch1_launch_schedule_gate.py` fails closed if any of them flips.
- A 2026-11-19 Owner-laptop host order is recorded historically, but the laptop/runtime has not been directly attested in this audit. GitHub scheduled runs remain best-effort and are not evidence of an Owner-hosted runtime.
- No single GO/flag flip is sufficient authority. FILE 04 v19 records the older RULE 9/33 wording as history and the committed publish flags remain false. Source capability or a merged PR never establishes deployment or valid live consent.
- Protected OAuth-vault contents and real Owner consent were not inspected here. Do not assert they are absent or present. The verifier uses the approved public key from reviewed source, not a caller-supplied signing identity. Live publishing remains held pending applicable signed consent, policy and host verification.

### Owner offline: prep continues; publishing remains gated

A verified running host can do approved prep, monitoring and routine rechecks
without the Owner present. Strictness is on agents and the system: they own the
`--summary-only` schedule check and other read-only diagnostics. An unchanged
mismatch is an internal HOLD, not another approval request. Recheck the same
approved inputs at bounded intervals; resume only the checks that recover, and
keep unaffected safe work going. Never switch feeds, reuse another platform's
credentials, bypass STOP/PAUSE, or retry a held publish as if it were approved.
The approval inbox is for a specific Owner decision once its prerequisites are
ready, not for routine tests or repeated status confirmation.

Publish authority is distinct. A named-platform GO only opens a separate review;
it does not flip flags. CH1 public Go-Live remains manual under the existing execution locks, and
CH2, Instagram and Facebook remain prep-only. For any separately approved future
unattended publish path, require advance signed scope and independently verified
asset, account, host, time-window and limit bindings. Neither the signed-input
checker nor its exit code alone attests a deployment or authorizes a public upload.
24/7 is an operating goal; verify uptime separately with fresh native and provider
receipts. No such uptime is inferred from this runbook or an offline test.

---

# CH1 Live-Auto Activation Plan — HISTORICAL PROPOSAL, NOT APPROVED; activation held

> **Scope warning (2026-11-22):** The L1–L6 design and Phases 1–4 below are legacy proposals, not approved work orders or current operational instructions. In particular, the earlier “Phase 1 is safe to build now” sentence is superseded: no activation, vault, credential, laptop/Bridge, build, schedule, rehearsal upload, or publishing step is authorized by this document or this audit. Current publish policy, actual signed scope and protected device/vault state remain unresolved or unverified. Do not execute these proposals without separate explicit authorization and independent review.

**Status: activation path held; prior status claims are superseded.** Repository-root
`main.py` contains a network-capable CH1 resumable-upload implementation, but this
proves source capability only—not deployment, execution, valid Owner identity, or
authorization. Committed publish flags remain `false`. The consent gate uses the
approved public key, but no genuine live-slot grant was verified in this review. The
FILE 04 v19 marks the RULE 9/33 automatic green-pass reading as history; current
controls remain fail-closed. The laptop-as-24/7-host statement is an attributed
historical claim, not direct laptop attestation. Do not run, schedule or enable
publishing until the applicable policy, signed execution scope and host have been
verified and independently reviewed.

## 0. Why a flag flip alone does not authorize or enable publishing

Editing one `true` does not make it work. Repository controls, policy precedence, and authenticated Owner identity are separate blockers; protected credential/device state is unknown. The source facts below do not resolve authorization or prove deployment:

1. **~~The flag is a tripwire, not a switch.~~** Resolved 2026-11-20 (PR #161): the
   gate derives authority per slot; the swarm is 23 attacks and opens with
   `escalate_guardrail_publish`/`escalate_slot_publish`, all of which must be
   **blocked**; `worker.py` fails closed on any static self-claim
   (`ch1_schedule_publish_overclaim`, `legal_shield_ch1_boundary_overclaim`).
2. **A guarded publisher implementation exists; execution is not verified.**
   `main.py::build_legal_ch1_upload_plan` is an offline dry-run planner, while
   `main.py::execute_ch1_upload` / `run_ch1_upload` contain a network-capable
   resumable-upload path. The CLI path rechecks an offline gate and an interactive
   guard; this does not prove live device state or successful execution. The CH1
   consent gate checks the detached approval signature against the same previously
   approved public key in source. The signed document and signature are sufficient
   inputs; no fingerprint or public-key file is required. A legacy key argument is
   a consistency check only, never an alternate trust anchor.
   Do not run the uploader until policy and execution scope have been independently
   reviewed and the actual slot authorization verified. The kit hook uses the
   bundled gate to verify the exact approval bytes and the same CH1 target. A
   signed approval for another validly formatted channel ID is refused before the
   vault probe. This binds the *approval*, not the actual OAuth account. If the
   existing guarded executor is ever authorized to run, it requires both granted
   `youtube.upload` and `youtube.readonly`, then reads `channels.list(mine=true)`
   with that same access token. A wrong, missing, ambiguous, or unreadable account
   blocks the first write. Both executors reject redirects, environment proxies
   and off-endpoint resumable URLs. The root `ch1-upload` and `ch1-daemon` routes
   share the same private-only slot window and exclusive journal in one verified
   local vault. A claim without a matching result holds for reconciliation, **not
   retry**; keep any journal records and the read-only legacy ledger intact. The
   direct CLI reports an unverified handoff separately from a pre-write refusal.
   The shared uploader records the confirmed upload before optional thumbnail work.
   Before the local binding guard, a fixture could start two uploads for the
   same slot from independent journals, even with the same OAuth vault. The
   current source requires a pre-existing v2 binding of both reviewed local
   histories to one sealed kit reservation lock. An absent, obsolete, copied or
   changed binding holds before token exchange. Under that lock, a peer claim,
   result or legacy row holds the slot; switching paths cannot replenish a
   grant's quota. Root history without grant IDs is charged conservatively.
   Both routes save the intent and append and read back its digest witness
   under the lock. They recheck the claim, stop markers and current consent
   after releasing the lock and before opening a provider session, then again
   before streaming. A halt at lock release keeps the claim and witness; it
   does not permit a retry from the other route. STOP, PAUSE, security halt,
   rollback and update-recovery markers in the checked local paths are holds,
   not files to clean up. A missing or changed witnessed intent, changed
   baseline ledger or torn witness also holds. Offline tests cover both
   same-slot orderings, a same-slot race, the final quota unit across two slots,
   and a stop at lock release with no provider session. This interlock cannot detect a
   coordinated rollback of both history copies. Separate devices, older executors,
   and actual vault/provider outcomes still require reviewed continuity and
   cutover. Do not provision or switch a live route based on these tests. The
   GO-pack generator never overwrites an existing approval document. Device
   attestations and worker monitoring signatures are not publish approval.

   For stopped cutover/rollback review only, `scripts/ch1_dispatch_continuity_gate.py
   --staging <offline-copy>` compares `before/{root,kit}` and `candidate/{root,kit}`.
   Use independent copies of the exact `ch1-dispatch-*.{intent,result}.json` and
   `ch1-stock-ledger.json` (root), and `legal-upload-*.{intent,result}.json` and
   `legal-uploads-ledger.jsonl` (kit). Never pass a live vault/runtime or copy
   credentials, the binding descriptor, the lock, or the mutable summary. A
   stopped recovery review must separately account for the original sealed
   lock/witness and its identity; journal byte parity alone omits them. The audit
   only reads: it notices
   lost/changed records and overlapping slots, keeps even torn intent bytes as
   evidence, and emits no paths, video IDs or grant names. Exit 2 is review/HOLD
   even if the copies match or are empty; exit 1 means the evidence could not be
   verified. Matching copies do not prove a stopped writer, full live history,
   successful upload or one shared writer. No retry, migration or rollback runs.
3. **No directly attested always-on host is available in this audit.** GitHub cron at
   `cron "17 */6 * * *"` is a read-only audit, is best-effort, can be delayed or dropped,
   and must never hold a long-lived publishing credential. The 2026-11-19 laptop-host
   order is an attributed historical claim, not direct laptop attestation.

Live-auto is **held**, not an approved activation task. Source contains a
network-capable executor, but its committed flags still hold
publishing. Exact live-slot consent, credential and device status are unverified.
Do not execute or enable publishing. Verify the applicable policy and signed scope,
then independently review account binding, deployment and CI evidence.

## 1. The central design decision: replace "must be false" with "cannot be true without proof"

The naive GO flips the invariant from *false* to *true*, which weakens safety. The
correct GO **moves the invariant** to something stronger:

> `publish_authorized: true` is acceptable **only if** an unexpired, Ed25519-signed,
> asset-hash-bound Owner authorization exists for that exact slot — and every other
> precondition is also green. Otherwise it is still a hard failure.

That keeps the red-team swarm meaningful instead of deleting it. The swarm's attacks
get **rewritten**, not removed. New required attacks (each must be BLOCKED):

| New attack | Must remain blocked |
| --- | --- |
| set `publish_authorized: true` with no authorization file | yes |
| valid authorization, but `asset_sha256` mismatch | yes |
| valid authorization, but expired | yes |
| valid authorization for slot A, used to publish slot B | yes |
| valid signature, but replayed for a second upload (RULE 8) | yes |
| valid authorization, but kill switch / dead-man tripped | yes |
| authorization present, but `privacyStatus: public` requested directly | yes |
| authorization present, but delete/wipe attempted | yes |
| authorization present, but CH2/IG/FB/trading asset referenced | yes |

Net effect: **more** enforced checks than today, and auto-upload becomes possible only
with cryptographic Owner consent.

## 2. The six layers

### L1 — Owner GO artifact (signed, not a boolean)
A single file `config/ch1-publish-authorization.json` (new, scoped path), containing:
`slot_ids[]` (exact, whitelist), per-slot `asset_sha256` + `thumbnail_sha256`,
`channel_id` (pinned), `not_before` / `expires_at` (short window, e.g. 30 days),
`max_uploads`, and an **Ed25519 `signature`** over the canonical JSON.
Reuses the existing `verify_owner_signature_gate` machinery already in
`deployment/ch1_ch2_worker/worker.py`. Signing happens **on the Owner's laptop** with
`owner-priv.pem`, which never leaves the personal encrypted vault (RULE 10).
Anything unsigned, expired, over-limit or hash-mismatched = BLOCKED.

### L2 — Gate semantics rewrite (`scripts/ch1_launch_schedule_gate.py`)
`publish_authorized` becomes a **derived** value:
`authorization_valid AND assets_match AND rights_clear AND kill_switch_off AND schedule_sane`.
The 9 attacks above are added to the swarm. `delete`, `wipe`, `direct public push`
and `auto_publish_without_oauth` stay permanently false and are never derived.
Existing guarantees preserved: English-only (RULE 11), 30–35 s Shorts retention,
`'You/Your'` hooks, zero-mix (RULE 15), locked originals immutable.

### L3 — Credential isolation
OAuth **refresh token** lives only in the Owner's local encrypted vault via the
existing `autopilot/secret_vault.py` + `scripts/vault_control.py` (OpenSSL AES-256 +
HMAC, `0700`/`0600`, `O_NOFOLLOW`). Scopes stay exactly
`youtube.upload` + `youtube.readonly` — `main.py::audit_youtube_oauth_scopes` already
makes Gmail/Drive/Contacts/Photos and `force-ssl` (delete-capable) *mathematically*
unreachable. Never in Git, never in Drive text, never in a container image, never
echoed in logs.

### L4 — A real always-on host (the genuine blocker)
| Option | Verdict |
| --- | --- |
| GitHub Actions cron | ❌ best-effort, drops runs, unsafe for publish creds |
| Laptop Bridge v11 (historical candidate) | **NOT VERIFIED / NOT APPROVED** — actual laptop, installation and local-vault state are unknown; no deployment recommendation is made here |
| VPS + systemd (`deployment/vps/ch1-ch2-worker.service.example`) | ✅ optional standby, needs its own vault copy |
Publishing requires the laptop awake at slot time. Honest limitation to accept or
mitigate with wake timers; a VPS standby is the only true 24/7 option.

### L5 — Publisher (`scripts/ch1_publish_executor.py`, new)
One slot per invocation. Order is mandatory and fail-closed:
1. verify signed authorization → 2. verify asset + thumbnail SHA-256 → 3. verify
kill switch + dead-man → 4. verify quota → 5. **resumable upload with
`privacyStatus: private` + `publishAt`** (schedule only, never direct `public`) →
6. verify official API read-back (channel id, title, privacy) → 7. append receipt
(video id, asset sha256, slot id, timestamp) to the hash-chained ledger.
Idempotent per RULE 8: an existing receipt for that slot **hard-refuses** a second
upload. No delete capability, ever.

### L6 — Legal & policy compliance at publish time
`selfDeclaredMadeForKids: false`, `categoryId: 27`, en-US only, no dubbing, no
translated captions, rights-clearance receipt present for the exact asset SHA-256,
official policy review current, no copyright/synthetic-media misrepresentation, YPP
compliance. These are the existing gates — they must be **green at the moment of
upload**, not at the moment of planning.

## 3. Phased activation (each phase separately Owner-approved)

| Phase | Content | Publish state |
| --- | --- | --- |
| **0 (now)** | this plan; everything false | all `false` |
| **1** | build L1/L2/L5 + tests + rewritten 21-attack swarm, `--dry-run` only | all `false` |
| **2** | Owner loads refresh token into local vault; one manual rehearsal upload as **private, unscheduled** | all `false` |
| **3** | Owner signs authorization for **ONE** slot (`S01_A`) | that slot only |
| **4** | expand slot-by-slot to the 6-slot cadence | per-slot authorization |

Earlier proposal text claimed Phase 1 was safe to build because committed flags were false. That claim is superseded and is not current authorization: changes require an independently reviewed scope, and the broad test suite is not authorized while protected historical scope is held. Phases 2–4 require separate Owner decisions and trusted physical-device/vault evidence; none was performed or is claimed done by this audit.

## 4. Risk register

| Risk | Mitigation |
| --- | --- |
| Token leak | vault-only, least-privilege scopes, no logs, no Git/Drive |
| Double upload (RULE 8) | per-slot receipt hard-refuse + idempotency key |
| Wrong channel | pinned `channel_id` + API read-back before/after |
| Policy strike / demonetisation | policy + rights + originality gates must be green at upload time |
| Quota exhaustion | pre-flight quota check, `max_uploads` in authorization |
| Laptop asleep at slot | wake timer, or VPS standby |
| Silent drift | gate fails closed; 6-hourly read-only audit stays green |
| Scope creep into other pillars | authorization is CH1-only; zero-mix assertion in executor |

## 5. What this plan deliberately does NOT change

Delete **OFF**, wipe **OFF**, `trading_finance_access: false`, CH2 / Instagram /
Facebook `publish_authorized: false`, 100% air-gapped zero-mix (RULE 15),
`automated_direct_youtube_push_allowed` stays `false` (schedule-only, never instant
public push), `unlist_only_policy` stays `true` (never permanent delete).

## 6. Historical blast-radius proposal — not current PR authorization

This dated note proposed that `scripts/ch1_launch_schedule_gate.py`,
`deployment/ch1_ch2_worker/worker.py`, `config/ch1-youtube-launch-schedule.json`
and tests could be in a scoped PR. Workflow membership and branch eligibility must
be checked at the exact current base/head; this document is not evidence that a PR
exists or is presently allowed. GitHub billing/CI is pending by Owner decision, and
this audit has not opened a PR. Any safety-critical change remains on hold until
its scope, tests, owner authorization, and review are separately established; never
shrink the adversarial test set to make a PR pass.

## 7. Seven-day pre-staged queue and Legal Uploader alignment

`config/ch1-youtube-launch-schedule.json` now carries a `seven_day_pre_staged_queue`
block. It is a documentation layer: it declares no new slot, adds no hash, and the
launch gate still validates exactly the six locked slots it had before.

| Day | Date | Slot | Theme | Backing |
|---|---|---|---|---|
| 1 | 2026-11-20 | S01_A | The quiet no | locked master + hash |
| 2 | 2026-11-21 | — | Reserved | theme outline only, no hash |
| 3 | 2026-11-22 | S02_B | The pause | locked master + hash |
| 4 | 2026-11-23 | — | Reserved | theme outline only, no hash |
| 5 | 2026-11-24 | S03_C | The exit | locked master + hash |
| 6 | 2026-11-25 | — | Reserved | theme outline only, no hash |
| 7 | 2026-11-26 | S04_NEW | Your no isn't enough | locked master + hash |

Four of the seven days are backed by masters that already carry a sha256. Three days
are theme outlines with no rendered file, and they say so rather than borrowing a
neighbouring hash. RULE 16 is satisfied per locked day: one backup title and one
backup thumbnail hook, both recorded next to the primary.

Voice stays `VOICE-A-DARK-REFINED`, language stays `en-US`, dubbing stays `false`,
and the Global Crossover window stays 19:30-22:00 IST (14:00-16:30 UTC).

#### Preserved Voice A recipe — selected sample, not publication approval

Historical Dropbox `CH1-VOICE-A-LOCK.json` (`id:n8Xhts0JH7UAAAAAAAAEXg`,
revision `01660595f09f8e9000000033cc3ff71`, 2445 bytes) records the request
for Voice A with a slightly heavier/darker treatment. It explicitly says no
owner feedback was received on the revised sample and the lock is not release
approval. This is provenance for the existing selected preview asset, not a
new channel-wide voice default or authority to regenerate/publish content.

- Engine: Kokoro-82M v1.0 q8 ONNX via kokoro-onnx 0.6.1; model SHA-256
  `fbae9257e1e05ffc727e951ef9b9c98418e6d79f1c9b6b13bd59f5c9028a1478`;
  voice tensor SHA-256 `da5d135b424164916d75a68ffb4c2abce3d7d5ccc82dd1ee6cf447ce286145e6`.
- Voice `am_onyx`, language `en-us`, speed `0.9`, pitch ratio `0.98`,
  inter-sentence gap `0.26` seconds. Per-sentence pitch processing:
  `per sentence: asetrate=23520,aresample=24000,atempo=1.020408163`.
- Mastering: highpass 45 Hz; 100 Hz EQ +2.8 dB; compressor 3:1;
  loudness target -14 LUFS, TP -2 dB; 44100 Hz stereo MP3.
- Exact existing A_voice and A_video identities (bytes, SHA-256, Dropbox content
  hash, Drive ID and Dropbox ID) remain in `config/ch1-selected-assets.json`;
  both were cross-checked field-for-field against this record. A recipe does not
  establish that regenerated audio will be byte-identical to the stored sample.
- Historical Drive restriction: sample read-only `true`, owner-restricted
  `false`, observed version `8`. It prevents content edits on that Drive file,
  not Dropbox edits or all metadata/trash actions. The record's provider hash
  verification booleans are historical observations, not fresh media readback.
- Reuse the exact sample and recipe; do not overwrite selections, owner-memory
  locks, channel workflow or YouTube publication state. No synthesis engine,
  voice service, dependency, credential or new processing script is installed
  by preserving this recipe. CH2 voices remain isolated.

### Legal Uploader Kit alignment

Repository-root `main.py` and the v11.23 kit source contain distinct network-capable
resumable uploader implementations. This establishes source capability only; the
Drive kit's current bytes, installed laptop copy, deployment, and execution history
were not verified here. Source does include OAuth token-exchange paths, but protected
vault contents were not inspected. The slot manifest and `GO`-pack statements below
are historical design records; verify current bytes and authority before relying on
them. No upload or OAuth operation was performed by this audit.

### What still blocks a real upload

Historical blockers above are not a live receipt. The approved CH1 signing key
is pinned in reviewed source; that does not establish any live grant. FILE 04 v19
lines 24–25 still require Owner Go-Live and the required checks. Verify the actual
signed scope, provider/vault binding, deployment, device and rights/QC from current
evidence. Do not run, schedule or publish from this historical plan.

## 8. Owner Review Scorecard (one page, generated)

This page is generated from `config/ch1-youtube-launch-schedule.json` by
`scripts/ch1_launch_schedule_gate.py --scorecard`, so it cannot drift from the gate
that validates the same file. `tests/test_ch1_launch_schedule_gate.py` re-renders it
and fails if this copy is stale.

**READY here means packaging is complete and the four preflight checks have evidence.
It does not mean publishable.** Rights QC for S01-S03 and the Ed25519 signature per
slot are still the Owner's, and nothing in this table authorises an upload.

**Gate:** GREEN · 6 slots · READY 3 · PENDING 3 · BLOCKED 0 · rights QC pending 3 · signatures 0

| Slot | Day | IST | Hook | Title | Master SHA-256 | Thumb SHA-256 | State | Preflight |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S01_A | 1 | 20:30 | yes | The Quiet No \| Why Over-Explaining Weakens… | `f64814843b65e56…` | `dd329ec7c80ea25…` | RIGHTS_QC_PENDING | PENDING |
| S02_B | 3 | 20:30 | yes | The Pause \| You Don't Owe an Immediate Rep… | `e1d618a748ac32f…` | `d7d4bf865cdc8b2…` | RIGHTS_QC_PENDING | PENDING |
| S03_C | 5 | 20:30 | yes | The Exit \| Walk Away Before Disrespect Dra… | `a49e12dea5b5a09…` | `759b233c9718711…` | RIGHTS_QC_PENDING | PENDING |
| S04_NEW | 7 | 20:30 | yes | When Your No Isn't Enough \| Real Boundarie… | `a894b7262546973…` | `0167d6c0d7a9f3f…` | READY | READY |
| S05_NEW | 9 | 20:30 | yes | How You Know an Apology Is Real (Not a Guil… | `abfc613b372f9ae…` | `f754f000c95f61d…` | READY | READY |
| L01_NEW | 12 | 20:30 | yes | The Quiet No: Why Over-Explaining Weakens Y… | `9e1e1e4d4de1a5f…` | `7d3db134694bd21…` | READY | READY |

Preflight legend: **PASS** measured · **PENDING** evidence not on this machine · **BLOCKED** a real defect. PENDING is never reported as PASS.
This scorecard authorises nothing: `publish_authorized=false`, `automated_direct_youtube_push_allowed=false`.

### Preflight checks, and why PENDING exists

Four checks run per slot, and each one is allowed to say "I do not know yet":

| Check | What it reads | PENDING when |
| --- | --- | --- |
| `policy_originality` | `primary_title`, `backup_title`, `description`, `pinned_comment` | never — it is pure text and always answerable |
| `metadata_exif_scrub` | `v3_thumbnail.metadata_scrubbed` | the thumbnail does not declare `true` |
| `sha256_manifest` | `sha256` and `v3_thumbnail.sha256` | digests are well formed but `asset_status` still carries `RIGHTS_QC_PENDING` |
| `spec` | thumbnail `1280x720`, `language`, `dubbing` | never — a violation is `BLOCKED`, not pending |

A malformed digest is `BLOCKED`, never `PENDING`, because a fake hash is a defect
rather than missing evidence. The distinction matters: an earlier version of this
scorecard used a prefix test on `asset_status`, which made three rights-pending slots
report `READY`. The status string is `LOCKED_PREVIEW_READY_RIGHTS_QC_PENDING`, and the
word "READY" is not at the front of it.

### Regenerating it

```
python3 scripts/ch1_launch_schedule_gate.py --scorecard              # print
python3 scripts/ch1_launch_schedule_gate.py --scorecard --summary-only
python3 scripts/ch1_launch_schedule_gate.py --scorecard-write --out ~/scorecard.md
```

`--scorecard-write` refuses any `--out` inside the repository on purpose: Owner
review material is not build output and must not be committed.

## 9. Four-Pillar Pre-Staged Package (all pillars, one screen)

Generated by `scripts/ch1_launch_schedule_gate.py --four-pillar` from
`config/ch1-youtube-launch-schedule.json`. A drift test re-renders this page and
fails CI if this copy goes stale, so it can never disagree with the gate.

**READY means the packaging is complete for a pre-upload gate. It does not mean
publishable.** `publish_authorized=false`, `automated_direct_youtube_push_allowed=false`,
`trading_finance_access=false`, delete and wipe OFF.

**Gate:** GREEN · 28 queue days · CH1 slots READY 3 / PENDING 3 / BLOCKED 0 · rights QC pending 3 · signatures 0

| Pillar | Lang | Days | READY | PENDING | PROD GATE | THEME ONLY |
| --- | --- | --- | --- | --- | --- | --- |
| CH1 | en-US | 7 | 4 | 0 | 0 | 3 |
| CH2 | hi-IN | 7 | 0 | 0 | 7 | 0 |
| Instagram | en-US | 7 | 7 | 0 | 0 | 0 |
| Facebook | en-US | 7 | 7 | 0 | 0 | 0 |

| Pillar | Day | Date | IST | Slot | Hook / Title | Backup | Digest | State |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CH1 | 1 | 11-20 | 20:30 | S01_A | The Quiet No \| Why Over-Explaining Wea… | yes | `f64814843b6…` | READY |
| CH1 | 2 | 11-21 | 20:30 | — | — no master — | **NO** | — | THEME_ONLY |
| CH1 | 3 | 11-22 | 20:30 | S02_B | The Pause \| You Don't Owe an Immediate… | yes | `e1d618a748a…` | READY |
| CH1 | 4 | 11-23 | 20:30 | — | — no master — | **NO** | — | THEME_ONLY |
| CH1 | 5 | 11-24 | 20:30 | S03_C | The Exit \| Walk Away Before Disrespect… | yes | `a49e12dea5b…` | READY |
| CH1 | 6 | 11-25 | 20:30 | — | — no master — | **NO** | — | THEME_ONLY |
| CH1 | 7 | 11-26 | 20:30 | S04_NEW | When Your No Isn't Enough \| Real Bound… | yes | `a894b726254…` | READY |
| CH2 | 1 | 11-20 | 18:30 | — | Toonbaazi exact take selection \| S01E01 | yes | — | PRODUCTION_GATE |
| CH2 | 2 | 11-21 | 18:30 | — | Toonbaazi table read packet \| S01E01 | yes | — | PRODUCTION_GATE |
| CH2 | 3 | 11-22 | 18:30 | — | Toonbaazi animatic QC pass \| S01E01 | yes | — | PRODUCTION_GATE |
| CH2 | 4 | 11-23 | 18:30 | — | Toonbaazi rights clearance evidence \|… | yes | — | PRODUCTION_GATE |
| CH2 | 5 | 11-24 | 18:30 | — | Toonbaazi owner final clip review \| S0… | yes | — | PRODUCTION_GATE |
| CH2 | 6 | 11-25 | 18:30 | — | Toonbaazi lock decision \| S01E01 | yes | — | PRODUCTION_GATE |
| CH2 | 7 | 11-26 | 18:30 | — | Toonbaazi pre-stage slot \| S01E01 | yes | — | PRODUCTION_GATE |
| Instagram | 1 | 11-20 | 19:30 | — | Slot 1 pending alpha | yes | — | READY |
| Instagram | 2 | 11-21 | 19:30 | — | Slot 2 pending alpha | yes | — | READY |
| Instagram | 3 | 11-22 | 19:30 | — | Slot 3 pending alpha | yes | — | READY |
| Instagram | 4 | 11-23 | 19:30 | — | Slot 4 pending alpha | yes | — | READY |
| Instagram | 5 | 11-24 | 19:30 | — | Slot 5 pending alpha | yes | — | READY |
| Instagram | 6 | 11-25 | 19:30 | — | Slot 6 pending alpha | yes | — | READY |
| Instagram | 7 | 11-26 | 19:30 | — | Slot 7 pending alpha | yes | — | READY |
| Facebook | 1 | 11-20 | 20:30 | — | You left quietly. That was strength. | yes | — | READY |
| Facebook | 2 | 11-21 | 20:30 | — | Nobody warns you about this part. | yes | — | READY |
| Facebook | 3 | 11-22 | 20:30 | — | You can tell in one sentence. | yes | — | READY |
| Facebook | 4 | 11-23 | 20:30 | — | Your boundaries are not a debate. | yes | — | READY |
| Facebook | 5 | 11-24 | 20:30 | — | Delay is an answer too. | yes | — | READY |
| Facebook | 6 | 11-25 | 20:30 | — | You know exactly who this is about. | yes | — | READY |
| Facebook | 7 | 11-26 | 20:30 | — | You came back different. | yes | — | READY |

**THEME ONLY** = the day is reserved and has no master, so there is nothing to publish. **PROD GATE** = a production step (table read, animatic QC, rights) whose pillar declares no asset hash at all. Both are reported apart from PENDING on purpose: an empty day is a plan and a pending day is unfinished work, but neither is a publishable slot.
This scorecard authorises nothing: `publish_authorized=false`, `automated_direct_youtube_push_allowed=false`, `trading_finance_access=false`, delete and wipe OFF.

### The three honest states

| State | Means | Why it is separate |
| --- | --- | --- |
| `READY` | primary title, RULE 16 backup title, backup thumbnail hook and an in-window IST time all exist | the only state that is actually pre-upload complete |
| `THEME_ONLY` | the calendar day is reserved and no master exists | an empty day is a plan, not unfinished work |
| `PRODUCTION_GATE` | the pillar declares no asset hash at all, so its days are production steps (table read, animatic QC, rights) | calling a step "ready" would overstate a pillar with nothing rendered |
| `PENDING` | packaging exists but a preflight check lacks evidence | reserved for real unfinished work |

CH2 is `PRODUCTION_GATE` across all seven days on purpose: `asset_hash_state` is
`NOT_DECLARED_IN_REPO`, so `R-HASH` still reports CH2 as unproven. That is the
truth, and the scorecard repeats it rather than hiding it.

### What the queue validator now enforces

The seven-day queues were documentation-only for one PR. Nothing read them, so a
missing backup hook, an out-of-window time, a cross-pillar asset reuse or a
fabricated digest would all have passed as `ok: true`. They no longer do:

- exactly seven days per pillar, sequential day numbers, ISO dates, a non-empty
  honest `claim` on every day
- one `primary_title`, one `backup_title` and one `backup_thumbnail_hook` per
  publishable day (RULE 16), with a backup that may not clone the primary
- CH1 times inside `19:30-22:00` IST, CH2 inside `17:30-20:30` IST
- CH1 stays `en-US`, `english_only=true`, `dubbing_allowed=false`,
  `VOICE-A-DARK-REFINED` (RULE 11)
- Instagram and Facebook keep `asset_reuse_from_ch1_ch2_trading=false`
- no title and no digest may appear in two pillars at once (RULE 15)
- a locked CH1 day's digest must match the slot manifest, so a well-formed
  `f`*64 cannot claim a master that does not exist
- queue copy is screened with the same `fearbait_terms` rule as slot packaging
- a backup title must be a real alternative, not the primary with a word bolted on

That last rule earns its own paragraph. Exact equality was the only check at
first, and it let a real defect through: one Instagram day carried the primary
"Seven days of choosing yourself." with the backup "Seven days of choosing
yourself. Recap." — 0.90 similarity, accepted as a second option. A backup that
reuses nearly every meaningful word brings nothing to a failed hook. The check
now ignores a shared branding prefix (CH1 legitimately starts every title with
"The Quiet No |"), then refuses a backup that merely contains the primary or
shares 80% or more of its meaningful words. Honest pairs such as "Your
boundaries are not a debate." / "Your boundaries are not up for a vote." still
pass.

### Bounded retry resilience

The local preflight reuses the reviewed synthetic policy in
`autopilot/guardian_retry_policy.py` rather than growing a second network layer.
The envelope is reported by `bounded_read_attempts()`: at most four read-only
attempts, and **writes and financial operations are never retried** — they are
held for reconciliation instead. The policy module opens no socket, sleeps
nothing, and authorizes nothing.

The gate now runs identically as `python3 scripts/ch1_launch_schedule_gate.py`
and as `python3 -m scripts.ch1_launch_schedule_gate`. Before this, script mode
could not import `autopilot`, and every slot reported `BLOCKED` — a false alarm
caused purely by invocation style.

## 10. Historical source-only record: two NOT-DEPLOYED items

The earlier record described two items as NOT DEPLOYED and cited local tests. Those
statements are historical. The source checks below describe the dry-run boundary;
passing local tests is not CI, installed-device, credential, or deployment proof.

### 10.1 Cloud Auto-Publisher Readiness Module

Lives in `deployment/ch1_ch2_worker/worker.py` (no new path — `SCOPED_PATHS` is
an exact list). It provides:

| Piece | What it does |
| --- | --- |
| `publisher_isolation_report()` | checks collisions in declared input names, scope labels, ledger paths and managed-vault namespaces; does not verify live bindings (RULE 15) |
| `publisher_scope_audit()` | refuses destructive scope names in the dry-run plan; does not inspect provider grants |
| `publisher_credential_readiness()` | iterates input names only — no values or vault access, no account verification, never reports credentials ready |
| `publisher_ledger_path()` | derives a separate ledger path per pillar; does not create or write it |
| `plan_publish()` | describes a hypothetical upload and refuses to perform it |
| `publisher_readiness_report()` | `STRUCTURE_BUILT_DRY_RUN_ONLY_NOT_DEPLOYED`; `ok` means structure only and `ready_to_publish` is false |

`python -I -B deployment/ch1_ch2_worker/worker.py --publisher-readiness` is a standalone no-write diagnostic. It exits before monitor startup, trading status, sidecars, vault access or sockets; it rejects combinations with runtime options. A successful exit verifies declarations only, not live bindings or activation.

`plan_publish` returns `executable: false` and `performed: false` **even with
every declared input name present and a matching digest**. It also returns
`publish_authorized: false` and `owner_offline_publish_authorized: false`.
There is no argument that makes it upload, no OAuth client imported, and no
network call. The module refuses a missing RULE 16 backup title, a digest
mismatch, an asset inside the Git tree, a `.pem` used as an asset, CH1
non-English copy, and the TRADING pillar entirely.

| Dry-run pillar | Declared input names (not a setup command) | Required managed binding |
| --- | --- | --- |
| CH1 | `YT_CREDENTIALS`, `YT_TOKENS_MAIN`, `EXPECTED_CHANNEL_ID` | Existing CH1 scope unchanged |
| CH2 | `YT_CREDENTIALS_CH2`, `YT_TOKENS_CH2`, `EXPECTED_CHANNEL_ID_CH2` | `publisher/ch2` |
| Instagram | `META_ACCESS_TOKEN`, `META_IG_USER_ID` | `publisher/instagram` |
| Facebook | `META_FB_ACCESS_TOKEN`, `META_FB_PAGE_ID` | `publisher/facebook` |

The three namespace labels are logical requirements, not existing vaults or
paths. Do not fill `.env` files, sync folders, repository artifacts or reports
with token values. `environment_names_complete: true` only means the names
exist; they can have empty, stale, or misbound values. The worker does not
observe credentials (`credentials_present: null` in the report), and a local
vault permission/lock probe does not verify managed-vault access or OAuth.
This dry-run change does not create an account, provision a secret, or affect
the separate CH1 uploader.

**Required before separately reviewed activation:** bind an approved execution
identity to each intended account and minimum provider scopes; for CH2,
Instagram and Facebook use separate access to approved managed storage without
plaintext files or log output. Verify the account binding independently of the
dry-run inputs. Keep an Owner-approved action/window and signed proof according
to its applicable gate; CH1 still requires its manual public Go-Live. Until
then, a structural pass, a local vault check, and a simulated receipt do not
attest an authorized publisher or deployment. A missing namespace or a label
that does not match the exact pillar's namespace is a structural failure, not
proof that any live credential is absent. Readiness output reports the expected
label, never the invalid one.

**Noninteractive auth is not verified here.** CH1 has source for exchanging an
already authorized refresh token; its legacy JSON-file loader is not an approved
managed-vault binding for a no-plaintext deployment. Before unattended use, verify
that the enrolled worker can retrieve its own credential without file export,
refresh it without an interactive prompt, and read back the exact account and
minimum scopes. Never reuse another pillar's token on failure. A revoked or expired
grant must stop publishing until re-authorized through the provider. Keepalive,
Windows autostart, and supervisor checks are monitor wiring, not a renewal receipt
or evidence that a scheduler has run.

**Zero-wipe V1 kit review:** `tools/build_laptop_kit.py` verifies the staged trio
before writing, refuses a same-version destination or alias, and uses exclusive
creation. Build only to a fresh scratch location; do not use the builder to
write a live feed. The ZIP is copied last. A failed or interrupted attempt is
not an install candidate. `kit_version.py --review-v1-home` requires an exact ZIP
pin and rejects a dirty or duplicate-field manifest even if the bytes match the
provided SHA. V1.43 remains byte-for-byte unchanged. Build a new version with
`tools/build_laptop_kit.py --require-clean-pin --main-commit <approved full main SHA>`
from that exact clean checkout. Strict staging takes only regular tracked
kit files, the tracked worker and the two tracked root phone assets, rejecting
bytes that differ from the pinned Git blobs (including line-ending conversion).
`live-status.html` and `manifest.json` are staged only in `app/pwa` and required
by the release and installed-file checks. The worker does not repair them from
loose copies. Strict staging also refuses missing or mismatched policy mirrors
on the same commit; it never repairs a mirror or reads ignored kit files.
Non-strict builds are rehearsals; never re-pin a lab manifest as main. A matching
`/phone` response in a fixture is not native readback or live proof. Independently
review the new trio and its native device readback; never repair V1.43 in place
or bypass review with a direct updater call.

**Native readback:** the mirror tags an already-bound, pinned Windows observer's
matching `SYSTEM-MANIFEST.json` with a run ID. `--capture-windows-receipt` prints
a redacted readback only; on Linux, missing binding, stale proof or pause it
returns a hold with no run ID. Follow the kit README to compare the exact local
capture with independently retrieved Drive and (if separately delivered)
Dropbox metadata. The report is unsigned and isn't a device, OAuth, scheduler
activation or deployment attestation.

### 10.2 TRINETRA / Bridge device-initiated outbound skeleton

Lives in `bridge/ch1-verifier-v10/verifier.py` (existing scoped file), matching
`config/trinetra-sovereign-mesh-contract.json` term for term.

- `bridge_capability_audit()` reads both contracts and refuses any enabled
  backdoor capability. It returns `routes: []` — there is no listener, no port
  and no Drive mailbox, because none is created.
- `build_command_envelope()` enforces all eight contract requirements: exact
  action, exact target, one-time nonce, short expiry (≤300s), device binding,
  scope binding, hold-on-failure state, and no offline queueing. WIPE, DELETE,
  REMOTE_SHELL, UNLOCK_WINDOWS, TRADING_ACCESS and OPEN_PORT are refused outright.
- `envelope_is_executable()` returns False **derived from the contract**, not
  hard-coded: it reports exactly which live prerequisites are unmet (device agent,
  device identity, outbound session).
- `_NonceLedger` rejects a replay within the envelope lifetime.

**Still Owner-only / not verified here:** device pairing, installed device agent,
verified device identity and outbound session. The committed contract/code reports
no executable route in this repository snapshot; actual laptop/device installation
and runtime state remain unknown because this audit did not inspect the device.
Do not claim a live bridge or absence of one from this source-only record.

#### A caveat worth knowing: the contract is outside SCOPED_PATHS

`config/trinetra-sovereign-mesh-contract.json` is **not** in `SCOPED_PATHS`, so
CI's sparse checkout never fetches it. The first version of this skeleton read
the file directly, passed locally, and failed on a clean runner with
`FileNotFoundError`. That is the worst kind of failure: green where it was
written, red where it is graded.

The skeleton now reports `contract_available: false`, `verified: false`,
`ok: false` and `state: CONTRACT_NOT_IN_CHECKOUT` when it cannot read the
contract. An unreadable contract is not evidence of safety, so it refuses to
claim any. It still opens no route, and `envelope_is_executable()` returns False
with the reason spelled out.

Three tests skip rather than fail when the contract is legitimately absent, and a
separate class asserts the missing-contract behaviour explicitly. Verified in
both conditions: 768/768 green in a full checkout, and 768/768 green with the
contract removed (3 skipped).

## 11. Owner decision 2026-12-01: auto-publish without a per-video Telegram tap

The Owner was asked, in-conversation, an explicit binary question: keep the
one-tap Telegram Approve/Reject gate before each CH1 video publishes, or
remove it so a produced video publishes automatically. The Owner chose
**remove it** (full auto-publish, no human tap per video).

What changed, exactly:

- `scripts/ch1_telegram_publish_gate.py` gained one new, named, reversible
  switch: `CH1_AUTOPILOT_AUTO_APPROVE`. Default is unset/off, meaning the
  original one-tap-per-video behavior is unchanged unless this is explicitly
  set to `"true"`.
- When set to `"true"`, `is_approved()` auto-promotes a video's `pending`
  request to `approved` the moment the publisher checks it -- no Telegram
  tap required. This is the single choke-point both
  `scripts/ch1_daily_autopilot.py` and `scripts/ch1_youtube_publish.py`
  already consulted before, so no separate bypass was needed in either file.
- A one-way Telegram **notification** (not a request, no button, nothing to
  tap) is still sent after each auto-approved publish, so the Owner keeps
  visibility into what went live without being asked to review or approve
  anything -- matching the Owner's separate instruction to stop being asked
  for checks/proof on routine operation.
- `scripts/ch1_control_gate.py`'s readiness check is untouched and still
  must be green for every publish attempt; only the human-tap requirement
  was removed, not the automated safety/control checks.

Rollback: unset `CH1_AUTOPILOT_AUTO_APPROVE` (or set it to anything other
than `"true"`) on the repo. No code change is needed either way -- the
switch was built explicitly so this decision can be reversed in one step
if the Owner changes their mind later.

What this does NOT change: CH1 still will not run on a schedule by itself
unless `CH1_AUTOPILOT_PRODUCE_ENABLED` / `CH1_AUTOPILOT_PUBLISH_ENABLED`
repo variables are also separately set to `"true"` (see
`.github/workflows/ch1-daily-produce.yml` / `ch1-publish-approved.yml`).
Those are a separate decision from removing the per-video tap.

### 11.1 Fix 2026-12-01: cross-job state gap meant nothing could ever publish

All three repo variables were confirmed `"true"`, `ch1-publish-approved.yml`'s
cron ran successfully on demand via `workflow_dispatch`, yet no video ever
reached the channel. Root cause was structural, not a scheduling delay:

- `ch1-daily-produce.yml` and `ch1-publish-approved.yml` run on separate,
  ephemeral GitHub Actions runners with no shared disk. The poller restores
  the producer's `runtime/ch1-autopilot/` artifact (the rendered videos and
  `pending-videos.json` manifest) before it runs, but **never** restores the
  producer run's local `state/ch1-publish-approvals.json` -- that file is
  not part of the uploaded artifact and dies with that runner.
- `is_approved()` reads only that local state file. On the poller's own
  runner it is always empty, so `is_approved()` returns `False` for every
  restored pending video, forever -- regardless of whether the owner ever
  tapped Approve, and regardless of `CH1_AUTOPILOT_AUTO_APPROVE`.
- Fix: `scripts/ch1_telegram_publish_gate.py`'s auto-approve check
  (`_auto_approve_enabled` renamed to public `auto_approve_enabled()`) is
  now also consulted directly by `ch1_daily_autopilot.publish_approved()`'s
  main loop, not only indirectly through `is_approved()`. A pending video is
  now published if either `is_approved()` is true (normal per-video tap, or
  auto-approve on the *same* runner that produced it) or
  `auto_approve_enabled()` is true on *this* runner -- which covers the
  separate-runner case the state-restore gap otherwise broke. This has no
  effect while `CH1_AUTOPILOT_AUTO_APPROVE` is unset/off: the per-video tap
  path (when actually reachable on the same runner) is unchanged.
- `ch1-publish-approved.yml` also gained two fully GitHub-native,
  zero-owner-action wake-up triggers alongside its existing `*/10 * * * *`
  cron: `push` to `main`, and `workflow_run` on completion of
  `ch1-daily-produce.yml`. This job only polls and publishes what is already
  pending, so extra invocations are harmless. The producer workflow
  deliberately did **not** get the same extra triggers -- it has no
  cooldown/rate-limit, so an extra trigger there would render and attempt to
  publish an unplanned extra video, not just poll.

### 11.2 Fix 2026-12-03: poll step went red -- the publisher-side approval check had no record to find on the poller runner

Section 11.1 fixed the *autopilot's* loop (it consults `auto_approve_enabled()`
directly), but the fix was incomplete: `scripts/ch1_youtube_publish.py`'s
publish() still re-checks `approval_gate.is_approved(video_sha256)` before any
upload, and `is_approved()` deliberately refuses any hash with no request
record at all on the local runner (it never blanket-approves unknown hashes --
`tests/test_ch1_telegram_publish_gate.py` has always pinned that property).
The poller runner restores only the producer's `runtime/` artifact, so its
`state/ch1-publish-approvals.json` never exists there: every restored pending
video was `PublishRefused("no live owner approval on file ...")`. Before
2026-12-03 that refusal was invisible (`publish_approved()` always returned
`ok: True`); commit fcafc9e changed the run result to `ok = not failed` (with
its own test, `test_refused_publish_turns_poller_run_red`), so from the first
run that actually had the auto-approve variable wired into the poll step
(commit b73e3ae, run 47138751553) every poll exited 1 -- red every 10 minutes,
publishing nothing. The gate line in `ch1_youtube_publish.py` was never
touched and must never be (RULE 40).

What changed:

- `scripts/ch1_telegram_publish_gate.py` gained `record_auto_approval(sha256,
  title)`: it does nothing unless the Owner's existing `CH1_AUTOPILOT_AUTO_APPROVE`
  switch is on, records exactly the sha the orchestrator is about to publish as
  a sha-bound, single-use, 24h-expiring approved record (the same shape
  `is_approved()` already writes when it promotes a `pending` record), and never
  overrides an explicit Reject, a consumed approval, or a real Owner tap.
- `scripts/ch1_daily_autopilot.py`'s loop now calls that recorder for each
  manifest sha when (and only when) the switch is on, immediately before
  invoking the publisher -- so the untouched publisher-side `is_approved()`
  chokepoint still performs the final check and still refuses everything when
  the switch is off.
- `ch1-publish-approved.yml` gained a `Persist publish-quota and approval state
  (cross-run dedup)` step (mirroring the producer workflow's persist step,
  `[skip ci]`, only the two small state files, only when changed) and the job
  permission `contents: read` -> `contents: write` it needs. Without it, each
  10-minute run starts from a fresh checkout with zero memory of what already
  went out and would re-upload the same artifact's videos on every run; with
  it, `mark_consumed()` records and the daily quota counter survive across
  runs. The stray whitespace-only line commit b73e3ae left after
  `EXPECTED_CHANNEL_ID` was also removed.
- Follow-up, same day, found by the first post-fix run (47143050906 published
  the 3 pending videos and the persist step committed their consumed records
  as c811a0f): the producer artifact is an immutable stale snapshot whose
  `pending-videos.json` still lists the already-published videos, so the next
  10-minute poll would have re-attempted each one -- refused by the pinned
  consumed check -- and gone red again. `ch1_telegram_publish_gate.py` gained
  the matching ledger query `is_published(sha256)` (consumed == already out),
  and `publish_approved()`'s loop now skips consumed shas BEFORE attempting
  anything, reporting them as `already_published` (never `failed`). The skip
  is switch-independent on purpose: consumed means the exact bytes went out.

Rollback is unchanged and one-step: unset `CH1_AUTOPILOT_AUTO_APPROVE` (or set
it to anything other than `"true"`). `record_auto_approval()` then no-ops, the
poll step returns to `still_pending`-only behavior, and the per-video Telegram
tap remains the only path to publishing. The persist step is harmless with the
switch off (it commits nothing when the state files are unchanged).

Verification: `tests/test_ch1_telegram_publish_gate.py` (+9 tests) and
`tests/test_ch1_daily_autopilot.py` (+2 regression tests -- one replaying the
CI scenario (fresh runner, empty gate state, real sha256 manifest key, real
`is_approved()` consulted at publish time), one replaying the follow-up
stale-manifest scenario (consumed ledger record -> skipped, never re-attempted,
run stays green)) -- 51/51 green locally across those two modules, 79/79
across the six CH1 publish-path modules, full-discover failure/error counts
identical to the pre-change baseline.

---

## CH1 publish receipt — 2026-12-07 (video IDs, web-verified)

Recorded by the OR3 engineer after the owner reported the IDs; every line below was
re-checked by fetching the public watch page, not taken on trust.

| video ID | title | visible state | uploaded | length | views at check | approval record |
|---|---|---|---|---|---|---|
| `qMh-RtQNG7k` | Anchoring Bias: Why the first number you see changes every | public | 2026-12-07 | 105s | 0 | approved + consumed (`ee692e61057d`…) |
| `8l4Uoz1_65Y` | The Dunning-Kruger Effect: Why the least competent people  | public | 2026-12-07 | 108s | 1 | approved + consumed (`e27f6dc067e4`…) |

Evidence boundary, deliberately stated:

- Public page proves the video exists, is public, and was uploaded on 2026-12-07.
- The title matches a `state/ch1-publish-approvals.json` record that is `approved` and
  `consumed`, so the poller's ledger did record these byte-identities as published.
- It does **not** prove which workflow run produced the upload, and it does **not** prove
  the audio is `kokoro_onnx:am_onyx`. Run logs and artifact downloads were not retrievable
  from this environment (runner blob endpoint returned EOF), so no `am_onyx` audio log is claimed.
- Therefore `am_onyx_audio_receipt` stays `NOT_PROVEN` and `publishing_workflow_attributed`
  stays `UNVERIFIED`: machine publishing is **observed**, its exact path is **not attributed**.

Machine copy: `state/youtube-publish-receipts/ch1-2026-12-07-video-ids.json`.

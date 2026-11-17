# CH1 (`@unfortunatelyhuman_`) Live YouTube Setup, Unlist, V3 Thumbnails & Lifetime Guardrail Runbook

## 1. Lifetime Owner Guardrails (Hard-Locked Fail-Closed)

Enforced by `config/ch1-youtube-launch-schedule.json` and `scripts/ch1_launch_schedule_gate.py`:
- `publish_authorized = false` (strictly locked — no automated push directly to live YouTube without Owner Khattri's manual review and explicit green signal).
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

This sandbox does **not** hold physical TPM/HSM hardware (`/dev/tpm*` absent), live YouTube Studio login, YouTube Data API write access, live OAuth tokens, or external alert channels (`youtube_api_executed_from_sandbox = false`, `youtube_branding_applied_live = false`, `legacy_videos_unlisted_live = false`). Unlisting old live videos on `@unfortunatelyhuman_`, uploading the clean DP/Banner & V3 thumbnails, and scheduling Slots 1–3 must be executed in Owner's signed-in YouTube Studio session.

Implemented local fail-closed defenses (honestly scoped, zero fake hardware or live-push claims):
1. **Hardware Enclave Probe (`deployment/ch1_ch2_worker/worker.py`):** Probes `/dev/tpm*` honestly (`hardware_enclave_bound = false` in cloud sandboxes), verifies `autopilot/secret_vault.py`, and fails closed if any plaintext OAuth token file (`client_secret*.json`, `token.json`) appears on disk.
2. **Offline 3-Tier Adversarial Audit (`scripts/ch1_launch_schedule_gate.py --adversarial-audit --summary-only`):** Runs Tier 1 Generator → Tier 2 Compliance Auditor → Tier 3 Red-Team (10 deterministic exploit/bypass attacks); blocks 10/10 attacks and never auto-modifies repository code (`auto_self_modify_repo = false`).
3. **Local Dead-Man Switch & Tamper-Evident Audit Ledger (`deployment/ch1_ch2_worker/worker.py`):** Halts immediately (`exit 2`) on kill-switches or unauthorized write env hooks (`AUTO_PUBLISH`, `ZERO_TOUCH_YOUTUBE_PUSH`, `YOUTUBE_WRITE_AUTHORIZED`), and supports SHA-256 hash-chained read-only audit logs while keeping `publish_authorized = false` and `zero_touch_youtube_push_enabled = false` strictly locked under Owner Khattri's lifetime boundary rule.

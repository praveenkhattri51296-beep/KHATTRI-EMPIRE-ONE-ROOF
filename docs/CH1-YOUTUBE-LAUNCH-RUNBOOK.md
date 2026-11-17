# CH1 (`@unfortunatelyhuman_`) Live YouTube Setup, Unlist & Schedule Runbook

## What is prepared and verified

1. **Metadata-scrubbed DP & Banner derivatives** (uploaded to Drive `01-YouTube-CH1`; locked originals 100% untouched):
   - DP (`800x800`): `unfortunately-human-profile-800-CLEAN-RELEASE.png` — `tIME` and `tEXt` (`date:create`, `date:modify`) stripped losslessly.
   - Banner (`2560x1440`, safe crop `1235x338`): `unfortunately-human-banner-2560x1440-CLEAN-RELEASE.png` — `tIME` and `tEXt` stripped losslessly.
2. **Pre-launch Unlist & Channel Cleanup Sequence** (`config/ch1-youtube-launch-schedule.json`):
   - Step 1: Confirm `@unfortunatelyhuman_` session and back up existing branding.
   - Step 2: Set legacy/off-brand videos to **Unlisted** (never permanently deleted).
   - Step 3: Apply clean DP + Banner, English-only About text, and 5 playlists.
   - Step 4: Complete exact-asset rights evidence and human mobile playback QC.
   - Step 5: Schedule Shorts A, B V3, C V3 (then S04, S05, and L01 once rendered) in the Global Crossover Prime-Time window (`19:30-22:00 IST` / `14:00-16:30 UTC`) at 48-hour spacing.
3. **Fail-Closed Verification**:
   - `PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_launch_schedule_gate.py --summary-only`
   - Enforces English-only (`en-US`, `dubbing: false`), locked SHA-256 pins for A, B V3, and C V3, unlist-before-schedule ordering, and `delete_existing_videos: false`.

## Honest execution boundary

This sandbox does not have live YouTube Studio / YouTube Data API write access.
Applying the clean DP/Banner, unlisting older videos, and creating the scheduled
uploads on YouTube require the owner's authenticated YouTube session or a
separately authorized OAuth flow.

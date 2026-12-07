# VIDEO LEDGER — how each upload actually happened

Permanent record so no future chat has to guess, and so a disappointing video
is never confused with a broken pipeline.

Rule: a row exists only when a public page was fetched and verified. "Uploaded"
and "good" are different columns on purpose.

## Published

| Video | Channel | Public URL | Uploaded | Views (@ audit) | Quality verdict |
|---|---|---|---|---|---|
| Anchoring Bias — "why the first number changes every number after it" | CH1 @unfortunatelyhuman_ | https://www.youtube.com/watch?v=qMh-RtQNG7k | 2026-12-07 | low (new) | pipeline OK, retention unproven |
| The Dunning-Kruger Effect — "why the least competent are most confident" | CH1 @unfortunatelyhuman_ | https://www.youtube.com/watch?v=8l4Uoz1_65Y | 2026-12-07 | 2 | public, education category, full TTS transcript present; visual quality thin |

Source of truth for IDs: `state/youtube-publish-receipts/ch1-2026-12-07-video-ids.json`
(recorded 2026-12-07T16:20Z, method: public page fetch).

## How it happened — the actual chain

1. `ch1-daily-produce.yml` runs every 6h → `ch1_daily_autopilot.py`
2. autopilot: topic → `ch1_script_writer` → `ch1_voiceover` (Kokoro/Edge-TTS) → `ch1_video_assembler` (ffmpeg) → `empire_premium_grade_gate`
3. `ch1-publish-approved.yml` runs every 10 min → Telegram approval gate → `ch1_youtube_publish.py` (the only script allowed to call YouTube)
4. quota guard `ch1_publish_quota.py` + approval record `state/ch1-publish-approvals.json`

Two video IDs are verified public. Titles in the approvals ledger (DARVO, Love
Bombing, and others) are *requested* titles, not published IDs — do not count
them as uploaded without a fetched public page. Approvals are recorded with
`auto_approved: true` and `consumed: true`, which proves the gate ran and the
publisher consumed a slot; it does not by itself prove a specific ID exists.

That distinction is the whole reason this ledger exists: **approved ≠ uploaded ≠ good.**

## What was NOT done (do not pretend otherwise)

- No distribution to CH2 / CH3 / Instagram / Facebook. Those publishers refused:
  - Instagram: `visual_text_gate_requires_renderable_shots` (no rendered assets)
  - Facebook: `0 eligible verified CH2 sources`
  - CH3: `VIDEO_UNSAFE_OR_MISSING`
  - CH2: `duplicate_script_and_base_image_reuse` blocked before render
- No unlisting: blocked by `youtube_scope_not_permitted` until the owner
  re-consents in the Google consent screen.
- Views were not studied yet: analytics sync reports `tracked_videos: 0`,
  because no analytics credentials are wired.

## Why the videos look thin (honest root cause)

The pipeline is real, the input material is not. A single agent-written script
plus TTS plus stock b-roll is a slideshow, not a show. Nothing in the chain is
broken; the ceiling is content and edit quality.

## Next actions, in order

1. Owner: Render Manual Deploy (cloud image) and Google consent Allow.
2. Agent: wire `empire_analytics_sync` credentials so views can drive decisions.
3. Agent: raise content quality floor in the premium gate, not just the pass bar.

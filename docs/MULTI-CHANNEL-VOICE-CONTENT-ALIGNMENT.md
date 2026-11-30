# Multi-Channel Voice & Content Alignment — single source, 2026-11-30

Purpose: one place that tracks CH2 voice casting, CH2/CH3 "system decides" growth
direction, and Instagram/Facebook content status, so none of it gets lost or
re-argued across chats. This is a status tracker, not a new rulebook — it points
to the real files that are the actual source of truth.

## 1. CH2 (ToonBaaZi) character voice casting

Source of truth file: `toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json`

| Character | Status as of 2026-11-30 | Locked file | Notes |
| --- | --- | --- | --- |
| ROCKY | **OWNER_CONFIRMED_LOCKED** | `02-ROCKY-VOICE55-3-EMOTIONS-POLISHED.mp3` (voice-55) | Owner listened and confirmed this exact file. Treat as final identity; performance-take still not table-read/rights-verified. |
| GOLU | **OWNER_REJECTED_NEEDS_REPICK** | none yet | Owner said the voice-46 file sent is NOT the right Golu. Candidates sent for owner to audition: `02-GOLU-VOICE22-HIGH-ENERGY-HINDI.mp3`, `01-GOLU-VOICE46-HINGLISH-ENERGY.mp3` (different take, same voice id), `GOLU-SHORTLIST-BATTLE22-VOICE22-186HZ.mp3`. |
| KHATTRI | **OWNER_REJECTED_NEEDS_REPICK** | none yet | Owner said the voice-54 file sent is NOT the right Khattri. Candidates sent: `03-KHATTRI-VOICE54-STREET-ATTITUDE.mp3`, `02-KHATTRI-VOICE48-CHARACTER-SWAGGER.mp3`, `01-KHATTRI-VOICE47-HINGLISH-PUNCH.mp3`, `KHATTRI-KEPT-1-VOICE50.mp3`. |
| PROFESSOR | **NO SAMPLE EXISTS** | none | Searched Drive and Dropbox fully (including a direct "professor"/"voice-59" name search) — zero audio files found anywhere. This voice has never actually been recorded, despite earlier assumption that it was done. Needs a fresh audition from scratch, and owner must say so explicitly when ready. |

**Rule going forward:** never present a freshly-synthesized TTS clip as an
existing character's "locked" voice. Only reference a real stored file from
Drive/Dropbox by name + link. If no such file exists, say so plainly.

## 2. CH2 / CH3 — "system researches 24/7 for fastest growth"

**Status: NOT BUILT. This is a goal, not a feature.**

What exists today: fixed schedule slots (CH2 18:30 IST / 13:00 UTC) and
pre-staged/one-tap content per the V1 consolidation doc. There is no code in
this repo that scrapes trends, tracks performance, or auto-decides content
direction for CH2/CH3.

What would actually be needed to build this (not started):
- A trend/analytics ingestion job (what's working on YouTube/Instagram right now).
- A feedback loop reading view/retention data back from the channels.
- Decision logic that turns that data into a content choice.
- A human checkpoint somewhere, because wrong/bad content has real brand and
  money risk — "fully autonomous, zero review" is not something safe to ship
  blind.

This is logged here as a **roadmap item**, separate from anything currently
live, so it isn't confused with a working system.

## 3. Instagram

Source doc: V1 Consolidation master (Drive ID
`15AZeyboREAUVL769BdZeK0vciMrKaIwNuJWvUfqEVuY`, "V1.1 Complete").

- **Actual content status: placeholder only.** The only thing defined is a time
  slot `IG_STANDBY_1` (19:30 IST / 14:00 UTC). No persona, no script, no
  visuals, no account strategy exists yet.
- **"Realistic human/girl AI avatar" — honest feasibility read:**
  - A consistent-looking AI photo persona is technically possible.
  - A fully realistic, natural-moving, lip-synced video persona at a level
    that reliably "passes as real" is not something this environment can
    currently produce end-to-end.
  - Meta/Instagram policy requires disclosure/labeling of realistic
    AI-generated media — running an undisclosed "real person" account carries
    real takedown/strike risk, independent of how good the visuals are.
  - **Conclusion: not a safe or honest "yes, fully automatic and undetectable"
    answer.** If pursued, it should be built as a disclosed AI-persona brand,
    not a passing-as-human account, and needs its own persona/content/asset
    plan from zero — none of that exists yet.
- "System decides best growth for Instagram" has the same NOT BUILT status as
  item 2 above.

## 4. Facebook

Source doc: same V1 Consolidation master.

- **Actual content status: placeholder only.** Only a time slot `FB_STANDBY_1`
  (20:30 IST / 15:00 UTC) is defined. No content, persona, or plan exists.
- "System decides like CH3" — same NOT BUILT status as item 2. No CH3
  decision-automation exists today to copy from; CH3 is also schedule
  slots + pre-staged content, not a live decision engine.

## 5. CH1 (separate track, unchanged)

Tracked in `scripts/ch1_launch_schedule_gate.py` / the CH1 runbook docs — key
pairing (`TRUSTED_OWNER_ED25519_SPKI`) and `ch1-sign-consent.ps1` are still
pending the owner's side. Not duplicated here; this file only covers CH2/CH3/
Instagram/Facebook so the two tracks don't get mixed up.

## Bottom line

Only ROCKY's voice is actually locked today. Golu, Khattri, and Professor are
open items with concrete next actions above. Instagram and Facebook have no
real content yet — only time slots. The "system decides everything
automatically" idea for CH2/CH3/Instagram/Facebook is a direction to build,
not something already running.

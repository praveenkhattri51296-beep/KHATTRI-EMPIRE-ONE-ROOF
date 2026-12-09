# Scoreboard — one page, no black boxes

Generated: `2026-12-09T04:03:57+00:00`

## Three numbers, three different questions

| Number | Value | What it answers |
|---|---|---|
| 🏗️ Build health | **89%** | code, gates, tests theek hain? |
| 🎯 Mission | **35%** | business goal pura hua? |
| ⚡ Live 24/7 | **100.0%** | cloud bina laptop ke chalta hai? |

Numbers alag hain kyunki sawaal alag hain. Koi bhi number doosre ko replace nahi karta.


## One roof — lanes, honestly

Packaged: **6/6** · blocked by their own gate: **6**

| Lane | State | Blocker | Kaun clear karega |
|---|---|---|---|
| CH1 | `OWNER_PROTECTED_STATUS_ONLY` | publish receipts (owner run) not recorded | mixed |
| CH2 | `BLOCKED_OPERATIONAL` | 7 creative/owner checks + 1 technical QC pending | mixed |
| CH3 | `BLOCKED_OPERATIONAL` | no live research feed wired yet | agent |
| FACEBOOK | `BLOCKED_OPERATIONAL` | waits on a released CH2 master | agent |
| INSTAGRAM | `BLOCKED_OPERATIONAL` | independent IG content not produced yet | agent |
| TELEGRAM | `GATE_TOKEN_ALIVE` | bot token alive, approval gate waiting on the owner | mixed |

CH2 review: **7/15** checks pass · master videos in repo: **1**

**NEXT:** clear the next review check: animatic_retention (+4 pts, agent)

## Cloud

- endpoint: `https://youtube-uploader-qbs4.onrender.com/one-roof`
- container live: `True`
- contracts valid: `True`
- state: `ONE_ROOF_CONTRACTS_VALID_NOT_LIVE`
- observed: `2026-12-09T04:03:56.261293Z`
- no-laptop checkpoints: `10/10`

## Channels

| Channel | Live state | Reason if blocked | Evidence |
|---|---|---|---|
| YouTube — unfortunately human | `OWNER_PROTECTED_STATUS_ONLY` | — | approved=22 pending=0 rejected=0 |
| YouTube — Toonbaazi | `BLOCKED_OPERATIONAL` | duplicate_script_and_base_image_reuse | stage=render_dedup at 2026-12-06T14:45:03.222554+00:00 |
| YouTube — CH3 shorts | `BLOCKED_OPERATIONAL` | — | status=CH3_TOPIC_ROTATION_V1 |
| Facebook | `BLOCKED_OPERATIONAL` | — | status=ARMED_24X7_FAIL_CLOSED |
| Instagram | `BLOCKED_OPERATIONAL` | — | status=INSTAGRAM_TOPIC_ROTATION_V1 |
| Telegram approval gate | `GATE_TOKEN_ALIVE` | — | token=BOT_ALIVE at 2026-12-08T23:44:00+00:00 |

## Build checks that are failing

- `safe_mutation_boundaries`
- `six_hour_backend_audit`

## Mission breakdown

| Area | Earned | Possible |
|---|---|---|
| backend | 0 | 10 |
| ch1 | 14 | 30 |
| toonbaazi | 18 | 50 |
| recovery | 3 | 10 |

## Blockers (verbatim from the verifier)

- independent live CH1 owner control is unverified; a local receipt gate is an owner assertion
- CH1 customization activation is not authorized or proven; read-only evidence grants no write access
- Toonbaazi needs final render, rights, lip-sync/QC and owner approval
- real owner-data restore proof is unavailable
- unsafe Drive bridge was recoverably trashed; whether any bundled credential was ever activated remains unverified

---

Every number is copied from a committed verifier or state file. A missing input is UNKNOWN, never green. A lane is never called live because a plan exists, and audio samples are not counted as a released master. This file never authorizes publishing and performs no uploads.

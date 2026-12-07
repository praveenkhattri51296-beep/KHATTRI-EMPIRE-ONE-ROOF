# Scoreboard — one page, no black boxes

Generated: `2026-12-07T20:39:49+00:00`

## Three numbers, three different questions

| Number | Value | What it answers |
|---|---|---|
| 🏗️ Build health | **83%** | code, gates, tests theek hain? |
| 🎯 Mission | **35%** | business goal pura hua? |
| ⚡ Live 24/7 | **10.0%** | cloud bina laptop ke chalta hai? |

Numbers alag hain kyunki sawaal alag hain. Koi bhi number doosre ko replace nahi karta.


## Cloud

- endpoint: `https://youtube-uploader-qbs4.onrender.com/one-roof`
- container live: `True`
- contracts valid: `False`
- state: `NOT_PACKAGED_IN_CONTAINER`
- observed: `2026-12-07T20:39:48.428549Z`
- no-laptop checkpoints: `1/10`

## Channels

| Channel | Live state | Reason if blocked | Evidence |
|---|---|---|---|
| YouTube — unfortunately human | `OWNER_PROTECTED_STATUS_ONLY` | — | approved=22 pending=0 rejected=0 |
| YouTube — Toonbaazi | `NOT_PACKAGED` | duplicate_script_and_base_image_reuse | stage=render_dedup at 2026-12-06T14:45:03.222554+00:00 |
| YouTube — CH3 shorts | `NOT_PACKAGED` | — | status=CH3_TOPIC_ROTATION_V1 |
| Facebook | `NOT_PACKAGED` | — | status=ARMED_24X7_FAIL_CLOSED |
| Instagram | `NOT_PACKAGED` | — | status=INSTAGRAM_TOPIC_ROTATION_V1 |
| Telegram approval gate | `GATE_TOKEN_ALIVE` | — | token=BOT_ALIVE at 2026-12-07T08:50:59+00:00 |

## Build checks that are failing

- `finance_trading_protected`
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

Every number is copied from a committed verifier or state file. A missing input is UNKNOWN, never green. This file never authorizes publishing and performs no uploads.

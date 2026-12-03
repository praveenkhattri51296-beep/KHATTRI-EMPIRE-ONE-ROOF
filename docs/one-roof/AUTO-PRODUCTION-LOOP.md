# One Roof: Auto Production Loop (CH2, CH3, Instagram, Facebook)

Status: DESIGN + partial code. Not live. Nothing publishes from this file.

## Owner flow (target)
1. System makes a draft video (production pipeline).
2. Owner gets a Telegram text prompt (not buttons): `accept CH2 <draft-id>` or `decline CH2 <draft-id>`.
3. accept: that channel gets a lifetime auto-publish grant. Later drafts publish with no further tap. Owner gets FYI notifications only.
4. decline: that draft folder is deleted immediately, and a new draft is produced right away. The owner gets the new prompt.
5. The grant does not override publish gates. Each channel gate still has to pass.

## Built now (in repo)
- `scripts/owner_text_review.py`: owner-chat-only text parsing; accept records a draft-scoped grant; decline deletes only that one draft folder. Tests: `tests/test_owner_text_review.py` (4 pass).

## NOT built yet (blockers, verified 2026-12-03)
- Real video drafts: CH3, IG, FB drafts are placeholder JSON stubs (`draft_placeholder: True`), not rendered videos. CH2 has episode assets but no draft video.
- New-draft producer after decline: not wired to any channel.
- Text-reply poller: CH1 and CH2 pollers both call Telegram `getUpdates` with their own offset on the same bot. A new text poller can drop updates they have not seen, so it needs one shared poller or its own offset plan first.
- CH1 accept/decline: CH1 gate is protected (byte-identical to origin/main). Changing it needs explicit owner OK.
- Publish gates: CH2 (blocked: owner checks, sample-clip accept), CH3 and Instagram (BLOCKED_PRODUCTION_NOT_READY), Facebook (BLOCKED_UPSTREAM_SOURCE). None will auto-publish until these clear.

## Owner decisions (2026-12-03)
- Scope: PER CHANNEL. Each channel (CH2, CH3, Instagram, Facebook) gets its own one-time text accept/decline. After one accept, that channel runs on its own lifetime.
- Decline: delete that draft at once, produce a new draft at once, and send the owner a new text prompt.
- No global grant.

## Trading (same pattern, different rules)
- Owner one-time text decision: accept or decline the strategy go-live proposal (not each trade).
- Built now: paper harness, paper strategy, readiness gate (score 65/100; live owner receipt component 0).
- NOT built: live order execution (off), owner live receipt (`config/trading-owner-live-receipt.json`, missing), strategy production loop, Telegram text prompt.
- Rule: no live orders from this loop without the owner's receipt file and explicit accept. Paper runs can be automated.

## Decisions needed from owner (older list, kept for reference)
1. Text poller: one shared poller for all channels (recommended), or separate offsets?
2. CH1: allow accept/decline text flow by changing the protected gate (needs explicit OK)?
3. Video production for CH3/IG/FB: build real render pipeline (multi-step, not 100% in one step), or start with CH2 only?
4. Lifetime grant scope: DECIDED per channel.

## Honesty note
"100% auto, zero manual" is the target, not yet verified. Each channel is verified only when its own gate and test pass.

## One Roof checklist (single source, 2026-12-03)
Reply words: accept = yes. decline / reject = no (same action: delete draft, make new one).

| Lane | Text accept/decline (one-time) | Draft/proposal producer | Publish/live gate | Status |
|---|---|---|---|---|
| CH2 | code ready (parser) | episode assets only, no draft video | blocked: owner checks + sample clip | ❌ |
| CH3 | code ready (parser) | placeholder JSON only | blocked: production not ready | ❌ |
| Instagram | code ready (parser) | placeholder JSON only | blocked: production not ready | ❌ |
| Facebook | code ready (parser) | placeholder JSON only | blocked: upstream source | ❌ |
| Trading | code ready (accept = go-live proposal OK, never live orders) | none (paper only) | live receipt missing, live off | ❌ |
| CH1 | not wired (protected gate, needs owner OK) | daily produce works | auto-approve ON (owner switch) | 🟡 |

Shared gaps: shared Telegram text poller (getUpdates offset conflict with CH1/CH2), new-draft loop after decline, real render pipeline for video.
Tests: `tests/test_owner_text_review.py` 5 pass.

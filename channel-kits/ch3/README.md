# CH3 Research Desk — local preparation

This account-independent kit prepares a distinct, disclosed-AI research desk. It does not use another pillar's identity, research, media, or voice.

## Available local tools

- `scripts/ch3_trend_research.py` validates locally supplied HTTPS-attributed snapshots, freshness, repository containment, and exact SHA-256; it does not fetch or verify popularity.
- `scripts/ch3_decision_engine.py` binds an explicit editor brief and claims to a validated local signal. Its citation gate is not a fact-check and the tool invents no claims.
- `scripts/ch3_asset_render_engine.py` can render a silent procedural text preview under `ch3/production/previews/`; it is not the final video or voiceover.
- `scripts/ch3_quality_gate.py` and `scripts/ch3_fact_check_gate.py` remain separate. Citation coverage does not mean factual accuracy is verified.
- `scripts/ch3_independent_review_handoff.py` prepares a claim/source/hash-bound review packet after citation coverage; it never assigns a reviewer or returns a factual verdict.
- `scripts/ch3_readiness_gate.py` inventories local preparation without credentials, network, publishing, or writes.

## Caption/SEO and branding

The live-feed producer adds a CH3-bound `caption_seo` package; CH3 quality/publish preflight validates it, and the YouTube publisher uses its title, caption, and source-derived search terms. This is packaging only—not factual verification, live trend analytics, guaranteed reach, or publish approval. The owner-selected DeepTrace profile picture is staged at `channel-kits/ch3/branding/profile-picture.png` (1024×1024) and channel banner at `channel-kits/ch3/branding/channel-banner.png` (2048×1152). The owner reports applying them to CH3; this checkout cannot independently verify the live channel state. The kit records the owner-reported status in `branding.asset_state`.

## Explicit current state

- Trend feed and source-snapshot folder are empty; no live trend research is claimed.
- Draft, voice identity, and exact-asset rights ledger are templates; no claims, voice, or assets have been cleared.
- Independent fact-check authority is not provisioned. `scripts/ch3_youtube_publish.py` consumes the validated SEO package, but no owner-approved YouTube channel-ID binding or publishing authorization is configured.
- There is no production voiceover render, durable queue, or independently attested always-on host.

Do not publish or treat a local preview as verified research. Run the read-only inventory with:

```bash
python3 scripts/ch3_readiness_gate.py
```

# Instagram — local preparation

An independent, disclosed-AI visual-storydesk identity proposal has been prepared without assuming an Instagram account exists. It is separate from CH1, CH2, CH3, and Trading.

## Explicit current state

- Persona is a draft pending canon resolution, not a confirmed brand identity.
- `instagram_content_pipeline.py` accepts only an explicit Instagram-only editorial brief; it invents no research and makes no network call.
- `instagram_asset_render_engine.py` can create a silent text-only visual **preview** under `instagram/production/previews/`. A preview is not a production Reel or rights receipt.
- The production QC gate requires isolated copy, visible AI disclosure, exact asset hashes, the rights ledger, and a real 1080x1920 render manifest. It does not independently verify factual accuracy or legal rights.
- `instagram_posting_automation.py` is read-only by default. Its explicit option creates only a local queue record after QC; there is no Meta API publisher or external post.
- The current draft and rights ledger are empty templates; nothing is factually or rights cleared.
- No rendered production Reel, Meta publisher, account binding, or publishing authorization is present.
- Cross-pillar inputs remain disabled; this kit does not reuse Toonbaazi or another channel's content.
- An always-on runtime and heartbeat are not verified.

No live operation is claimed or enabled. Run the local inventory with:

```bash
python3 scripts/instagram_readiness_gate.py
```

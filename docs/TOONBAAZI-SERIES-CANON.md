# TOONBAAZI — Series Canon

`toonbaazi/truth.json` is the single entry point. “Series Canon” is the rulebook; “Selected Version B” is the one active EP01 script. Internal schema/revision numbers are not competing creative versions.

## Source hierarchy

Drive originals are immutable evidence. Their IDs and checksums live in `toonbaazi/dna/drive-source-manifest.json`; working rules live in versioned repository files. `TOONBAZI_LONG_FORM_MASTER_USER_ORIGINAL.py` is the format/character foundation. Archived 60-second material is non-canonical.

Verify an owner-exported source pack without changing the repo:

```bash
python scripts/toonbaazi_sources.py /path/to/export
```

Add `--import-verified` only to copy files whose SHA-256 exactly matches. Existing changed locked files are never overwritten.

## Production truth

- Main episodes are strictly 300–600 seconds; practical center is 420–510 seconds.
- A plan, proposal, Drive draft, rendered file, and publish-ready episode are different states.
- Publish readiness requires owner approval, rights evidence, animated/lip-synced render QC, story QC, and release gates.
- Shorts are derived only after a finished main episode.

## Canon and recovery

Run `python scripts/toonbaazi_truth.py --verify` for the under-one-second authority/score/proof check. Run `python scripts/toonbaazi_validate.py` for the deeper structural audit. The resulting canon digest changes whenever a governed input changes.

Recovery order: restore repository; verify manifest; restore owner-exported source pack by checksum; run validator and tests; run `python main.py autopilot`; inspect separate technical-health and production-readiness dashboard panels. External publishing remains fail-closed.

## Creative intelligence

The 100M language is an ambition standard, never a view guarantee. `creative-constitution.json` converts the owner direction into enforceable selection rules: explore widely, combine narrowly, reject copying, preserve Khattri privacy, and never weaken the ensemble to flatter the flagship character.

Run a deterministic structural battle:

```bash
python scripts/toonbaazi_battle.py tb-s01e01 --count 200
```

The battle explores 100–200 combinations and keeps at most ten diverse options. Its score is explicitly `structural_preflight`, capped at 84 before human evidence. It never predicts views, performed humour, acting quality, or artistic greatness. EP01 explored 200 options. The showrunner recommends candidate `276c53e059d79e2e`, preserving the authoritative Wi-Fi romance misunderstanding while giving Golu the emotional payoff and keeping Khattri consequential without a compulsory mastermind victory. This recommendation is not owner-approved canon.

## EP01 production package

The one active script is `toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md`: the owner-selected Version B with an 8:30 production revision. Its current deterministic active package contains 14 scenes, 42 planned shots, 47 cues, 49 scratch subtitle events and 63 uncreated asset requirements. V1 and Version A are inactive comparison evidence only; no duplicate `script-v2.md` exists. These are planning counts, not evidence of recorded dialogue, reviewed subtitles or completed assets.

Planning is ready, quality is not proven. It cannot become release-ready until independent originality review, spoken table read, animatic review, asset rights, current platform-policy review, render QC and owner story/publish approval exist.

Backtesting uses only hypotheses timestamped before publication and owner exports or official API observations:

```bash
python scripts/toonbaazi_backtest.py
```

It reports `waiting-data` rather than inventing confidence when no eligible sample exists.

## Brand and performance

`TOONBAAZI ULTIMATE EXTREME GOD TIER` is the exact owner-selected repository-canon name. That is not trademark clearance: search confusion, handles, domains, trademark review, spoken recall and international pronunciation must pass before final lock. Khattri is owner-inspired fiction, not a documentary; private biography and recordings require explicit approval. Wardrobe can change by story while recognition anchors remain stable. Regional accents require authentic review and identity itself is never the joke.

## Files

- `toonbaazi/creative-constitution.json`: owner vision, quality ladder, privacy and hard rejects.
- `toonbaazi/creative-agents.json`: independent showrunner, craft, safety and red-team responsibilities.
- `toonbaazi/reference-lessons.json`: impact-only reference boundaries and transformation test.
- `toonbaazi/brand.json`: working Toonbaazi brand architecture and clearance gates.
- `toonbaazi/series-canon.json`: owner-named active canon; legacy Hybrid V1 is historical measurement evidence only.
- `toonbaazi/characters.json`: silhouette, motive, flaw, performance modes, costumes, relationships, and arc.
- `toonbaazi/episodes.json`: season registry. Proposals are explicitly unapproved.
- `toonbaazi/development/tb-s01e01-battle.json`: reproducible 200-option EP01 structural battle.
- `toonbaazi/production/battle-lab.json`: exploration dimensions and evidence cap.
- `toonbaazi/production/visual-bible.json`: cinematography, Indian texture and animation minimum.
- `toonbaazi/production/voice-bible.json`: original performance, consent, accent and table-read rules.
- `toonbaazi/production/audio-bible.json`: dialogue, ambience, original music/SFX rights and mix receipts.
- `toonbaazi/production/localization-accessibility.json`: subtitles, future dubbing and accessibility review.
- `toonbaazi/production/learning-loop.json`: leakage-resistant analytics learning contract.
- `toonbaazi/production/policy-matrix.json`: dark-comedy and release review risks.
- `toonbaazi/production/completeness-matrix.json`: owner-vision coverage and honest evidence state.
- `toonbaazi/production/continuity-ledger.json`: open/payoff threads.
- `toonbaazi/production/pipeline.json`: animation, lip-sync, QC, and delivery contract.
- `toonbaazi/production/packaging-experiments.json`: honest one-variable experiment log.

# Toonbaazi Hybrid V2 operating blueprint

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
- The paused legacy dark-psychology bank never counts as Toonbaazi inventory.

## Canon and recovery

Run `python scripts/toonbaazi_validate.py`. It verifies source declarations, Hybrid V2, character uniqueness fields, story architecture, rolling ensemble balance, continuity, and production pipeline. The resulting canon digest changes whenever any governed input changes.

Recovery order: restore repository; verify manifest; restore owner-exported source pack by checksum; run validator and tests; run `python main.py autopilot`; inspect separate technical-health and production-readiness dashboard panels. External publishing remains fail-closed.

## Files

- `toonbaazi/hybrid-v2.json`: measured working DNA.
- `toonbaazi/characters.json`: silhouette, motive, flaw, rhythm, comedy, relationships, and arc.
- `toonbaazi/episodes.json`: season registry. Proposals are explicitly unapproved.
- `toonbaazi/production/continuity-ledger.json`: open/payoff threads.
- `toonbaazi/production/pipeline.json`: animation, lip-sync, QC, and delivery contract.
- `toonbaazi/production/packaging-experiments.json`: honest one-variable experiment log.

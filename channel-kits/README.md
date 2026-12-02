# Non-CH1 channel kits

This folder contains one independently described production kit per channel:

- `ch2/kit.json` — Toonbaazi / CH2
- `facebook/kit.json` — CH2-only Facebook presentation remix
- `ch3/kit.json` — standalone disclosed-AI CH3 Research Desk
- `instagram/kit.json` — Instagram's separate disclosed-AI identity

CH1 is deliberately excluded because the owner said it is already live and must not be touched. These manifests map the existing production roles, code entrypoints, source boundaries, security gates, scheduler and publishing contract; they do not copy the CH1 implementation or claim that a role is complete just because it has a name.

## Run the read-only audit

```bash
python3 scripts/channel_kit_operations_gate.py
```

The command has no network access, reads no credential values and makes no writes. Exit code `0` means the kit contracts are structurally valid. Each kit still reports its own operational blockers, and `READY` is never inferred from a config file, readiness score, draft JSON or video manifest alone.

The scheduled workflow `.github/workflows/non-ch1-channel-kit-operations.yml` runs that same audit every six hours and adds its factual blockers to the GitHub run summary. It is **not** a content producer, publisher, durable host, or proof of 24/7 uptime. GitHub schedule triggers are best-effort.

## Safety and identity boundaries

- CH2 has its own Toonbaazi story, identity, exact-asset rights gate, owner control gate and channel-bound YouTube publisher. The current rights, branding and sample-clip checkpoints remain blocking; this kit never completes them.
- Facebook can only use CH2 assets. It must wait for exact CH2 clearance and a hash-bound source-release receipt, then make a visibly distinct Facebook-native edit. It cannot use CH3 or Instagram content and cannot bypass CH2 rights.
- CH3 remains a standalone disclosed-AI research desk with its own voice/rights identity. Its citation-coverage gate verifies fresh HTTPS source snapshots, hashes and claim references only; it is not a truth oracle or independent fact-check. A live trend feed, independent fact-check authority and CH3-specific YouTube publisher are still missing.
- Instagram keeps its separate persona and disclosure policy. Its current posting script only queues locally; a real rendered Reel, exact-asset rights ledger, Meta account binding and authorized publisher are still required.
- External publishing is off by default in every kit. No owner credentials or tokens belong in these manifests or in Git.

## What “ready for 24/7” still means

A scheduler definition is only one part of readiness. For each channel, the production artifact, QC/rights receipts, channel-specific publisher and credentials, authorized account binding, durable host, and fresh independent heartbeat must all exist before live 24/7 operation can be claimed. This repo currently does not have independent runtime/heartbeat proof for these four channels. The read-only gate calls that out instead of painting a false green score.

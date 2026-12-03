# Non-CH1 channel kits

The One Roof entrypoint is [`docs/MASTER-CONTROL-PANEL.md`](../docs/MASTER-CONTROL-PANEL.md); its read-only GitHub Actions summary covers all six units while these manifests remain separate.

This folder contains one independently described production kit per channel:

- `ch2/kit.json` — Toonbaazi / CH2
- `facebook/kit.json` — CH2-only Facebook presentation remix
- `ch3/kit.json` — standalone disclosed-AI CH3 Research Desk
- `instagram/kit.json` — Instagram's separate disclosed-AI identity

CH1 is deliberately excluded from these non-CH1 kit manifests because its existing owner-controlled workflow lane must stay separate. CH1 is still included in the shared One Roof pillar roster as a protected, status-only lane: the report may show run metadata for five fixed CH1 workflow names. Those API reads use the report job's Actions `read` grant; the job also has `contents:read` to load the report code. It does not read CH1 workflow definitions, logs, artifacts, channel files, media, or secrets; it does not dispatch or modify them. A recent successful run is not evidence that CH1 is live, ready, or publishing. These manifests map the four non-CH1 production roles, code entrypoints, source boundaries, security gates, scheduler and publishing contract; they do not claim that a role is complete just because it has a name.

## Parent system map and read-only audit

`config/supreme-v1-architecture-map.json` records the requested five-entertainment-plus-trading-pillar target and a 26-control security inventory. These are target definitions, not proof that 26 controls are deployed. The current repository has 12 runtime-agent names and 22 creative-agent names (34 configured names, not 36 live workers); Instagram and Trading also conflict with existing locked canon. The map does not override those owner rules.

Run the combined, read-only inventory with:

```bash
python3 scripts/supreme_v1_system_audit.py
```

It reads the architecture/kit contracts and shared canon registry read-only, and enumerates CH1 workflow filenames only. It does not open CH1 workflow/source contents or credential values and makes no external API calls, publishing, or trades. Exit code `0` means the inventory ran correctly, not that the system is operationally ready.

## Run the channel-kit audit

```bash
python3 scripts/channel_kit_operations_gate.py
```

The command has no network access, reads no credential values and makes no writes. Exit code `0` means the kit contracts are structurally valid. Each kit still reports its own operational blockers, and `READY` is never inferred from a config file, readiness score, draft JSON or video manifest alone.

### Preparation is separate from activation

The audit reports `preparation_state` separately from `activation_state`. A missing social account or platform binding does **not** prevent building and checking that channel's isolated local kit. `PREPARED_FOR_PLATFORM_SETUP` means only that the local kit has no remaining implementation gaps; it does not mean the account exists, is connected, or can publish. `PREPARATION_IN_PROGRESS` identifies local kit work still missing. `activation_state` remains `NOT_LIVE` while operational requirements are unmet, and the existing rights, canon, identity, and owner-control rules are not bypassed to make a kit look ready.

Trading stays in the One Roof inventory as a locked status lane only. No trading strategy, financial data, credentials, queue, or execution path is prepared or accessed; `CANON-FINANCE` remains in force. This separation lets the content kits be prepared in parallel without treating an absent account as permission or a blocker for local engineering.

The scheduled workflow `.github/workflows/non-ch1-channel-kit-operations.yml` runs that same audit every six hours and adds factual blockers plus allowlisted CH1 run-metadata status to the GitHub summary. CH1 status uses read-only GitHub Actions metadata calls; existing workflow definitions remain outside the audit, and no CH1 workflow is executed or dispatched by the shared roof. The workflow is **not** a content producer, publisher, durable host, or proof of 24/7 uptime. GitHub schedule triggers are best-effort.

## Safety and identity boundaries

- CH2 has its own Toonbaazi story, identity, exact-asset rights gate, owner control gate and channel-bound YouTube publisher. The current rights, branding and sample-clip checkpoints remain blocking; this kit never completes them.
- Facebook can only use CH2 assets. It must wait for exact CH2 clearance and a hash-bound source-release receipt, then make a visibly distinct Facebook-native edit. It cannot use CH3 or Instagram content and cannot bypass CH2 rights. Its posting script is read-only by default; `QUEUE_LOCAL_ONLY` can create a local record after all gates pass, never a Meta post.
- CH3 remains a standalone disclosed-AI research desk with its own voice/rights identity. Its citation-coverage gate verifies fresh HTTPS source snapshots, hashes and claim references only; `scripts/ch3_independent_review_handoff.py` prepares a reviewer packet but does not fact-check it. The local kit is structurally prepared even without a channel account; a live trend feed, independent fact-check authority/receipt and CH3-specific YouTube publisher are still missing.
- Instagram keeps its separate persona and disclosure policy. Its current posting script only queues locally after an explicit `QUEUE_LOCAL_ONLY` request; the default is read-only. A real rendered Reel, exact-asset rights ledger, Meta account binding and authorized publisher are still required.

The Facebook and Instagram local-queue controls are not publishing permissions. No API call, remote post, or account mutation is available in either script.
- External publishing is off by default in every kit. No owner credentials or tokens belong in these manifests or in Git.

## What “ready for 24/7” still means

A scheduler definition is only one part of readiness. For each channel, the production artifact, QC/rights receipts, channel-specific publisher and credentials, authorized account binding, durable host, and fresh independent heartbeat must all exist before live 24/7 operation can be claimed. This repo currently does not have independent runtime/heartbeat proof for these four channels. The read-only gate calls that out instead of painting a false green score.

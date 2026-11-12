# Bridge Static Review and New Direction — 2026-11-12

## Straight answer

The old bridge is **not** the product direction. It was reviewed once to salvage defensible engineering ideas and close its security/revival risk. Current effort stays on the new Toonbaazi repository-native system.

## What was inspected

Static, non-executing review covered:

- trashed `BRIDGE-LAPTOP` and all 17 direct children;
- both historical `arena-chat-bridge` variants;
- current/older `bridge.js` source;
- `install.ps1`, `dpapi.ps1`, `CONNECT.txt`, and historical README;
- legacy `autopilot.py` and `omnitude_bridge.py` as source text;
- Dropbox active search, which returned no Bridge match.

Secret, credential, token, private-key, and encrypted-vault contents were not opened. Nothing was restored or executed.

## Good ideas worth keeping

1. Exact command allowlist.
2. Short command expiry and clock-skew checks.
3. Idempotency/replay ledger.
4. Expected-previous-state check before mutation.
5. Atomic local state writes.
6. Single-instance polling/locking.
7. Privacy-minimal result receipts.
8. Local DPAPI CurrentUser concept for a future owner-device product, if endpoint policy and owner consent ever permit it.
9. QC-before-release and quarantine-on-failure as abstract pipeline rules.

## What is rejected

- Drive as a command mailbox.
- `youtube.force-ssl` metadata writes from a background bridge.
- Three OAuth grants and multi-account token collection.
- One-minute Windows scheduled polling.
- PowerShell `ExecutionPolicy Bypass` launch paths.
- Babloo and retired channel render/upload routes.
- Automatic dependency/model downloads inside a production cycle.
- Upload fallback behavior after a failed long-form upload attempt.
- Revenue/RPM assumptions and shorts-compilation logic.
- Generic trending presented as niche intelligence.
- Any private signing key, old token, old credential or vault bundle.

## Newly applied to the current system

The safe parts were rebuilt—not copied—as a repository-native operator command gate:

- module: `autopilot/command_gate.py`;
- contract: `config/operator-command-contract.json`;
- protected endpoint: `POST /api/run`;
- only action: `safe_cycle`;
- requires exact command ID, ISO timestamps, maximum ten-minute lifetime, expected `external_publish=false`, empty payload, and one-time atomic claim;
- continues to require the existing random per-process `X-Control-Token`;
- no Drive mailbox, OAuth, laptop task, cloud mutation, credential access, publishing, trading, or permanent deletion.

This gives the new system the old bridge's strongest safety mechanics without restoring its transport, identities, credentials, or publishing power.

## Why inspect old material at all?

Only for three bounded reasons:

1. make sure unsafe execution cannot return;
2. recover unique project evidence or generic engineering lessons;
3. avoid rebuilding a solved safety mechanism badly.

That review is now closed unless new evidence appears. Repeatedly re-reading old files would be wasted work and would distract from EP01 production.

## Current 100/100 truth

- Repository bridge hardening can be tested to 100% of its defined local contract.
- Overall Toonbaazi cannot honestly be called 100/100 yet: performer consent/table read, animatic, final asset rights, final render QC, owner approval, and external publishing authorization remain real-world gates.
- Those gates cannot be manufactured by code or bypassed by permission.

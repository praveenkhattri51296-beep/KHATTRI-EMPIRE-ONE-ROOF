# Bridge ↔ Kit continuity map

Status: evidence-linked engineering record; **not** a claim of live device access, and not an install/run instruction.

## Owner report and previous-agent gap

The owner says the laptop bridge and its key were already created and used for the earlier live/automatic workflow, while a separate agent produced the laptop kit. Record that as owner-provided history. The repo/provider evidence now available does not show those two paths connected: it shows bridge artifacts and kit artifacts side by side, but no authenticated key hand-off, no live bridge session, and no bridge agent launched by the kit's 24/7 start script. The earlier handoff confused “bridge code/key exists” with “bridge is connected to the current kit and proven live.”

## What the files actually chain together

| Layer | Evidence | Capability proven | Not proven |
|---|---|---|---|
| Existing user-reported bridge key | Owner report; cloud metadata also shows an active `BRIDGE-LAPTOP` folder containing files named `bridge-private-key.pem`, `public-key.pem`, and old bridge/token artifacts | A key artifact/folder exists by report/metadata | Key contents, exact key lineage, permissions, laptop possession, current validity, or relationship to the kit. Secret bytes were not opened or copied. |
| Retired legacy bridge | Quarantine record and static review identify the old `bridge.js` / `autopilot.py` / installer family; prior review found upload-capable legacy code and unsafe persistence/bypass paths | This is legacy material requiring isolation | Safe to run, or the owner's new key belongs to it. Do not revive it or use its private key in the kit. |
| Current portable verifier | `bridge/ch1-verifier-v10/` is a user-run, read-only YouTube channel verifier. Its README says owner consent is required; it is not a remote laptop bridge and is not a publisher. | Local verifier behavior in source and tests | That the owner ran it on this laptop, that an OAuth receipt is fresh, or that it connects to the kit. |
| Kit bridge inventory agent | `kit-source-v11.23/bridge_device_agent.py` is a bounded local metadata inventory agent; default mode does not read file contents. The `--hash` option does read allowed file bytes for hashes. `5-RUN-BRIDGE-DEVICE-AGENT.cmd` launches both metadata and hash modes and explicitly says to upload the manifest by hand. | The source/package contains a local inventory tool | A key-based session, autonomous Drive upload, or 24/7 agent operation. |
| Kit 24/7 launcher | `1-START-LIVE-24X7-CORE-V11.cmd` launches worker, updater, runtime mirror, nightly status, and scheduler. It does not launch `bridge_device_agent.py` or the manual bridge command. | Source-level auto-start/watchdog for those kit components | Windows task registration, live process health, or bridge connectivity on the laptop. |
| Owner-approval bridge contract | `config/laptop-owner-approval-bridge-contract.json` and `bridge/ch1-verifier-v10/verifier.py` explicitly hold live readiness at zero unless device identity and an outbound session are verified. | Fail-closed policy intent | Installed agent, pinned Owner public-key fingerprint, authenticated device, or a working live session. |
| v11.30 kit candidate | Drive package root has one corrected v11.30 ZIP and SHA index. Builder self-check and isolated apply/rollback passed. | Candidate package integrity and updater compatibility in a disposable fixture | Drive Desktop receipt, laptop application, startup, or a healthy bridge session. |

## Key-safety and cleanup decision

Read-only Drive metadata confirms the active `BRIDGE-LAPTOP` folder and both key-file entries each have exactly one permission: the owner account. The public `public-key.pem` (113 bytes) was read because it is public material; OpenSSL parsed it as Ed25519. SHA-256 of its DER public-key encoding is `245a6d8548d74827da80d0a22a35998fe377f0063fcc5e82f6e0d71a90c9618d`. This is now recorded as the **candidate public-key fingerprint** matching the owner's description of an existing bridge key. It is not yet a code-pinned trust anchor: the kit and verifier do not reference it, and the private key's bytes were not read, copied, matched, or used. This records the chain without pretending a key-to-device binding has been made.

The same cloud folder contains private-key-named material and retired bridge/token artifacts. Because the owner says this bridge key is an important existing asset, it was not deleted, moved, copied into the kit, or used to authenticate anything. File-level metadata is owner-only, but filename/permission evidence alone cannot establish that the private key resides safely on the laptop or that this is the active protocol key. Keep the folder preserved and isolated; do not reuse the legacy private key until provenance, local custody, and intended protocol are established. This is not a claim that the key is compromised.

No other same-named runtime/bridge copy is automatically disposable. No bulk delete or folder consolidation is authorized by similarity of name/version alone.

## Correct combined-chain status

1. **Bridge source/key:** exists by owner report and metadata, but the key-to-device-to-current-kit binding is unverified.
2. **Kit source/package:** v11.31.0 is built from commit `78d205d`, uploaded to the kit sync root, and passes SHA-index verification plus isolated apply/rollback.
3. **Composition:** not implemented as a live bridge. The 24/7 launcher does not call the inventory agent; the current inventory command is manual and does not use the reported key.
4. **Laptop runtime:** unverified. Drive status records conflict on kit version and point to stale/degraded heartbeat/mirror data; timestamps also include future-dated provider values relative to the trusted session date.
5. **Publishing:** remains disabled/unauthorized. Bridge key possession is not Owner identity proof and must not unlock publishing or arbitrary remote execution.

This continuity record corrects earlier agent handoffs: **“bridge key created,” “kit built,” “package uploaded,” and “bridge live with kit” are four different states.** Only the first three have some supporting evidence; the fourth has not been demonstrated. No user restatement is needed; continue from this chain and preserve the key material without reviving unsafe legacy code.

## v11.31 inventory privacy hardening
A metadata-only inspection found the legacy inventory agent's denylist matched `.pem` but not suffixed legacy names such as `old-bridge.key.txt` and `old-tokens-full.json.txt`, and it did not exclude the whole `BRIDGE-LAPTOP` directory. Hardened the agent to exclude `.key`, token/credential/secret name patterns, and the `BRIDGE-LAPTOP` directory before traversal. Added tests proving legacy key/token/credential entries and the whole legacy folder are omitted while a harmless metadata candidate remains visible. This is a data-minimization repair; it does not connect the key or enable a live bridge. The explicit manual upload instruction and no-key-usage remain. Full local suite: 1,484 passed, 3 skipped, 1,419 subtests. Builder self-verification and disposable v11.24→v11.31 apply plus rollback passed. ZIP SHA-256 `42f43fbaadfe1149e786a88824cb2bc0004e16a9df9b93e9dfa2694e97036a0f`; Drive ZIP ID `18Bmdh4JigIt0YiW-2h5KjQxlXR2jUEQ8`, SHA-index ID `16vIMIUBaXTXjQmvkX4FpxP1Gn6Wo9W1l`; Drive size/MD5 match local. This makes the package available to sync clients, not proof of laptop receipt/install or GitHub CI.

## Post-upload updater observation
The versioned runtime's Drive updater status now records `current_version=11.30.0`, `last_applied` 11.29→11.30, and candidate list through v11.30; it does not list v11.31. This status timestamp is 2026-11-23T14:00:50Z, earlier than the v11.31 upload metadata (14:01:36Z), and both are future relative to the trusted session date 2026-11-21. Therefore this is a cloud-reported v11.30 application claim, not current independently verified laptop proof; v11.31 has not yet been observed by the updater report. The canonical runtime remains a separate stale v11.17 record. Keep claims bounded until a fresh, consistent device heartbeat and matching kit version are evidenced.

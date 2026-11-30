# Bridge ↔ Kit continuity map

Status: evidence-linked engineering record; **not** a claim of live device access, and not an install/run instruction.

## Current resume distinctions and existing alternate path

Owner explicitly reports Windows laptop ON,Wi-Fi ON,24/7available;do not repeatedly ask to power on or reinstall. This is Owner-attested availability,not a fresh authenticated session observation. Static contract flags and GitHub runner-list403cannot establish laptop outage or negate prior operation.

An already implemented alternate observation surface is the existing worker's read-only phone PWA at `/phone` with `/live-readiness.json`,served over an existing reachable Wi-Fi/Tailscale connection. See `tests/test_phone_pwa_bridge_v1139.py` and `deployment/ch1_ch2_worker/worker.py`. This is not a new transport,GitHub-hosted workflow or remote repair shell;POST is refused and missing/stale status stays UNKNOWN. The sandbox has not established that device route and must not invent a hostname,probe arbitrary private networks or claim its fixture server is the Owner laptop. Existing mirror binding/capture and read-only PWA are distinct components to reconcile,not evidence that key-based remote execution already works. Focused PWA/bridge-contract/inventory-safety/resume/routing77PASS128subtests1.50s;these are synthetic/local tests,not live device observations. Preserve existing deployment and keys;no duplicate runner or public inbound listener needed for this observation surface.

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

## Follow-up Drive tree cross-check (2026-11-23 provider observation)
A fresh Drive listing confirms the sync root contains a v11.31 ZIP, SHA index, and extracted folder. The extracted folder has a nested `Khattri-Sovereign-Core-v11` directory; its root listing has 19 entries, including the top-level scripts, `VERSION.json`, and `app`/`runtime` subfolders. The `bridge_device_agent.py` entry (Drive ID `1d3mQTbaowU2Akb5E4OkU69CRSB7oionN`) is 8,017 bytes with Drive MD5 `55b4b0727bc7aeaa275e7c19659d656f`, exactly matching the local v11.23 agent, not the v11.31 ZIP manifest agent (SHA-256 `38b3165caaa307ea0825129771edfbdba0ea457a18e7eb1162a0104f4a6b8c81`). The ZIP manifest claims 40 payload files; the top-level listing includes nested subfolders, so this listing alone does not establish the complete recursive extraction, but it does establish the bridge-agent mismatch. Do not treat the extracted folder as a verified v11.31 install, overwrite it, or delete it without a preservation plan.

A clean-worktree rebuild of v11.31 from commit `78d205dfccc33228742804ed14afea5d7400d011` produced a distinct ZIP of 415,624 bytes, SHA-256 `cebf70629de513789f9e7ffa5fa89f6f95d094475a1b42556b851306fdfbe387`; its bridge agent matches the manifest. It remains a local candidate and has not been uploaded or applied. Local tests in the current repository passed 1,484 with 3 skipped and 1,419 subtests; this does not establish GitHub Actions success. PR #184 remains open/unstable at `688bc87`; its latest Creator Control Plane run failed before job steps (the provider logs were unavailable), so no runner-side test evidence came from that run. As before, package correctness, Drive availability, device installation, live bridge, and publishing authorization remain separate gates.

## Dropbox home consolidation (2026-11-23)
Created the read-first navigation index at `/TRILL-IMMORTAL-ECOSYSTEM-BRAIN/00-READ-ME-FIRST-AUTHORITATIVE-HOME-INDEX.md` and placed the clean candidate trio under `/TRILL-IMMORTAL-ECOSYSTEM-BRAIN/05-MULTI-PROJECT-ECOSYSTEM/00-KHATTRI-LAPTOP-24X7-CORE-V11/00-V11.31-CLEAN-REBUILD-78D205D/`. Dropbox ZIP ID `id:n8Xhts0JH7UAAAAAAAAEnA` is 415,624 bytes; downloaded bytes match local rebuild SHA-256 `cebf70629de513789f9e7ffa5fa89f6f95d094475a1b42556b851306fdfbe387`. The ZIP's `bridge_device_agent.py` matches its embedded manifest SHA-256 `38b3165caaa307ea0825129771edfbdba0ea457a18e7eb1162a0104f4a6b8c81`. README and SHA index were uploaded alongside it; Dropbox listing reports no explicit shared members on these files and no public shared link on the candidate folder. This was the selected package candidate in Dropbox, not a laptop install. The updater report's recorded `sync_dir` is `G:\\My Drive\\00-KHATTRI-LAPTOP-24X7-CORE-V11`; no Dropbox-to-updater sync was proven at that observation. The initial Drive pair was later moved intact into `ARCHIVE/OLD_VERSIONS` and replaced in the sync root with the hash-matched Dropbox candidate; see Drive updater staging repair below. The extracted tree was preserved. No device receipt or live 24/7 state was created by this organization step.

### Drive updater staging repair
The updater source declares a strict filename pair `Khattri-Sovereign-Core-v11.X-Laptop-Kit.zip` + `SHA256-KIT-V11.X.txt`, scans the Google Drive Desktop sync subtree, requires the manifest version to match the filename and performs a reversible backup/swap/health-check rollback; its candidate scanner skips `archive/`. The sync-root v11.31 ZIP/index pair previously in Drive was moved (not deleted) to the existing `ARCHIVE/OLD_VERSIONS/` folder, then the byte-verified Dropbox candidate was staged under the exact v11.31 filenames in the watched Drive folder. New ZIP ID `1KoLfmK3R5iqGH6q23PRHLaDt8P30v-fb`, size 415,624, Drive MD5 `72d4e0b0aa91476f9100c92380d65242`, matches local MD5; SHA index ID `1vaeEtv03LY6Bdt8ArqCoImgXeIuR7oAY`, size 9,580, Drive MD5 `ec66bed87923012c285f05db9b26e1b5`, matches local. Each new file's Drive permissions list contains only the owner. Listing the watched folder shows exactly one v11.31 ZIP/index pair; listing `ARCHIVE/OLD_VERSIONS` shows the original pair preserved there. This repairs updater staging and removes same-version ambiguity without deleting the old package. The updater status record remains pre-staging (`current_version=11.30.0`, candidates through 11.30, uploads 0); it must be treated as stale until a fresh device-generated receipt confirms sync/apply/health. No installation or live bridge is asserted.

Additional recursive folder listings show the extracted tree is not a clean extraction of only the 40-file manifest: `app/config` alone has 37 immediate entries; `app/scripts` has 28 immediate files versus the manifest's 20 listed script files, including extras such as `alert_hook.py`, `kit_version.py`, `laptop_24x7_worker.py`, and `laptop_secret_candidates.py`; `app/deployment` contains a nested worker directory; and `runtime/scratch` is empty. These counts are not a full recursive inventory (pagination was checked and the returned listings were complete for those queried folders), but they confirm the folder also holds additional legacy material. It was not modified or deleted; keep the ZIP as the clean package boundary and treat the extracted folder as mixed/unverified until a full ownership-aware inventory and recoverable cleanup plan exist.

## Latest PR runner gate
At PR head `07e2382e23d5d7ada182e86da8a038de787197a0`, pull-request run `45215994225` failed in `scoped-pr` and `scoped-final`; pull-request-target run `45215988514` failed in `scoped-target-metadata`. GitHub annotations on all three say the job was not started because recent account payments failed or the spending limit must be increased. All had zero steps; no Actions tests ran. This is an account billing gate, not a test failure. The billing-aware local watcher remains active in the sandbox and only retries eligible `pull_request` failed jobs after its six-hour backoff; it never retries `pull_request_target`. This sandbox process is not durable 24/7 infrastructure.

## Post-staging device/status cross-check
After the clean v11.31 pair was staged in the Drive sync root, the Drive updater receipt still reported `current_version=11.30.0`, candidates only through 11.30, and `uploads_performed=0`, with its last update at 2026-11-23T14:00:50Z. The heartbeat entry reports runtime/supervisor version 11.23, supervisor `degraded`, executor `report_missing`, legal hook `BLOCKED_CONSENT`, publish authorization false, and runtime mirror proof missing; its Drive metadata modified time is 2026-11-22T14:30:48Z. The mirror receipt reports source v11.23 to destination v11.17, `secrets_copied=0`, last pass 2026-11-23T14:05:10Z. These provider timestamps are later than the trusted session date (2026-11-21), so freshness is not established; they do establish the status records disagree with each other and none verifies v11.31 installation. The laptop bridge contract gate still reports no remote access and live bridge readiness 0. Do not edit any status JSON to simulate an install; wait for an authentic device-generated receipt.

## Owner-approved persistent Actions runner — installation pending

Owner approved a persistent runner service with automatic restart and no routine
registration prompts. Screenshot `IMG_5852.png` shows the repository Settings →
Actions → Runners page saying **There are no runners configured**. This directly
observes repository registration state; it does not invalidate the separately
reported laptop bridge or establish that the laptop is offline.

Deployment constraints for the existing CI, not a second bridge:

- Preserve current hosted routing until Linux compatibility and isolated local
  execution are verified. The control-plane uses Ubuntu and Bash; a Windows label
  is not a compatible replacement. Prefer a dedicated Linux VM without personal
  drive/shared-folder mounts, host credentials, or administrator access. WSL alone
  must not be represented as isolation from the Windows owner files.
- Registration uses a short-lived GitHub runner-registration token **locally**.
  Never embed it in an Owner signature, ZIP, Drive file, workflow, log, or chat.
  The subsequently registered runner keeps its own credentials locally under
  restricted permissions. Neither the token nor those credentials prove Owner
  publishing authorization.
- Persistent service under a dedicated unprivileged account, automatic restart
  and boot startup are the target. Registration/service installation has not
  occurred in this session. Do not claim a Windows-native or Linux-VM service
  exists merely because these instructions exist.
- Before routing any work, pin the intended repository and runner labels, limit
  workflow/token permissions, and verify trusted-job isolation. Do not send
  arbitrary PR/fork code or `pull_request_target` checkouts to the Owner laptop.
  Existing multiple event types mean a blanket `runs-on: self-hosted` replacement
  is not an acceptable migration. A persistent personal-machine runner is not
  safe for untrusted jobs merely because fork approval is enabled.
- Verify one bounded trusted job, source identity, service restart, no publishing
  authority, and log redaction before sustained observation. CI service health,
  content automation, bridge health and actual 24-hour uptime are distinct.

Current blockers are technical, not missing Owner consent: this integration's
runner API returns403 and this session has no authenticated execution channel to
the laptop. No credentials were requested, service installed, workflow rerouted,
package auto-consumed, or PR merged by recording this approval. Do not ask the
Owner to approve the same permanent-service design again on the next run.

## Owner-only one-time pairing tool (2026-11-30, branch `arena/3afb2d07-youtube-uploader`)

**Why:** the Owner asked whether this session could run local commands on the Windows laptop and configure the one-time pairing there. It cannot: this session is a Linux sandbox with no device access. Per the Owner's fallback ("build it from the old bridge or Drive"), the pairing ceremony was built as a portable tool the Owner runs on the laptop.

**Built (repo-only, nothing ran on any laptop):**

- `bridge/owner-pairing/bridge_pair.py` — stdlib + system `openssl` only, Python 3.11+. Steps `--init` (fresh device Ed25519 key in `pairing-state/.secure/`, never printed or copied), `--request` (one-time code, bounded TTL), `--approve` (Owner signs with `owner-priv.pem`; only OpenSSL reads the key; the Owner must echo the on-screen device fingerprint; the supplied key must equal the pinned trust anchor), `--confirm` (verify against the pin, bind device/contract/scope/nonce, ≤300 s lifetime, consume the code, secret-free receipt), `--session` (≤900 s token stored only as SHA-256), `--revoke`, `--status`. Kill switches `STOP` / `PAUSE.flag` / `runtime/SECURITY-HALT.flag` at `--kit-root` block request/confirm/session; revoke always works. State refuses to live inside a Git work tree. No socket, listener, port, Drive mailbox or shell exists in the file (asserted by test over the import set and over every `subprocess` argv).
- `bridge/owner-pairing/START-PAIRING.cmd` — CMD-only launcher (no PowerShell, no Admin, no install), CRLF, auto-detects the canonical/legacy kit root.
- `bridge/owner-pairing/README.md` — Owner steps; keep the folder OUTSIDE the installed kit (integrity guard treats unlisted in-kit files as planted) and point `--kit-root` at it.
- `tests/test_owner_pairing.py` — 32 tests, real OpenSSL, throwaway Owner key patched in-process only (the tool has no trust-anchor switch by design). Covers happy path, replay, tampered signature, rewritten payload, other-device approval, wrong owner key, key-inside-state, kill switch, session hash/expiry, revoke, pins, no-network.

**Trust anchor and contract binding:** the pinned Owner key is the already-approved public-only Drive `owner-pub.pem` (ID `1Gxp7CT8kKUqiPgXSW73LKkfI4A5pC3k3`), the same SPKI `scripts/ch1_launch_schedule_gate.py` pins (SHA-256 `ee12470236469167776609715b84f9f696f962db0ad0613b04628b3b34c00a94`). The approval is bound to `contract_sha256` `20737f476cd2c9087e66ec4787887f0780d940f6198cbba4b2a3638d77599010` of `config/laptop-owner-approval-bridge-contract.json`, byte-identical to the kit mirror; drift refuses. The original main-branch pin was `80bac951…f7e19`; the PR218 base-sync updated it after verifying that the only contract difference was the explanatory `truth` text, with permissions and security requirements unchanged. The retired `BRIDGE-LAPTOP` code and its private key were not read, reused or revived; only the Ed25519 pattern carries forward.

**Not done / not claimed:** no laptop run, no device observation, no transport or live session (`transport: NONE_PAIRING_ONLY`), no contract flag flipped, no Drive/Dropbox change, nothing from the protected vault read. A live bridge still needs a separately reviewed outbound relay that verifies the receipt and the three read-only verbs; the receipt alone reaches nothing. The new paths are not in `SCOPED_PATHS`, so the scoped PR lane cannot validate them without a bootstrap (control change) or an Owner-direct merge. CI remains billing-gated per earlier records; evidence here is local.

**Local verification:** `tests.test_owner_pairing` 32/32; with `test_laptop_bridge_contract`, `test_bridge_device_agent_safety`, `test_ch1_verifier_v10`, `test_kit_v1123`, `test_kit_epoch`, `test_config_safety`, `test_control_plane_coverage_gate`, `test_laptop_runtime_mirror_routing`, `test_phone_pwa_bridge_v1139` → 217/217 OK. `hygiene_gate.py` `ok: true`; `laptop_bridge_contract_gate.py`, `laptop_wipe_readiness_gate.py`, `control_plane_coverage_gate.py` all `failures: []`.

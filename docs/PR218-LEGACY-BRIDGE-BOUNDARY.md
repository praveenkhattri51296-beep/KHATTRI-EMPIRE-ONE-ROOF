# PR218 — legacy laptop bridge and V1 boundary

## What was actually observed

A read-only Drive filename search returned a legacy `BRIDGE-LAPTOP` folder and project artifacts. No private-key or credential contents were retrieved. The native Drive document `00-STORAGE-JUNK-CLEANER-AND-LAPTOP-BRIDGE-ENGINE`, created on 2026-11-14 according to provider metadata, was exported as text. Its bridge paragraph names `bridge.js`, `install.ps1`, `dpapi.ps1`, `Run-Once.cmd` and Ed25519 keys, and claims “5/5 tested” and “100/100”.

Those are historical document claims, not independently observed executions. Provider creation time is not necessarily original implementation time. This does not establish that the setup predates the repository, that this agent previously controlled Windows, what transport it used, or that it is currently running. The owner reports earlier live operation; that report is preserved without treating it as a current device receipt.

Existing project records classify a legacy Drive bridge/secret-material recurrence as unsafe. A rediscovered folder name or confident old score does not overturn that disposition. Do not infer activation permission from cloud visibility.

## Bounded static source review of the legacy JavaScript

The owner subsequently requested preparing the old bridge for V1. Only `bridge.js` was retrieved for static inspection, not executed: provider version 13, size 16,042 bytes, MD5 `c18ac844172e2647ed8d6813f358e573`; retrieved source SHA-256 `dbf4205937d3878c31081d83c884743628253cca4af2a73900fcbff4b531fdfd`. No installer, DPAPI helper, private key or token file was retrieved or run. No endpoint was contacted by the source.

The source establishes an actual historical design, not proof of successful operation:

- Lines 50–51 implement Ed25519 signature verification and a fixed action list, binding channel, command ID, expected value and times. The signed field list does not bind the V1 device ID or V1 contract hash; the format is not the V1 RFC8785 payload.
- Lines 52–57 support ping, popular-video research, title/description changes, channel bio changes and scheduling existing private videos. Scheduling can cause later public release; it is not read-only merely because the video begins private.
- Lines 59–62 poll a Drive inbox and write status. This **is a cloud command mailbox**, unlike the current inventory helper. It must not be copied into the current V1 contract.
- Line 59 removes a lock based on its age. That is not OS-owned single-writer proof and can permit takeover while a slow owner is still alive.
- Line 60 records results after the provider action. A crash between action and durable ledger update is ambiguous; this is not an intent/witness/reconciliation protocol. Missing or invalid ledger JSON falls back to an empty object via the generic reader, so durable replay protection is not established.
- The inspected command-validation/dispatch/poll path has no V1 STOP/PAUSE/security-hold checks. A historical fixed-date channel hold is not current V1 authorization.

**Disposition: incompatible for direct activation or installer migration.** Reuse design lessons (signed bounded actions, compare-before-write), not this transport, credentials, automatic scheduling or lock/ledger behavior. No new mailbox or duplicate bridge was implemented. Source review here is author evidence, not independent security acceptance.

## Reuse decisions for V1

| Historical idea | Existing V1 destination | Decision |
| --- | --- | --- |
| Signed device actions | `config/laptop-owner-approval-bridge-contract.json`, owner signature policy | Retain the design; current trust anchor remains unprovisioned. Never trust an uploaded key merely because it accompanies a request. |
| Local key protection | Existing owner-local key policy | No retrieval, export, migration or reuse of legacy private keys. Device identity must use the separately reviewed provisioning route. |
| Local inventory | Existing `kit-source-v11.23/bridge_device_agent.py` | Reuse bounded local inventory only. It is not an authenticated command transport. |
| Launcher/installation | Existing future native launch and rollback gate | Old installer names do not authorize execution, elevation, persistence or Windows policy exceptions. |
| Cloud/laptop communication | Existing outbound-only short-lived connection contract | Static source review identified Drive mailbox polling, incompatible with the current contract. No mailbox, inbound port, arbitrary shell or duplicate bridge is added. |
| “100/100” historical status | Consolidated feature accounting | Preserve as a claim, never convert to release credit, live readiness or a guarantee. |

## Legacy installer review and bounded V1 adaptation

Read-only text extraction reviewed `install.ps1` (provider version 12, 2,594 bytes, provider MD5 `ab9e286ee238af4b9e4e862cf8b84f3b`) and `Run-Once.cmd` (version 9, 262 bytes, MD5 `80ab2ee993dc681c2818b361475fe551`). These are provider metadata pins, not a locally verified raw-export SHA-256. Neither script was executed.

The installer targets an existing Node Studio directory, force-copies bridge/DPAPI/public-key files, requests interactive OAuth setup, registers its own limited interactive logon/minute-poll task with `IgnoreNew`, then immediately polls. The wrapper explicitly uses `ExecutionPolicy Bypass`. Those copy/authorization/mailbox/persistence/first-run/bypass behaviors were **not** migrated.

The compatible working-directory lesson was adapted into the **existing** V1 supervisor's `_task_xml`: both existing task definitions now explicitly bind `WorkingDirectory` to the launcher's kit parent instead of inheriting a scheduler directory. This introduces no new task names or execution route. Existing `InteractiveToken`, `LeastPrivilege`, `IgnoreNew`, logon/five-minute triggers and no-immediate-run registration remain unchanged. Current mirror task validation already accepts only an absent or exactly kit-bound working directory; it was not weakened.

Targeted regression: 107 unittest cases passed, including task XML compatibility and mocked registration of exactly the same two names. The registration messages in that test are mock outcomes, **not actual Windows task registration**. This source change requires fresh candidate/package validation before native rollout; prior QA artifacts do not attest it.

## Earlier ecosystem notes traced (bounded, not all history)

Two additional project documents returned by the targeted Drive search were exported as text without following their protected-folder, receipt or credential references:

| Historical document | Export SHA-256 | V1 disposition |
| --- | --- | --- |
| `00-TRILL-IMMORTAL-ECOSYSTEM-LIVE-MAP` | `f366182b736ea4a3daa1332b4e0b0d13638fa83552a831b15c45bd8c0fb44842` | Preserve single-system integration and ordered work. Current authority remains the exact V1 Master pin; this note's old receipt/PIN reuse claim is not current authorization. |
| `TRILL-ECOSYSTEM-ULTIMATE-GOD-TIER-V6` | `888484425fe0167ff604df14ebba29704cb1587859b1b53866fc1241a750a354` | Preserve concise owner-facing status and project continuity. Its 26-layer/100% presentation is not a measurement; no old receipt, private-folder reference or credential is imported. |

The provider reports creation on 2026-11-14 for both objects; one document's own heading says synchronized 2026-11-15. Neither proves its original idea date or successful device operation. The bounded filename search returned no older matching native documents, but does not cover renamed files, chat history, other formats or every archive. No claim of complete month-long history or 100% reuse follows.

Existing destinations are `config/ultimate-master-workboard.json` (ordered work), `config/owner-operating-memory.json` (continuity), `config/operator-command-contract.json` (current authority binding), `autopilot/command_gate.py` (local-only exact-intent gate), and the current bridge contract (device prerequisites). They are reused, not duplicated or promoted to live status. Regression coverage in `tests/test_command_gate.py` explicitly refuses the old six action names and old signed-envelope shape while keeping the valid local `safe_cycle` path usable. This tests a compatibility boundary, not migration of the old runtime.

## Older handover lineage (provider creation 2026-11-11)

A further targeted project-name search located `HANDOVER-CH2-STEPS.md` (7,291 bytes). Read-only extraction describes a separate CH2 gate/pipeline bundle, shared fingerprint/duplicate/ledger helpers, channel-bound expiring grants, private bundle manifests, dry-run-first operation and a revocation backstop. It explicitly states the chat agent did not have access to the other agent's machine and distinguishes application grants from OS isolation. This supports a historical separate-agent design; it neither disproves the owner's earlier live experience nor proves current Windows control.

Retain and reuse these principles through the existing V1 exact-account/signed-scope, bounded command, single-writer and evidence gates, rather than restoring retired `JARVIS-PATCH` paths or creating another uploader. Existing token availability is not current scope authorization; an application grant is not a sandbox. No grant issue/revoke command, token handover, archive extraction, timer activation, credential reuse, `shred` or other deletion described by that historical guide was performed. The 12-MB Studio archive appeared in metadata only and was not opened because its credential/private-content scope is unknown. Protected-folder references were not traversed.

The existing bridge contract gate now rejects optional `cloud_command_mailbox` or `legacy_credential_reuse` migration capabilities unless explicitly false (absence stays compatible). Boolean-like strings, numeric zero and null are not treated as false. This adds no runtime, task or transport; it prevents a legacy migration annotation silently enabling an incompatible route. Regression variants exercise both flags.

## Mixed recovery archive discovery — preserve, do not bulk import

A metadata-only search in the same historical project folder found `MIXED-RECOVERY-HOLD-MANIFEST.txt` (761 bytes; provider creation 2026-11-12). Its read-only text extraction lists these historical archive families:

| Manifest label | Claimed contents | Current disposition |
| --- | --- | --- |
| `PERSIST.zip` | Kernel, journal, supervisor, memo | Unreviewed mixed state/source; do not execute or treat as current authority. |
| `TOONBAAZI.zip` | Channel project | Potential creative/source lineage; current CH2 pending-last scope remains unchanged. |
| `JARVIS-PATCH.zip` | Scripts, tests, docs | Potential code lineage; retired paths must not be restored wholesale. |
| `MY-STUDIO.zip` | Tools, assets, outputs | Mixed code/media; rights, credentials and generated outputs not classified. |
| `dropbox.zip`, `google_drive.zip` | Mirrors and bridge/installer material | May contain private state or old credentials; no automatic sync, extraction or activation. |
| `_ARCHIVE-rest.zip` | Older archive | Unknown scope; not reviewed or imported. |
| `wtest.zip`, screenshot parts | Historical test/screenshots | Labels do not authorize disposal; preserved, not downloaded. |

This is a document's inventory, **not a fresh existence, integrity or contents check of each ZIP**. Its “no lock/everything” language is historical text, not permission to bypass current exclusions. No archive listed here was downloaded or extracted by this discovery. No claim of complete salvage follows. The absence of loose legacy Python sources in the bounded folder query does not establish that they are absent inside these archives.

A subsequent bounded pass downloaded only `JARVIS-PATCH.zip` for non-executing ZIP-directory inspection: provider version 8, 1,335,923 bytes, MD5 `5b9965a4836d5651e9705925d12b2c1e` matched downloaded bytes. The central directory has 334 members, no detected traversal/link entries or encrypted entries, and 16 sensitive-name entries excluded from candidate selection. There are 106 filename/size-eligible Python source/test candidates; that is not a declaration that those members are safe or reviewed. No whole-archive extraction, CRC payload sweep or archived program execution was performed. Exact archive SHA-256 and bounded candidate metadata are in `reports/pr218-jarvis-member-inventory.json`.

One selected non-network source, `scripts/immutable_media.py` (3,390 bytes), was statically reviewed without executing it. It implements a Linux-only memfd/seal snapshot and explicitly labels itself experimental/not wired live. It is preserved as a design reference, **not imported into the native Windows path**: `/proc/self/fd`, `fcntl` seals and `memfd_create` are not a portable Windows implementation. Current V1 needs measured justification and an exact consumer/ownership design before adding another media-copy/cache layer. No claim of old-source runtime integration follows from this review.

Further eligible reuse needs a non-secret member inventory and exact source selection under the current V1 protections before content review. State, grants, tokens, private keys and creative rights must not inherit authority from archive membership. No owner action, wholesale restore, new bridge or deletion is assigned.

## Cross-source follow-up: Dropbox and available Git history

The owner requested sources beyond Drive. A Dropbox project-term search returned historical project indexes and audit records. Its broad result was tool-truncated, so no completeness claim or omitted-item inference was made. Only the exact returned project audit `HISTORY-ARCHIVE.md` (17,943 bytes, revision `01660fabcac501d000000033cc3ff71`, provider block content hash `c84a6b0fd380b7ae486fb5d1d84e3ace3f2831db892608ee2b66dabdb8d4166e`) was retrieved for this pass. Retrieved bytes SHA-256: `7da9723bbe42f6f7d2a35c51c841ed9924f9df3e258879044386b0a09d5a488e` (not the Dropbox block-hash algorithm).

That record calls itself a **partial audit checkpoint**. It distinguishes local source/tests for inventory, signature checks, updater, health/integrity and cleanup from an authenticated deployed master chain. Its historical test totals were not added to current test totals or treated as live evidence. Current existing destinations include the same inventory helper and `app/scripts/auto_updater.py`, `health_doctor.py`, `integrity_guard.py` under the kit; no second updater/guard is introduced. No vault/key-finder contents or private references were followed.

Local Git metadata was also checked for the four legacy Python paths named by the older handover. No matching path history was returned, but this checkout is **shallow with only one reachable HEAD commit**. Therefore that absence says nothing about pre-repository work or full remote history. No fetch, branch switch, push, workflow dispatch or archive restore was performed. Gmail/personal inbox searches were not used: this pass stayed within project-specific cloud records and repository metadata.

## Current gate input-hardening follow-up

The existing repository bridge contract checker now bounds fixed-file reads to 256 KiB, refuses pre-existing linked/reparse/non-regular sources, rejects duplicate JSON members, non-finite/overflow numbers and excessive nesting, and validates the object/list shapes used by its existing checks. Missing, unreadable or malformed input produces a sanitized JSON HOLD with remote access false instead of an uncaught parsing/type traceback. This is an offline checker improvement, not a transport or installer. Filesystem checks are not atomic against hostile concurrent replacement, and this is not an adversarial-filesystem boundary.

Three new regression methods cover malformed/ambiguous JSON, section/list shape errors and missing/oversized/linked contracts. Latest combined local author suite: 228 cases run, 227 passed, one native-Windows-only skip. No native run, independent approval, current full-profile pass or release credit is implied. The prior 225-case receipt predates this change.

## Additional forgotten-work discovery: offline queue and continuity

Two exact archive source members, `scripts/work_queue.py` and `scripts/check_continuity.py`, were parsed with Python AST without importing/executing them. Their module documentation/function inventory describes deterministic job IDs, a persisted offline queue with lease-based reclaim, and a read-only continuity inventory. This is partial static discovery, not a full correctness review. Do not equate the legacy docstring's “restart-safe/duplicate-zero” claims with observed safety, or port lease-expiry takeover into the V1 OS-ownership model. Current durable cross-run quarantine remains a separately justified design decision; no second queue/state store was created.

The existing V1 verification runner, rather than the archived runner, received bounded-input protection: 256-KiB queue reads and a sanitized rejection of excessive JSON nesting. Exact-checkout authorization, reviewed queue digest, allowed task list and zero retries were preserved. Latest combined author fixture regression: 239 run, 238 passed, one native-only skip. No missed owner requirement or complete archive review is inferred from that count.

## Evidence needed before any legacy implementation could be reused

1. A separately reviewed, non-secret source scope and exact byte identity. This note does not authorize reading scripts that may embed credentials.
2. A bounded code review establishing transport, command surface, signature trust, replay storage, STOP behavior, logging and single-writer ownership.
3. A safe decision on compatible code versus incompatible/retired behavior; no wholesale copying of installers or implicit old-identity trust.
4. An authorized native test route, observed process ownership, current holds, launch/rollback outcomes and exact receipts.
5. Independent acceptance of the candidate through the existing release gates before activation.

These are acceptance conditions, not new manual owner tasks. No bridge was installed, connected, executed or provisioned. No key was read. Existing contract state remains `CONTRACT_READY_NO_DEVICE_AGENT_NO_REMOTE_ACCESS`. No release credit is granted.

## Expanded consolidation regression and verifier binding

The initial disposable-source run found a missing verifier test-copy dependency, an exact supervisor drift-pin mismatch and a queue unit test coupled to Git checkout availability. The verifier fixture was copied, the supervisor digest updated only after removing its exact three-line WorkingDirectory adaptation reproduced the old pin, and the queue-only test isolated the budget dependency. Separate tests now exercise real non-Git budget refusal, no task execution/report overwrite on budget refusal, and credential stripping in the child environment. Production authorization and budget gates were not relaxed.

This exposed a current release-evidence omission: the exact existing `bridge/ch1-verifier-v10/verifier.py` dependency was absent from its source fingerprint. It is now explicitly selected and required; no other bridge directory, installer or ZIP was added to the evidence intake. Changed or missing verifier source invalidates local regression evidence, with two new regression cases. Actual checkout Git inventory confirms exact verifier inclusion without other bridge members.

Latest expanded disposable author regression: **952 passed, 2 skipped**, 35 modules; report `reports/pr218-current-verifier-binding-qa.json`. Selected original source pins were unchanged during execution. Network/PID namespaces were isolated with loopback only; this was not a filesystem jail. Skips: unavailable immutable v11.21 baseline and native Windows Job Objects. `test_repository_hygiene.py` was excluded for historical/private fixture scope; this is not a full release-profile pass or waiver. Earlier failed attempts and the intermediate 950-pass receipt remain separate, not summed. No independent approval, deployment, native proof or release credit is claimed.

## Unattended regression execution and result intake consolidation

The existing release regression entry point now reuses `safe_improvement_runner._task_environment` instead of inheriting arbitrary parent variables. This shares the existing credential-stripping/Git-transport-disabled policy without adding a runner. Child stdin/stdout/stderr use DEVNULL; no private/noisy output is buffered or persisted by this entry point. The JUnit result remains the bounded local evidence input.

An active STOP file (including a dangling link) or STOP environment value refuses launch. STOP observed after subprocess completion refuses pass-credit. This is **not mid-run cancellation**, a filesystem sandbox or a descendant-process kill guarantee. The existing 180-second subprocess timeout remains; source freshness and external acceptance gates remain unchanged.

The result reader additionally refuses unexpected XML roots, suite error/failure counters (including malformed values), global error/failure elements and duplicate/unnamed testcase identities. Existing per-module coverage and known-skip checks remain. Three regression methods cover these failure paths, pre-start/late STOP, credential filtering and non-buffered output.

Latest batch: **955 passed, 2 skipped**, 35 modules, disposable isolated-network/PID source copy. Actual pytest JUnit XML was accepted by the hardened reader for exactly this selected module list (not the full release profile). Fresh before/after pins found zero selected original file changes. Receipt: `reports/pr218-current-profile-hardening-xml-qa.json`. The earlier attempt passed tests but correctly failed the aggregate audit because its saved plan contained the boundary document's prior-turn pin; that mismatch was resolved by establishing a fresh baseline before rerunning, not by waiving the audit. Skips/exclusion and zero release credit remain as above.

## Final-task STOP accounting and real child integration

A further queue edge case was found: a successful final child could create STOP, yet receive PASS because STOP was only checked at the next iteration. The existing runner now checks immediately after child completion, records STOPPED instead of PASS, and starts no later task. Single-task fixtures cover STOP file, environment and dangling-link cases. A real disposable Python child additionally writes STOP and emits fixture-private output: the next child's marker remains absent, zero pass credit is reported, and child output is absent from report/stdout. This is post-completion refusal, not mid-task cancellation.

The existing XML reader also checks aggregate `testsuites` error/failure counters, not only nested suites; nonzero/malformed values are rejected without integer conversion, including oversized digit strings. No new scheduler, transport, authorization or retry was introduced.

Latest selected expanded author run: **957 passed, 2 skipped**, 35 modules; real pytest XML accepted for the selected profile and fresh selected original pins unchanged during execution. Receipt: `reports/pr218-current-real-child-stop-qa.json`. Targeted runner/evidence tests: 34 passed. Prior counts overlap and must not be added. Native baseline/skips, historical/private hygiene exclusion, namespace limitations and zero release credit remain unchanged.

## Dispatch continuity schedule-binding follow-up

Review of the existing staged continuity auditor found that journal-copy stamps were rechecked, but the schedule used to classify their slots had its read stamp discarded. The auditor now retains and rechecks the schedule stamp and its canonical parent-directory stamp before returning observations. Observed schedule replacement/change withdraws the observation; an aliased schedule parent is refused before opening the schedule. This stays in the current read-only auditor and does not discover live journal locations, rewrite history, call providers or authorize cutover. Stamp checks detect observed drift, not an atomic or adversarial filesystem snapshot.

Three new regression methods exercise schedule drift after slot loading, a linked parent refused before schedule reads, and malformed/duplicate/deep schedule inputs with sanitized refusal. Existing journal preservation, cross-route overlap, torn intent and output-redaction behavior remains.

Latest expanded selected author regression: **960 passed, 2 skipped**, 35 modules; actual pytest JUnit XML accepted for the selected module list and fresh original selected source pins unchanged during execution. Targeted continuity/runner/evidence suite: 52 passed. Receipt: `reports/pr218-current-continuity-schedule-qa.json`. Historical/private hygiene exclusion and native/baseline skips remain; no full release-profile pass, independent approval or release credit is asserted. Counts supersede and overlap older counts; do not add them.

## Existing One-Tap final-context recovery alignment

The owner requested the current One-Tap/double-click route, not another launcher. Inspection followed `0-ONE-TAP-V1.cmd` into the existing pinned mirror, fixed Stage-1 recipes and existing scheduler. One gap was found in local completion accounting: context was checked before/at prep writes, but no final context check preceded the clean completion summary. The existing mirror now rechecks the same allowed context after recipes return. Observed STOP/proof/owned-runner drift holds the final result while preserving accurate created counts and completed files. It does not roll back, delete, retry a write, create a task, start another supervisor or grant publishing.

A builder-produced kit fixture executes the real prep recipe with synthetic Windows/task/job observations. After its final item, the synthetic owned-job probe stops: the result is `prep_completed_with_holds`, reason `paused_or_evidence_changed`, with one preserved created output. Restoring only the synthetic probe on the next eligible fixture pass reuses the exact output bytes and reports zero newly created items. Native Windows operation, autostart and live delivery remain unverified.

The mirror regression pin was updated after reversing exactly this final-context delta reproduced prior SHA-256 `7848442f39286e22bc525d7d118264d8ea3ac59a1167d5721fd4aad101b251aa`; candidate SHA-256 `9c30749df37b88c890a82eddefe36ffa48aaa07b033f2bce64e180e87d7c0d80`. This is an author regression pin, not independent release acceptance.

Latest selected expanded author regression: **961 passed, 2 skipped**, 35 modules, real JUnit accepted for that selected profile, zero selected original file changes during execution. Receipt: `reports/pr218-current-one-tap-final-context-qa.json`. The historical/private hygiene exclusion, namespace limitations and immutable-baseline/native-Windows skips remain. No current laptop route, installed release, full-profile pass, live activation or release credit follows. No routine owner task is assigned.

## Shared interlock, not another bridge

The continuation cross-check led to a distinct shared-dispatch fix rather than more queue/One-Tap changes. Existing `require_witness` now rechecks both bound histories before further provider work and confirms the witness tail stayed unchanged. Previously, the calling route's intact intent could mask peer witnessed-history drift after reservation. Two red-before-fix synthetic root/kit integration regressions now pass and confirm streaming is not called after injected peer-intent drift; state is preserved for reconciliation. Root/kit gate source remains identical. The prior kit regression digest was verified before updating the pin for this exact method delta.

Latest selected expanded author regression: **963 passed, 2 skipped**, 35 modules; receipt `reports/pr218-current-peer-history-readback-qa.json`. Targeted dispatch/pin checks: 39 passed. Native/baseline skips and historical/private hygiene exclusion remain. No provider calls, unattended publishing enablement, independent acceptance or release credit. See the continuation cross-check for the feature map and remaining acceptance distinctions.

## Provider-result parity, not additional orchestration

Root private-upload completion now matches the existing kit's explicit provider-private status requirement. Missing/empty status, nonprivate privacy and non-object adapter results require reconciliation without completion/thumbnail or retry. Synthetic intents stay preserved and repeat attempts cannot start another session. Four new tests capture this distinction; before the fix, two falsely completed and a non-object result raised AttributeError. No remote repair/reconciliation or assumption of zero remote effects is made.

Latest selected expanded author regression: **967 passed, 2 skipped**, 35 modules, exact selected pins unchanged during the run; `reports/pr218-current-provider-outcome-qa.json`. Local launch-gate module: 213 passed. Existing exclusions, native/baseline skips, publishing holds and zero release credit remain.

# Repository hygiene and retention policy

The machine-readable enforcement contract is `config/retention-policy.json`. It keeps cloud deletion recoverable, protects unclassified laptop data, and prevents Toonbaazi retirement before complete replacement proof. `scripts/hygiene_gate.py` enforces that contract read-only on every pull request and every scheduled six-hour control-plane run, generating `reports/hygiene-gate.json` as a job-controlled status input. The current CI does not upload that file; it scans bounded status inputs and publishes a verified redacted step-summary attestation. `scripts/owner_status.py` then produces one sanitized JSON/text owner report; an optional Guardian V4 aggregate is accepted only when its version, freshness, monotonic timestamp, privacy flags and no-mutation boundary verify. `scripts/owner_doctor.py` detects automation drift and validates optional restore receipts while limiting auto-healing to report regeneration.

## V1 Master Section 17

The exact master and Delete folder are bound in the operator and retention contracts. `scripts/v1_delete_audit.py` checks root/kit parity and audits supplied metadata only. Existing retention protections and indexed asset IDs override disposable claims. After verifying the common source, route and fresh inventory, the reviewer recomputes each verdict independently; only the item with missing proof waits. Protected items stay in place. Trash candidates need a verified UTC trash timestamp strictly older than 90 days. No move, trash, purge or live activation is authorized by a review verdict.

## Keep

- Human-readable source, tests, policy, manifests and approved media required by the active systems.
- Latest generated deliverables only:
  - `UnfortunatelyHuman-ReadOnly-Verifier-v9.zip`
  - `Owner-Secure-Control-Center-v1.9.zip`
  - `Owner-Guardian-v4.zip`
  - `Owner-Secure-Vault-v2.zip`
  - approved Unfortunately Human branding pack
- Toonbaazi source/canon/development assets until a complete rights-cleared render and replacement are independently verified.
- Unfortunately Human approved branding plus active portable read-only Verifier V10; superseded V9 remains rollback evidence, while old render banks, publishers, queues and recovery agents are retired.
- Money, trading, finance, personal data, vault snapshots, keys and passphrases are outside automated repository cleanup scope.

## Remove from active tree

- Obsolete generated versions already superseded by a tested package.
- Unwanted Babloo channel assets and code.
- Duplicate legacy agent trees after required safety gates are promoted and tested in the active implementation.
- Cache, temporary, log and build output.

## Safety rules

1. Cloud deletions use recoverable trash unless the owner explicitly requests permanent purge of an exact reviewed item.
2. Laptop-drive cleanup requires a read-only inventory first; drive letters and folder roles are never guessed.
3. Toonbaazi originals are not deleted merely because a newer plan exists. A replacement needs checksum, completeness and restore proof.
4. Security automation never hides failures or weakens endpoint protection.
5. Regression tests enforce the active package allowlist and absence of retired paths.
6. Git history is recovery, not an excuse to delete unclassified personal or cloud data.

## Workspace snapshot budget

Run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/snapshot_budget_gate.py` before ending a session and before committing. It estimates the cumulative changed and untracked files, including Git-ignored outputs, relative to the merge base with `origin/main`; use `--base <branch-base-commit>` if that ref is unavailable or the session has a different base. CI supplies the PR base SHA. On scheduled runs without a base ref it falls back to HEAD, so that is only a working-tree estimate. The read-only check blocks above 100,000,000 bytes or 8,000 files to leave margin under the platform's best-effort ~128 MB / 10,000-file cap. It excludes the platform's named cache/build directories, never follows symlink directories, does not print paths or read file contents, and never deletes data. A pass is an estimate, not a persistence guarantee; deleted files and snapshot implementation overhead are not measured. Keep large generated material outside the workspace, or in a platform-excluded build/cache directory only when safely reproducible. Never delete unique, protected, private or ambiguous data to pass this gate.

CH1 owner receipts and the Drive download staging directory are Git-ignored. The private source remains owner-only in Drive; local reconstructed evidence is not included in a PR or CI. A fresh CI checkout therefore reports the receipt pending unless privately provisioned. Do not paste the receipt, channel ID or credentials into reports or pull requests.

For this CH1 intake, the 722-byte owner-only backup was verified against SHA-256 `c07ce545445515dd1cb4a24351780998362d5e97b4f3b4d65919821f3e352f86`. To restore the local receipt from that same verified text, retain each evidence value exactly, convert `schema` to integer and the six `true`/`false` fields to JSON booleans, map `verified_scope` to the one-element `verified_scopes` array, and omit the heading and `NOTE`. Do not synthesize new values or timestamps. Store it at `state/ch1-owner-control-receipt.json` with owner-only filesystem permissions and run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_owner_receipt_gate.py` and `PYTHONDONTWRITEBYTECODE=1 python3 scripts/ch1_control_gate.py`. The receipt is freshness-limited; an expired or malformed receipt blocks instead of advancing the line.

`state/agent-resume-ledger.json` records a non-secret historical checkpoint; `python3 scripts/resume_ledger_gate.py` checks its strict schema, hash chain and commit ancestry. A digest does not authenticate its author or detect a valid suffix removed from the chain; CI results are recorded claims, not live checks. Before resuming, independently check current HEAD, live CI, required private evidence and applicable gates. Its current snapshot predates the ledger commit and must not be treated as current completion. Do not add private evidence or credentials to the ledger.

The snapshot estimate also blocks any changed/untracked file above 10,000,000 bytes, any report/log above 2,000,000 bytes, and report/log totals above 10,000,000 bytes or 256 files. It reports aggregate tracked bytes, snapshot-relevant ignored/untracked counts, candidate archives and Drive staging, oversized files, excluded cache/build directory counts and non-ignored worktree cleanliness without disclosing paths. Excluded directories are counted but not traversed or sized; unchanged tracked archives are included in tracked totals, not candidate-archive counts. Before generating any repository artifact, reserve a conservative upper bound with `python3 scripts/snapshot_budget_gate.py --reserve-bytes BYTES --reserve-files COUNT`; for multiple files, optionally supply `--reserve-largest-file-bytes BYTES`. Invalid or over-budget reservations fail before creation. Reservations are estimates, not actual space locks; callers must supply honest bounds, account for concurrent writers, and avoid output in the checkout when possible. Existing builders do not all automatically reserve, so this manual preflight is currently mandatory. The safe queue checks the estimate before the run and between tasks; CI checks before tests. These are detection/preflight boundaries, not a hard quota: an individual task can still exceed a budget while running, and platform persistence remains best-effort. No cleanup or deletion is performed.

The historical `owner-safe-archive/build_archive.py` and the six existing CH1 diagnostic, V9, V10, Guardian, Vault and Control Center `build_package.py` entry points now perform bounded, double-reproduced **verification only**. They check a conservative snapshot reservation, explicit source and member lists, byte limits, archive integrity and exact existing archive/manifest/hash bytes without writing or replacing them. The Owner Safe Archive and Control Center each deliberately contain their own contractually specified three separate nested ZIPs; this is not permission to nest arbitrary archives. Drift, interruption, unsafe inputs or budget failure blocks without modifying historical artifacts. These legacy manifests do not establish a current source commit or prove a restore; use separately scoped historical receipts. A future artifact change requires a separately reviewed publication procedure. Other non-archive generators remain outside this safeguard, which does not protect against all concurrent writers or impose a platform quota.

The historical dialogue-timing and scratch-subtitle entry points are now verification-only: bounded inputs and structural counts are rendered in memory, and both expected outputs must match the existing regular files without replacing them. Drift or missing files require separately reviewed publication. They do not guard the active EP01 builder or other non-archive generators. Intermediate memory, concurrent mutation, crashes and platform snapshot limits are not fully controlled; no global safety guarantee is implied.

The analytics CSV importer bounds its input, row count, field and output sizes, rejects ambiguous headers, non-finite numeric values and symlinked paths, and reserves snapshot budget before writing. It creates the local Git-ignored, owner-private analytics file atomically without replacing an existing file; an existing import needs a separately reviewed preservation/update procedure. Ordinary write errors clean up temporary files, though abrupt termination can leave a private staging file and the path checks are not a defense against concurrent malicious path replacement. This is not a platform quota or a safeguard for other generators.

The status-proof manifest writer now caps inputs and output, checks a conservative workspace reservation for in-repository output, refuses to overlap status inputs or replace an existing target, and creates the final name atomically from a same-directory temporary file. It cleans up its temporary file on ordinary failures; a killed process can leave a temporary file, parent-path checks are not race-proof, and the reservation is not a quota. This protects only that writer, not other non-archive generators.

The control-plane CI unit-suite runner writes a newly created log only under runner temporary storage and caps it at 2,000,000 bytes and 240 seconds; it terminates the process group if either bound is exceeded. It refuses existing or symlinked log targets. The isolated validator separately streams and hashes bounded output. These controls do not limit output captured internally by individual tests or every other generator; log contents are not a substitute for a privacy review.

The safe runner and coverage gate reject a queue contract whose exact bytes differ from the separately reviewed SHA-256 pin in `scripts/safe_improvement_runner.py`; duplicate JSON members, symlinked queue files, unsafe or symlinked task targets, and out-of-budget limits also block before any task starts. Queue changes require review of commands, arguments, order, limits and boundaries, followed by a deliberate pin update and regression tests. This pin detects configuration drift, not a compromised runner, altered task source, malicious joint change, or concurrent mutation. The queue's report is a single overwritten run result; the tracked 42/42 report is a historical snapshot, never proof of the latest run.

A historical handover claims the owner separately confirmed the channel ID from YouTube Studio advanced settings; that historical source-page claim was not independently authenticated in this session. The owner has now directly confirmed the same ID in chat as the Studio channel ID, without specifying the Studio page. An isolated fixture compared that assertion with the authorized historical receipt through the contract's exact-ID setting; it did not create a private pin or install the receipt. The existing private pin schema still accepts only `owner-confirmed-youtube-studio-advanced-settings`, and that specific provenance must not be invented from a general Studio statement. Malformed, duplicate, conflicting or symlinked pin files block. A fresh checkout has neither private file; it must not infer live verification or repeat OAuth. The receipt's historical observation timestamp was not rewritten, and its original official response header is unavailable for independent timestamp corroboration. A fixture gate pass validates owner-provided assertions, not independent authentication of every assertion, current access, write or publishing authority. Any restoration or reuse of private evidence must remain within the owner's current authorization.

The CH1 receipt gate accepts the existing fixed contract, receipt and pin locations only. It rejects contract identity/path drift, symlinks and reparse points, non-regular or oversized JSON inputs, and private files with additional hard links. On platforms supporting directory-relative no-follow operations it anchors reads to open directory descriptors. The portable fallback checks file and directory snapshots but is not a complete defense against an adversary concurrently changing the filesystem; fallback tests on Linux are not native Windows validation. These checks cannot authenticate an owner assertion or turn a receipt into publishing authority.

## Auto-Cleaner scope (RULE 36) — Owner order 2026-11-20

The cleaner is limited to /tmp, scratch directories and stale branches. Two
guarantees are now pinned by tests rather than assumed:

1. A path that names a protected branch, a locked vault or an archived kit is
   refused **even when it sits inside /tmp**. A scratch copy of a protected tree
   therefore cannot be swept by accident.
2. A refused directory raises instead of returning a usable path, so a caller
   cannot ignore a soft failure and clean anyway.

The refused tokens are `refs/heads/main`, `locked-vault`, `protected` and
`archived-v10`, alongside the pre-existing sacred names (trading, finance,
credentials, cryptomator, personal_vault, do not touch, .git, .ssh).

Never touched by the cleaner: main, any locked or protected file, the archived
v10 kit, the personal encrypted vault, and any trading or finance path.

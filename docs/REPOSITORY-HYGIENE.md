# Repository hygiene and retention policy

The machine-readable enforcement contract is `config/retention-policy.json`. It keeps cloud deletion recoverable, protects unclassified laptop data, and prevents Toonbaazi retirement before complete replacement proof. `scripts/hygiene_gate.py` enforces that contract read-only on every pull request and every scheduled six-hour control-plane run, emitting `reports/hygiene-gate.json` as an auditable status artifact. `scripts/owner_status.py` then produces one sanitized JSON/text owner report; an optional Guardian V4 aggregate is accepted only when its version, freshness, monotonic timestamp, privacy flags and no-mutation boundary verify. `scripts/owner_doctor.py` detects automation drift and validates optional restore receipts while limiting auto-healing to report regeneration.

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

The status-proof manifest writer now caps inputs and output, checks a conservative workspace reservation for in-repository output, refuses to overlap status inputs or replace an existing target, and creates the final name atomically from a same-directory temporary file. It cleans up its temporary file on ordinary failures; a killed process can leave a temporary file, parent-path checks are not race-proof, and the reservation is not a quota. This protects only that writer, not other non-archive generators.

The control-plane CI unit-suite runner writes a newly created log only under runner temporary storage and caps it at 2,000,000 bytes and 240 seconds; it terminates the process group if either bound is exceeded. It refuses existing or symlinked log targets. The isolated validator separately streams and hashes bounded output. These controls do not limit output captured internally by individual tests or every other generator; log contents are not a substitute for a privacy review.

The safe runner and coverage gate reject a queue contract whose exact bytes differ from the separately reviewed SHA-256 pin in `scripts/safe_improvement_runner.py`; duplicate JSON members, symlinked queue files, unsafe or symlinked task targets, and out-of-budget limits also block before any task starts. Queue changes require review of commands, arguments, order, limits and boundaries, followed by a deliberate pin update and regression tests. This pin detects configuration drift, not a compromised runner, altered task source, malicious joint change, or concurrent mutation. The queue's report is a single overwritten run result; the tracked 42/42 report is a historical snapshot, never proof of the latest run.

On 2026-11-13, the owner separately confirmed the channel ID from YouTube Studio advanced settings. The local gate can compare that attestation, kept in Git-ignored owner-only `state/ch1-independent-channel-pin.json`, with the private reconstructed receipt. The pin file is a JSON object with exactly `schema` (integer 1), `handle`, `channel_id`, and `source` (`owner-confirmed-youtube-studio-advanced-settings`); it must come from the owner's independent confirmation, never from the receipt itself. Malformed, duplicate, conflicting or symlinked pin files block. A fresh checkout has neither private file; it must not infer verification or repeat OAuth. The local receipt's unchanged timestamp is timezone-aware and within the 90-day gate window at verification, but the original official response header is not retained for independent timestamp corroboration. A gate pass validates owner-provided assertions, not independent authentication of every assertion; it is not write or publishing authority. Do not rewrite evidence timestamps.

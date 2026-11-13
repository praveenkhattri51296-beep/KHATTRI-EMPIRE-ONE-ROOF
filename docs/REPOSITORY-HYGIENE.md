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

The snapshot estimate also blocks any changed/untracked file above 10,000,000 bytes, any report/log above 2,000,000 bytes, and report/log totals above 10,000,000 bytes or 256 files. The safe queue checks the estimate before the run and between tasks; CI checks before tests. These are detection/preflight boundaries, not a hard quota: an individual task can still exceed a budget while running, and platform persistence remains best-effort. No cleanup or deletion is performed.

The receipt is currently **pending independent channel-ID pinning**: the original contract includes no independent expected ID, and V10 records the API-returned ID without comparing it to such a pin. The existing local reconstruction was created earlier in this workspace and is preserved as uncommitted, owner-private evidence, not a completed repository lock. Its unchanged timestamp is timezone-aware and within the gate's 90-day window at verification; the original official response header is not retained for independent timestamp corroboration. Do not invent a pin or rewrite the timestamp.

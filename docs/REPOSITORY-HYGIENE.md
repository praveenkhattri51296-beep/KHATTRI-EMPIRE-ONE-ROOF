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

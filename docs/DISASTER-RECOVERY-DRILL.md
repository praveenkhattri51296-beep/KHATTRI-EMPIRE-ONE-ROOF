# Isolated Disaster-Recovery (DR) Drill Runbook

## Scope and honest boundary

`config/disaster-recovery-plan.json` defines the 10-step, owner-gated isolated
restore plan (`PLAN_ONLY_OWNER_GATED`).

`scripts/disaster_recovery_drill.py` validates that 10-step contract and runs an
**isolated synthetic rehearsal** inside a disposable `0700` temporary directory:
- Builds a fabricated tracked-file ZIP and SHA-256 manifest in memory.
- Verifies archive SHA-256 and rejects zip-slip (`..`), absolute paths, symlink
  members, duplicate entries, and count mismatches before extraction.
- Extracts into a new empty isolated destination without executing any extracted
  code and verifies every restored file's SHA-256 against the manifest.
- Emits a privacy-minimal JSON drill receipt (`synthetic_drill_only: true`,
  `protected_source_read: false`, `live_restore_performed: false`,
  `full_disaster_recovery_proven: false`).

## Running the synthetic drill locally

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/disaster_recovery_drill.py
```

## Prerequisites before any live protected backup restore

A passing synthetic drill proves only the offline verification/extraction harness;
it does **not** read the protected Drive backup folder, does **not** inspect
excluded backup receipts, and does **not** prove full disaster recovery.
Before executing a live restore from the protected Drive snapshot:
1. Obtain fresh, explicit Owner authorization naming the exact backup artifact.
2. Prepare a brand-new empty isolated destination outside the live repository.
3. Keep external publishing, credential access, and all cloud/laptop mutations disabled.
4. Verify owner-only permissions, archive SHA-256, manifest counts, and offline gates.

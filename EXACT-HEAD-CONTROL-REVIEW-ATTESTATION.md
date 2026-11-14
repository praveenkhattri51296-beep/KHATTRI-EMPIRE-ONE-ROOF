# Redacted exact-head control review attestation

> Historical review snapshot only. Later owner authorizations and current candidate changes are not attested by this document.

**Status:** automated, unsigned metadata review; not an independent control approval.

## Verified metadata

- Exact base: `867d4700ee98deb58f80f634fd5f6bdc2d3fd63f`.
- GitHub current-main ref, exact-base tree and local index metadata matched.
- Tree metadata SHA-256: `d220ccf1dee76f76dea8497118f1bc6ebdf37f1c125663abcc96e829e07a1593`.
- Existing path-policy SHA-256: `0984b69272f46541188d169fede4881d74ab0528cbb0aee7f6c6b250cd18c412`.
- Indexed classifications: 0 authorized current source; 0 generated synthetic only; 2 protected excluded; 461 unknown blocked. Existing protected boundaries remain in force.

## Control proposals

The two records use exactly `PINNED_CONTROL_BINDING_V1`; both remain `UNKNOWN_BLOCKED`, `checkout_authorized: false`, and **UNBOUND**. The workflow is tracked at the base with mode `100644`; the allowlist control is absent from the base. Neither current working-tree control was read or independently attested. The tree digest is verified as review context, not added as an invented V1 field.

The proposals and metadata-only fail-closed reviewer are in `config/unattested-control-binding-proposals.json` and `scripts/exact_head_control_review.py`; the regression tests are in `tests/test_exact_head_control_review.py`. The reviewer never grants checkout and does not implement a full checkout or protected-evidence gate.

## Isolated regression result

**20 tests; 0 failures, 0 errors, 0 skips.** Tests used newly generated fixtures in a temporary sandbox. Network and access to the real repository index were denied. Cases cover digest mismatch, stale or incomplete metadata, duplicate keys, ambiguous paths, unauthorized classification, forged approval fields, unsafe mode metadata and default blocking. No existing unknown or protected contents were read.

## Blocker

`CONTROL_BINDINGS_NOT_INDEPENDENTLY_ATTESTED` — an independent reviewer must verify the explicit current-main policy entries and, only if supported, provide detached `PINNED_CONTROL_BINDING_V1` attestations for these pins. The out-of-base control remains unbound until its identity is independently established within the permitted boundary.

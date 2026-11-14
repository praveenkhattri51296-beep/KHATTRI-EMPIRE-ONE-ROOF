# PINNED PATH POLICY REVIEW PACKET

> Historical review snapshot only. Later owner authorizations and current candidate changes are not attested by this document.

**Status: INCOMPLETE — metadata review only; no authorization.**

**Exact base:** `867d4700ee98deb58f80f634fd5f6bdc2d3fd63f`

**Proposed metadata-only policy SHA-256:** `0984b69272f46541188d169fede4881d74ab0528cbb0aee7f6c6b250cd18c412`

The digest commits to a conservative default-deny classification of every one of the 463 paths in the exact base tree, plus a default `UNKNOWN_BLOCKED` rule for every path outside that tree. It is not a digest of file contents or a complete working-tree inventory. No checkout, source read, protected-evidence read, history inspection, commit, push, PR, or CI is authorized or implied.

## Scope and classification

| Proposed classification | Base-tree paths |
|---|---:|
| AUTHORIZED_CURRENT_SOURCE | 0 |
| GENERATED_SYNTHETIC_ONLY | 0 |
| PROTECTED_EXCLUDED | 2 |
| UNKNOWN_BLOCKED | 461 |
| **Total** | **463** |

The **429 previously unclassified indexed paths are all `UNKNOWN_BLOCKED`**. The two explicitly established protected exclusions are retained from the previously observed boundary; their filenames are redacted. The previously observed denylist contained 22 protected/unverified entries. The other 20 cannot be individually reconstructed from the retained metadata here and remain `UNKNOWN_BLOCKED` **and subject to the existing denylist**; this packet does not declassify them.

The earlier 20 source pins were scoped to synthetic regression inputs, not proof that those files are generated synthetic material or authorized for checkout. They therefore receive no non-blocked classification in this packet. All untracked or otherwise out-of-base-tree paths, including this packet, default to `UNKNOWN_BLOCKED`.

## Top-level categories

`PUBLIC_CI`, `PUBLIC_CONFIGURATION`, `PUBLIC_DOCUMENTATION`, `PUBLIC_SCRIPTS`, and `PUBLIC_TESTS` correspond to the already-public `.github`, `config`, `docs`, `scripts`, and `tests` top-level namespaces. `ROOT` groups root-level files. Each `REDACTED_NN` is a distinct other top-level namespace; labels are assigned in ascending raw-byte order without publishing its name. All `AUTHORIZED_CURRENT_SOURCE` and `GENERATED_SYNTHETIC_ONLY` category counts are zero.

The rightmost column gives **bounds, not exact counts**, for members of the prior 429-path cohort. The prior run retained the cohort's total but not its per-path membership. Three paths known to be outside it are accounted for; the remaining 31 outside-cohort memberships are not retained. Bounds are per-row and cannot be summed as independent counts.

| Category | Base paths | PROTECTED_EXCLUDED | UNKNOWN_BLOCKED | Prior 429: possible count |
|---|---:|---:|---:|---:|
| ROOT | 6 | 0 | 6 | 0–6 |
| PUBLIC_CI | 4 | 0 | 4 | 0–3 |
| PUBLIC_CONFIGURATION | 31 | 0 | 31 | 0–31 |
| PUBLIC_DOCUMENTATION | 9 | 0 | 9 | 0–9 |
| PUBLIC_SCRIPTS | 90 | 0 | 90 | 59–90 |
| PUBLIC_TESTS | 91 | 0 | 91 | 60–91 |
| REDACTED_01 | 13 | 0 | 13 | 0–13 |
| REDACTED_02 | 27 | 0 | 27 | 0–27 |
| REDACTED_03 | 8 | 2 | 6 | 0–6 |
| REDACTED_04 | 13 | 0 | 13 | 0–13 |
| REDACTED_05 | 6 | 0 | 6 | 0–6 |
| REDACTED_06 | 13 | 0 | 13 | 0–13 |
| REDACTED_07 | 5 | 0 | 5 | 0–5 |
| REDACTED_08 | 11 | 0 | 11 | 0–11 |
| REDACTED_09 | 1 | 0 | 1 | 0–1 |
| REDACTED_10 | 2 | 0 | 2 | 0–2 |
| REDACTED_11 | 26 | 0 | 26 | 0–26 |
| REDACTED_12 | 107 | 0 | 107 | 76–107 |
| **Total** | **463** | **2** | **461** | **429 exactly** |

## Two unbound controls: exact non-content bindings required

Independent approval must be a **detached** attestation by an independently trusted reviewer over the corresponding canonical JSON record below; neither a record nor this digest is an approval. Canonical bytes use JSON with keys sorted, compact separators `(',', ':')`, ASCII escaping, and no trailing newline. The bindings deliberately state `checkout_authorized: false` and `candidate_mode: UNOBSERVED`.

1. **`.github/workflows/control-plane.yml`** — present in the exact base tree with Git mode `100644`; the current working-tree instance and its contents have not been examined in this packet. Required base-metadata binding SHA-256: `671e9790cb4fcfd4ea750dbba3ee905e1f58933ad35022d8de0aeb2f0972bb6a`.

```json
{
  "base_commit": "867d4700ee98deb58f80f634fd5f6bdc2d3fd63f",
  "base_mode": "100644",
  "base_tree_presence": "TRACKED",
  "candidate_mode": "UNOBSERVED",
  "checkout_authorized": false,
  "classification": "UNKNOWN_BLOCKED",
  "path": ".github/workflows/control-plane.yml",
  "policy_sha256": "0984b69272f46541188d169fede4881d74ab0528cbb0aee7f6c6b250cd18c412",
  "schema": "PINNED_CONTROL_BINDING_V1"
}
```

2. **`config/reviewed-source-allowlist.json`** — absent from both the exact base tree and index, so it has no base-tree mode or tracked-base provenance here. Its current filesystem mode and link properties are unobserved. It cannot independently bind itself. Required out-of-tree-metadata binding SHA-256: `2453b78dda929e503f9da1f8223401c66a9adc91679bbf372ee1eb4bc40ccf51`.

```json
{
  "base_commit": "867d4700ee98deb58f80f634fd5f6bdc2d3fd63f",
  "base_mode": null,
  "base_tree_presence": "ABSENT",
  "candidate_mode": "UNOBSERVED",
  "checkout_authorized": false,
  "classification": "UNKNOWN_BLOCKED",
  "path": "config/reviewed-source-allowlist.json",
  "policy_sha256": "0984b69272f46541188d169fede4881d74ab0528cbb0aee7f6c6b250cd18c412",
  "schema": "PINNED_CONTROL_BINDING_V1"
}
```

These detached records bind only the listed path metadata and proposed policy digest. They do not bind either control's current bytes or prove its live regular-file, symlink, or hardlink status. Any future consideration of a working-tree control would require a separately authorized, independently reviewed identity/mode/link binding and an appropriate exact-source binding; none is provided or authorized here.

## Digest construction

The SHA-256 above hashes one compact, sorted-key ASCII JSON object with these exact fields:

- `schema`: `PINNED_PATH_POLICY_REVIEW_V1`; `base_commit`: the exact base above; `scope`: `EXACT_BASE_TREE_PATH_AND_MODE_METADATA_ONLY`.
- `checkout_authorized`: `false`; `preserve_existing_protected_boundaries`: `true`; `default_for_any_other_path`: `UNKNOWN_BLOCKED`.
- `category_rule`: `ROOT; named public prefixes; all other top-level prefixes assigned REDACTED_NN in ascending raw-byte order`.
- `encoding`: `base64-of-raw-git-path; rows-sorted-by-raw-git-path; canonical-json-sort-keys-compact-ascii`.
- `base_tree_entries`: one array row per exact base-tree entry, sorted by raw Git path bytes: `[standard_base64(raw_path), git_mode, classification, category]`. Names are included only in the in-memory canonicalization and are not printed in this packet. The two previously identified protected entries use `PROTECTED_EXCLUDED`; all other rows use `UNKNOWN_BLOCKED`.
- `controls`: an array in the order shown above. Each object contains `path`, `base_tree_presence`, `base_mode`, `candidate_mode`, `classification`, and `detached_review_required: true`, with the values in the binding records.

No blob ID, blob bytes, source digest, candidate value, or private filename is included in the displayed packet. The base commit ID is an explicitly supplied provenance reference, not a content inspection.

## Unresolved ambiguities and conflicts

1. **Exact grouping of the 429:** their per-path membership was not retained in the prior aggregate output. Therefore exact category counts cannot be recovered from the permitted inputs without an independently supplied metadata-only membership record. The ranges above must not be treated as precise counts.
2. **Denylist membership:** 22 entries were previously denied, but only two individual exclusions can be established from retained observations here. The other 20 remain blocked; the existing denylist remains in force.
3. **Control trust:** both detached bindings are unapproved; the workflow's live candidate is unbound and the manifest is outside the base tree. A manifest cannot serve as its own independent trust anchor.
4. **Scope and identity:** local index and base-tree path names and modes match, but object IDs, file bytes, working-tree status, link counts, untracked-file inventory, historical aliases, and filtered-transport safety were not checked. Metadata-only pinning cannot prove exact source identity or completeness of the workspace.
5. **Stale refs and provenance:** local HEAD matched the exact base. The GitHub main-ref match was an earlier observation and was not refreshed for this packet. The previously missing `a542fd8` was not recovered; no SHA equivalence is asserted.
6. **Approval and execution:** the earlier synthetic-test results are not evidence for a new checkout or commit. Exact-head metadata completeness, safe transport, validation, and fresh CI remain unverified. Platform-managed logs remain `NOT_VERIFIED_PLATFORM_MANAGED`.

**Smallest safe input needed to complete the requested 429-by-category table:** an independently provided metadata-only mapping or per-category tally for that already-observed cohort, without source contents, protected filenames, or protected evidence. Do not infer the missing memberships from names or file contents.

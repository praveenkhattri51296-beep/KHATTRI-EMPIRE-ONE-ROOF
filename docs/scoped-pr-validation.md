# Exact-head scoped PR validation

PR #64's owner delegation, including its protected-material and historical reads,
was specific to that PR. It is **not** extended to later pull requests or to a
new main commit. Starting with PR #66, the scoped job can materialize only the
explicit current-tree source list in the workflow. It uses a depth-1 Git fetch,
a blob filter and literal non-cone sparse paths. Its short-lived checkout token
is not saved in Git configuration; submodules and LFS are not enabled. No
artifact is uploaded. The live owner-account authorization, repository, branch,
exact base and head, paginated changed paths, paginated comments, paginated
commit ancestry and control identities are checked before checkout. Selected
file bytes are bound to the exact head. Known protected/unverified paths and
their current blob aliases (against both head and base trees) are excluded and
verified unchanged; unknown historical aliases are not proven absent.

## Strict scope-control and bounded pagination

Live metadata verification uses dedicated, bounded cursor-paginated GraphQL
queries (never requesting patches, diffs, blob contents, or commit messages) and
re-verifies exact PR identity and exact response field schemas on every page:

- **Changed files (`files`)**: paginates up to 30 pages (page size 100, maximum
  2,999 changed files — strictly rejecting GitHub's 3,000-file truncation
  ceiling). Rejects missing/repeated cursors, empty non-final pages, count drift
  across pages, renames/copies, unsafe or case-colliding paths, forbidden names,
  archive suffixes, excluded paths, and any path outside the active allowlist.
- **Comments (`comments`)**: paginates up to 20 pages (page size 100, maximum
  2,000 comments) with duplicate `databaseId` rejection across all pages,
  requiring exactly one matching owner-account authorization marker across the
  entire PR thread.
- **Base ancestry (`history`)**: paginates up to 10 pages (page size 100, up to
  1,000 commits from HEAD) until the exact live `base_sha` is observed, with
  duplicate commit OID and cursor-cycle rejection.
- **Two-snapshot consistency**: `verify_live` collects the complete paginated
  files, comments, and ancestry snapshot before and after the head, running, and
  base tree checks, failing closed on any drift.
- **Control-file immutability**: for all non-bootstrap pull requests, changed
  paths are strictly restricted to `SCOPED_PATHS - CONTROL_PATHS` and head
  control blobs (`.github/workflows/control-plane.yml`,
  `scripts/scoped_pr_validation.py`, `config/ci-secret-scan-requirements.txt`)
  must match both the running workflow tree and live `main` base tree.

Candidate tests run only under the `pull_request` event, with a stripped
environment and no GitHub token. There are no token-bearing steps or action
post-hooks in that test job after candidate code executes. A **separate clean
runner** performs the final live authorization check and requires the scoped
test job to have succeeded. The test log stays in runner temp and is checked
by a pinned offline detector; the detector is heuristic and, without OS
isolation, its result is not proof against malicious test code. Git protocols
are restricted in the test environment, but arbitrary code can still access the
network or other runner files. These measures are not a security sandbox.
Platform-managed logs are outside this check.

## Dedicated bootstrap from `main`

Changing a control file or the scoped path list requires a separately reviewed
bootstrap. The earlier CH1 schedule bootstrap was pinned to PR #87 and its own
historical base; that exception is not reused for later changes.

The follow-up for merged PR #391 is pinned to PR #392, branch
`arena/03c7b6b6-youtube-uploader`, and exact `main` base
`9a701048c54191ba0023f205b01b9c8f06b5a29b`. It adds the 23 paths from #391 to the restricted scoped checkout list and
includes a read-only data catalog of regression-test dependencies needed to
materialize selected tests under sparse checkout. The 23-path set remains pinned
in `PR391_SCOPED_PATHS`; catalog entries are bounded, regular-file, non-excluded
paths, are bound to the catalog blob hash, are required to match the base tree,
and are excluded from eligible PR changes. The main-scoped fetch list and the
pre-checkout verifier copy must match the same allowlist.

- Only that exact `pull_request` identity may update scoped control files.
- The bootstrap PR's changed-file set is exact and limited to five files:
  `.github/workflows/control-plane.yml`, `scripts/scoped_pr_validation.py`,
  `docs/scoped-pr-validation.md`, `tests/test_scoped_pr_validation.py`, and the
  read-only data catalog `config/scoped-pr-test-support.json`. The catalog is
  hash-bound to the checked-out tree; its listed support blobs must match the
  base tree, and catalog entries are control paths that cannot be changed by
  candidate PRs.
- `verify_live` checks the base control blobs against hashes pinned in the
  candidate verifier, checks excluded paths unchanged, and retains bounded,
  two-snapshot metadata validation. The scoped test and clean-runner check must
  pass for the exact PR head.
- The bootstrap exception is **not** active on `pull_request_target`. That
  metadata-only guard intentionally rejects changed controls until the owner
  reviews and merges this dedicated bootstrap PR. This change does not grant
  protected/history reads, publishing authority, or privileged candidate-code
  execution; no check or gate is bypassed.

For post-bootstrap PRs on `main`, inspect the metadata-only target-event run for
the same exact base/head; a skipped job or unrelated success is not proof.
GitHub branch protection/ruleset configuration and target-event check placement
are not verified by this code, so this workflow alone does not guarantee that a
merge is blocked. The legacy full-history `audit` remains paused for main push,
schedule and dispatch events until a separate guard for an owner-approved
scope is implemented. A scoped PR pass is not full-suite, protected-data,
backup, live-service or release proof. GitHub's runner, API and owner account
remain trust dependencies, and this bootstrap still depends on explicit owner
review before merge.

## Exact owner-account comment

The single machine-readable comment must start with the marker and then a JSON
object containing exactly the fields below. Values in angle brackets must come
from the specific live PR; never copy them literally. The owner can revoke this
by removing or changing the marked comment, or setting `CONTROL_PLANE_STOP`.
A later head/base needs a renewed exact authorization. The owner account or an
agent acting on a specific explicit owner request may create it; the comment
must not imply independent review or protected access.

```text
OWNER_SCOPED_PR_VALIDATION_V1
{"schema":"OWNER_SCOPED_PR_VALIDATION_V1","owner":"praveenkhattri51296-beep","repository":"praveenkhattri51296-beep/youtube-uploader","pull_request":<number>,"branch":"<head-ref>","base_sha":"<base-sha>","head_sha":"<head-sha>","checkout":"shallow-sparse-current-tree","protected_reads_authorized":false,"history_blob_reads_authorized":false,"youtube_publish_authorized":false,"independent_review_claimed":false}
```

The pre-checkout verifier is embedded in the workflow, avoiding a source
checkout before authorization. Regression tests require that copy to match the
separate verifier. The clean-runner jobs fetch only that control file from the
running workflow commit through the fixed GitHub API origin, verify its Git blob
identity, and recheck live metadata without materializing the candidate tree.

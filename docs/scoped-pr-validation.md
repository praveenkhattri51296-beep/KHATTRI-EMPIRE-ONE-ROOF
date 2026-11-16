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

A changed control or path list requires a separately reviewed bootstrap; the
normal `pull_request_target` lane deliberately cannot approve its own future
changes. The PR #79 bootstrap originates strictly from `main` commit
`183139b376742a7b57993f8280f7be4bf3923ea9` on dedicated branch
`arena/8672f315-youtube-uploader` to add the reviewed non-excluded
`owner-guardian/*` source/test files and synthetic `legacy_package_verifier`
hardening paths to `SCOPED_PATHS` and include `test_legacy_package_resilience`
and `test_owner_guardian` in `scoped_pr`:

- Only that exact `pull_request` identity may update scoped control files, and
  its changed paths are strictly restricted to `BOOTSTRAP_ALLOWED_CHANGES`.
- Even during bootstrap, `verify_live` verifies the live base tree still matches
  the pinned `main` control blobs, verifies excluded paths are unchanged and
  unaliased, and runs complete two-snapshot paginated checks.
- On `pull_request_target`, the bootstrap exception is never active: the old
  `main` verifier rejects control changes by design until the owner reviews and
  merges the dedicated bootstrap PR to `main`.

Both the scoped test and clean-runner final jobs must pass for the exact PR head.
For post-bootstrap PRs on `main`, also inspect the metadata-only target-event
run for the same exact base/head; a skipped job or an unrelated successful run
is not proof. GitHub branch protection/ruleset configuration and target-event
check placement are not verified by this code, so this workflow alone is not a
guarantee that a merge will be blocked. Forks, out-of-list changes,
renamed/copied files, stale heads, multiple marked owner comments, STOP,
truncated or cyclic pagination metadata, unsafe checkout, persisted Git headers,
or unavailable API fail closed.

The legacy full-history `audit` is **paused before checkout for main push,
schedule and dispatch events**: a live main ref does not itself authorize
protected or historical reads. Those main runs will report failure, not a
successful full audit, until a separate guard for an owner-approved scope is
implemented. Owner approval alone does not change the workflow. The old PR #64
full delegation is preserved only for that PR. A scoped PR pass is not
full-suite, protected-data, backup, live-service or release proof. GitHub's
runner, API and owner account remain trust dependencies; a bootstrap also
depends on owner review before merge to `main`.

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

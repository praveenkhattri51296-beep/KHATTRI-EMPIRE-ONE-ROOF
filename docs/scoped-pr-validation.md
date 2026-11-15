# Exact-head scoped PR validation

PR #64's owner delegation, including its protected-material and historical reads,
was specific to that PR. It is **not** extended to later pull requests or to a
new main commit. Starting with PR #66, the scoped job can materialize only the
explicit current-tree source list in the workflow. It uses a depth-1 Git fetch,
a blob filter and literal non-cone sparse paths. Its short-lived checkout token
is not saved in Git configuration; submodules and LFS are not enabled. No
artifact is uploaded. The live owner-account authorization, repository, branch,
exact base and head, changed paths, ancestry metadata and control identities are
checked before checkout. Selected file bytes are bound to the exact head. Known
protected/unverified paths and their current blob aliases are excluded; unknown
historical aliases are not proven absent.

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

For PR #66 only, the first run bootstraps from its exact owner-controlled Arena
branch and fixed base. The owner asked in Arena for the PR guard change and
PR #66 merge; an agent may record that request as the exact-head owner-account
comment below. This is not an independent human review. For later PRs, a
separate `pull_request_target` **metadata-only** job runs from trusted live
`main`; it does not check out or execute candidate code. It requires the head
workflow, verifier and scanner-requirements blobs to match that base, along with
the exact owner comment and other scope checks. The `pull_request` test job also
checks those base-control identities. A changed control or path list requires a
separately reviewed bootstrap; this lane deliberately cannot approve its own
future changes.

Both the scoped test and clean-runner final jobs must pass for the exact PR head.
For PR #67 and later, also inspect the metadata-only target-event run for the
same exact base/head; a skipped job or an unrelated successful run is not proof.
GitHub branch protection/ruleset configuration and target-event check placement
are not verified by this code, so this workflow alone is not a guarantee that a
merge will be blocked. Forks, out-of-list changes, renamed/copied files, stale
heads, multiple marked owner comments, STOP, truncated metadata, unsafe checkout
or unavailable API fail closed.

The legacy full-history `audit` is **paused before checkout for main push,
schedule and dispatch events**: a live main ref does not itself authorize
protected or historical reads. Those main runs will report failure, not a
successful full audit, until a separate guard for an owner-approved scope is
implemented. Owner approval alone does not change the workflow. The old PR #64
full delegation is preserved only for that PR. A
scoped PR pass is not full-suite, protected-data, backup, live-service or release
proof. GitHub's runner, API and owner account remain trust dependencies; the
PR #66 bootstrap also trusts its owner-controlled head workflow.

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

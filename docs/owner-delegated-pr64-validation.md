# Owner-delegated validation for PR #64

The repository owner authorized checkout, protected-material reads/extraction,
scanner and history checks, and subsequent PR #64 heads until validation is
complete. The agent recorded the owner's trusted-reviewer attestation and this
scope in [the owner-account comment](https://github.com/praveenkhattri51296-beep/youtube-uploader/pull/64#issuecomment-6879441618).
This is **not** an independent third-party review or evidence that any check
passed. It does not authorize publication of private contents.

For PR #64, CI checks the live PR and owner comment before checkout, requires the
head to descend from the initially authorized candidate, and verifies that the
running workflow's Git blob matches the head's workflow blob. It then checks out
the exact head with full history and revalidates the comment and clean checkout.
The guarded queue and final audit steps recheck the live head; scans run after a
failure only when authorization has also been revalidated. A changed or revoked
comment, stale head, unsafe checkout, or unavailable GitHub API blocks the run.
Other PRs are not covered by this full-history/protected-read delegation. PR #66
and later can use only the separately authorized, non-protected scoped lane
explained in [scoped-pr-validation.md](scoped-pr-validation.md); absent its
exact-head owner authorization, they fail before checkout. The previous
main-branch live-ref check was not a protected/history-read authorization:
main push, schedule and dispatch full audits are now deliberately blocked
before checkout until separately authorized. This produces failed main audit runs
rather than claiming that the full validation passed. The PR #64 checks trust
GitHub's runner/context and the owner-controlled PR workflow; they do not protect
against someone who can rewrite that workflow or its verifier.

`scripts/owner_validation_authorization.py` can bootstrap a clean local PR head
with `--event local-pr --head <exact-sha>` and a read-only GitHub token in
`GH_TOKEN` or `GITHUB_TOKEN`. Its fixed environment assignments identify the
context and expected head; **they are not a signature**. The guarded validator
and queue also consult GitHub live, so setting those assignments alone does not
authorize a run. The validator passes the token only to the queue's own
bootstrap, not to the tests or queued tasks. It reports counts and the head,
withholding command output. The separate CI artifact scanner checks bounded
job-controlled inputs and publishes only its redacted summary; it is not a
proof that the repository or platform-managed logs contain no secrets.

The old candidate pin/binding documents remain historical and explicitly
unbound. A matching pin or owner authorization is not independent review.
Recovery-delta evidence measures committed Git drift against the locally
tracked receipt; it does not contact Drive, refresh a backup, or prove a full
restore. Successful 69/69 validation and CI must be observed for the actual
final head before claiming merge readiness.

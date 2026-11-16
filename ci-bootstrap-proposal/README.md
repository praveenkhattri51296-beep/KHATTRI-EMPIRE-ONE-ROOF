# PR #73 — owner reconciliation and trusted CI proposal

**Historical instruction review and unapplied drafts; not a merge signal.** At the earlier instruction-only head `90204b24939c993d30f759ae7ab44e0458db96dc`, [PR #73](https://github.com/praveenkhattri51296-beep/youtube-uploader/pull/73) had base `e881ac15e04655d2e4cf9601bc1e523a503e5cb4`. The owner subsequently requested inclusion of the local code, fixes and deployment drafts in the same PR. Consult GitHub for the current head, diff, reviews and checks; earlier observations below are point-in-time, not status claims for the expanded head. The two-file metadata proposal does **not** cover the expanded scope and must not be applied as its CI fix.

The owner directs **all CH1 English-only, with no dubbing**, not merely A/B/C. Other channels retain their own rules. A CLEAN, B DARK-VOICE-V3 and C FIRST-PIC-V3 and their individual voices remain locked and unchanged. No podcast or lookbook projects without a new explicit owner direction.

**Latest CI direction:** the owner waived the hosted-green prerequisite for
proceeding with PR #73. Earlier green-first language below records the prior
request, not a new condition. Failed/skipped checks must still be reported as
such; this waiver is not a hosted pass, a recorded review, permission to change
GitHub protections, or a reason to misrepresent the PR scope. The later direction explicitly broadened
the requested source scope; exact-head coverage and actual code readiness remain necessary. An
[additive PR comment](https://github.com/praveenkhattri51296-beep/youtube-uploader/pull/73#issuecomment-6921763470)
records the waiver, exact head, test scope and local-only hosting work; the
head was rechecked unchanged after posting. A [later additive comment](https://github.com/praveenkhattri51296-beep/youtube-uploader/pull/73#issuecomment-6921942435)
records the 276-test selection and local dashboard UI update. No review, merge
or protection change was made.

## Earlier request and status, before the scope was broadened

The owner originally asked to merge the CI-green portion and move pending work to a later
PR. A GitHub read of the earlier `90204b2` head reported **zero successful check-run
entries, three failures and five skips**, `UNSTABLE`, and no recorded reviews.
That earlier PR diff contained only `AGENTS.md` and `CLAUDE.md`; other local
changes were not then in the PR. Checks apply to the whole head, not individual files,
so that result did not identify a hosted-green subset that could be merged. The
later owner request broadened the PR to include the local code and deployment drafts.

A fresh local, non-hosted run of `python3 -B
ci-bootstrap-proposal/test_instruction_candidate.py` passed 12 checks, and
both working instruction blobs matched HEAD. Those checks are not content
approval, trusted bootstrap authorization or hosted CI. At that earlier status
check, the remaining local work was unstaged and unpushed. Later inclusion of
source in the expanded PR does not make it reviewed, approved or deployed. No
branch, PR, guard, review or merge was changed by that earlier status check.

The earlier green-first sequence called for an owner-reviewed trusted-base
validation lane and genuine exact-head hosted checks. The later owner waiver
supersedes that hosted-green prerequisite for proceeding with PR #73, while
leaving the recorded failures, effective GitHub protections, honest local test
scope and the owner's merge decision intact. The automated checks below are not
a complete content review or an owner approval. The later owner request selected
this same open PR for the local code and deployment drafts; it did not authorize
changing the trusted base or bypassing GitHub protections. This session cannot
create or switch to another branch to bootstrap the trusted base. The owner also asserted ownership of the
legacy bridge and asked for direct execution; that is not proof that the old ZIP
is safe or that this session can access the laptop. No bridge code, credentials
or ZIP were executed, changed or shared.

## Earlier local execution, no deployment

After the owner asked to proceed without the failed hosted checks, a fresh local
run of `test_isolated_metadata_draft.py --full-current-tree` passed 138 synthetic
checks. It tests an **unapplied metadata-only proposal** in a disposable Linux
fixture; the changed instruction bytes are excluded, so this is not hosted CI or
content validation. A separate disposable Guardian selection passed 229 tests
against the **then-local working tree**, not the earlier `90204b2` PR head; the selections overlap and
must not be added as unique coverage. The 12 PR-instruction assertions remain
local and are not deployment tests. None proves cloud or Windows operation.

The existing YouTube dry-run workflow performs a full repository checkout and
full test discovery, which exceed the current protected-artifact/test scope; it
was inspected but **not dispatched**. No cloud deployment, workflow run, gate
bypass, secret-value read, bridge execution, approval or PR merge was performed.
An exact deployment target and production scope were not established.

The owner subsequently requested Railway/VPS configuration. The separate local
[`deployment` draft](../deployment/README.md) is a hosting **shadow probe**,
not the actual ecosystem; it was absent from the earlier PR head. Its original 21 standalone tests
passed; the expanded Guardian selection of 273, including 22 shadow/config
tests, a dashboard-route regression and 21 synthetic CH1 staging/template tests,
passed twice. After adding three dashboard hold/UI checks, the selection passed
276 twice; the UI tests initially reported two failures before the page was
corrected. The expanded disposable selection later passed **448 tests twice**,
including CH1/CH2 planning and fabricated archive-guard tests. A separate
development template uses the existing CH1 local-file observer, not the full ecosystem. The original Railway TOML was superseded by
IaC drafts after reviewing current deprecation guidance; both typechecked against
the SDK locally. Both VPS unit examples' syntax was checked locally.
No Railway/VPS service, container build, cloud deployment, trusted guard change
or hosted validation occurred. A synthetic test reproduced eight unprotected
package-download request variants before the local dashboard source was changed
to hold both routes without reading files. No historical archives were opened;
old/deployed copies are unchanged and the dashboard must not be exposed.

## Local instruction-content check — NOT hosted or approved

`instruction_content_gate.py` is a new **unapplied**, pure, byte-only aid for
reviewing this exact candidate. It checks the two supplied blobs are identical,
bounded and SHA-256-pinned; checks the layout and separate digests of the two
fenced historical reference blocks; and checks selected current CH1, owner,
panel and review statements only in the effective prefix. Its success-shaped
result is deliberately `CANDIDATE_MATCH_NOT_REVIEWED`, never an approval or
merge signal. It does not fetch files, use credentials, run candidate text,
validate GitHub metadata, prove secrecy, fully interpret the instructions or
establish owner review.

`python3 -B ci-bootstrap-proposal/test_instruction_content_gate.py` passed 18
local tests twice. One test reads only the current `AGENTS.md` and `CLAUDE.md`
with bounded no-follow reads; the rest use synthetic inputs. An initial run had
one test-fixture failure because the synthetic header swap accidentally restored
the original order; the fixture was corrected before the two passes. No source
policy or live workflow was changed. A genuine hosted content lane still needs
trusted-base-reviewed code, explicitly scoped current-blob access, independent
head/base and protected-alias checks, sanitized logs, a final live recheck, and
the designated owner's actual review. The existing metadata-only exception is
not upgraded or deployed by adding this local aid.

## Current instruction candidate

At the earlier `90204b2` head, only `AGENTS.md` and `CLAUDE.md` changed in the PR. Those instruction files are identical, regular non-executable files: 41,903 bytes, SHA-256 `8532f13ec0a8271a91c7b4795b22bdd23edf8fab72b9cc10d9ff8bc8e9732bab`, Git blob `b61b2f45727bda44819b3c16bf053983a45ec3c2`. The latest candidate records the owner's 26-original-label panel preference without inventing scores or health claims. It explicitly preserves the selected media and the later CH1 direction. The exact candidate still needs the designated owner's actual content review; these identifiers and a direction in chat are not approval.

The complete live File 04 was downloaded and re-read at Drive version 345, with all five comments and all eight replies in its one reply-bearing thread; pagination completed. Its 22,072 bytes matched SHA-256 `aa0fd0cee74d02072e15bf9bbbbe72410b0c1118033a14b45eeda1d8093b23bd` and the fenced version 319 reference exactly. After a new status reply, later metadata through version 349 reported the same body hash. The fence is **historical, unverified data**, not a live status display or execution queue. The Drive body still contains conflicting old A+B-only, voice-A-for-all and automatic CH1-dubbing instructions. It was not overwritten: the available Drive content-update tool does not expose a revision/ETag precondition, so a full read alone cannot rule out a concurrent edit. Future agents must recheck current content and comments.

`FILE04-RECONCILIATION-NOT-APPLIED.patch` (SHA-256 `2fbd8a7c69e71fd2ff0355d7823228455d713b589eb4e6ac9aeb283ae88a2ae9`) is a separate review draft that prepends owner corrections, records the owner's CH1 verification statement without inventing its scope, and marks the old body as historical data. Fixture checks verify that all 22,072 original bytes remain verbatim after the notice. It was not applied to Drive and is not owner approval of this draft. It predates the owner's newer 26-layer 24/7 security request and must not be treated as a complete current reconciliation or applied as-is. An additive File 04 comment `doco.5yEPUYZ9tb-2ODoY8Wyw9A` records that request as a target, not live service; version 356 metadata still reported the same body hash after the comment and its clarification reply. The last fully read body's numbered `RULE 04` concerns response presentation, so the owner should clarify whether this security request belongs inside that numbered rule or elsewhere in File 04. Before any live write, re-read the complete current body and all comments, resolve any new direction, obtain the appropriate review, and use a provider-enforced revision/ETag-conditional content update; stop if the version/content changed or that primitive is unavailable. A metadata read immediately before an unconditional write is not an atomic concurrency safeguard.

The [scoped-validation marker](https://github.com/praveenkhattri51296-beep/youtube-uploader/pull/73#issuecomment-6904734337) was updated in place under the earlier delegation for this exact base/head. Its scope remains shallow, sparse current-tree validation only; it does not authorize protected or historical reads, publishing, independent review, content approval or a bootstrap.

## Historical GitHub status at the earlier head

Refresh GitHub for the current expanded head; the observations below are not a
claim about newly triggered checks or reviews.

After marker renewal, [pull-request attempt 2](https://github.com/praveenkhattri51296-beep/youtube-uploader/actions/runs/43796764800) and [target-event attempt 2](https://github.com/praveenkhattri51296-beep/youtube-uploader/actions/runs/43796763079) failed before checkout. The latest `gh pr checks` listing shows `scoped-target-metadata` failed and `audit`, `scoped-final` and `scoped-pr` skipped. The rollup also retains `scoped-pr` and `scoped-final` failures from the other attempt. GitHub annotations show generic exit codes, not a detailed cause. Separately, the unchanged trusted verifier rejected the two changed instruction paths in a local read-only live-metadata rehearsal. This local result is not a direct hosted-log diagnosis.

Main's full audit remains deliberately paused before checkout. A bounded full-suite run on an older head had 659 tests, 7 failures and 3 skips; it is not a current-head pass. Effective rulesets remain unverified after an earlier HTTP 403. No owner review has been recorded. None of the local checks below is hosted CI success.

## Narrow metadata-only proposal — NOT APPLIED

`PR73-METADATA-ONLY-OWNER-RECONCILED-DRAFT.patch`, SHA-256 `cdbe3ff0cefa04b598b300e062b67edd855f5582acc405aa4681bbdb49a1aaf3`, is an unapplied review draft for the earlier two-file PR scope. It does not authorize or validate the later expanded scope. For PR #73 on its exact Arena branch, it permits exactly the two instruction files to be modified together as regular, non-executable blobs pinned to the candidate blob and byte count above. They remain **outside the scoped checkout**. Other PRs retain the original scope; STOP, exact base/head authorization, known protected-blob alias checks and trusted-control identity checks remain in the proposal.

This changes trusted policy and is not deployed on main or this PR. A Git blob ID is neither content review nor a SHA-256 safety proof. The proposed metadata-only lane does not inspect instruction contents and cannot prove secrecy, accuracy, absent unknown historical aliases, rights or release readiness. Even if hosted scoped checks later pass, they would **not test the changed instruction contents**. This draft is not a standalone fix for the owner's genuine-validation requirement and must not be deployed merely to turn the check green. A separately reviewed, explicitly authorized content-check lane is needed if hosted tests must inspect those bytes; its scope must account for the File 04 snapshot inside the instructions and must not authorize protected or historical-blob access by implication. The owner must separately review the actual instructions and any exception; automated tests are the other designated reviewer. Neither content nor bootstrap approval is recorded.

All other `PR73-METADATA-ONLY-*.patch` drafts and `PR73-INSTRUCTION-SCOPE-DRAFT.patch` are stale alternatives with earlier pins or broader scope. They are retained as history, not current proposals. The repository's `.gitattributes` disables Git's end-of-line whitespace warning only for these patch files: an unchanged blank context line in a unified diff is a required single space. It does not alter their pinned bytes or validate their contents.

## Local evidence — not live CI

- `python3 ci-bootstrap-proposal/test_instruction_candidate.py`: 12 integrity and string checks passed on Python 3.11 and an isolated Python 3.12.10 build; they are not semantic approval. A fresh disposable-copy run verified that the two working instruction blobs exactly matched PR head `90204b2`, then passed all 12 on Python 3.11; it was not hosted CI or owner review.
- `python3 ci-bootstrap-proposal/test_file04_draft.py`: the updated draft passed 5 fixture checks on Python 3.11. An earlier draft passed on both 3.11 and a local 3.12 build; that result does not cover the updated patch. The fixture verifies the entire source digest and draft digest before applying the patch, rejects changed source/patch bytes, and verifies the complete historical body is preserved. It performs no live update. An earlier heuristic scan flagged two high-entropy strings in the earlier test; they were the source and earlier patch SHA-256 digests, not suppressed. The later draft has not been covered by that earlier scan, and no scan proves secrecy.
- `python3 ci-bootstrap-proposal/test_metadata_proposal.py`: 138 selected synthetic tests passed on each local Python version, including the embedded pre-checkout guard. Only the fixture test's interpreter path is adjusted. The 3.12 build lacks some optional standard-library modules and is not the hosted runner. That older runner now correctly fails closed against the modified working-tree README rather than using it as trusted-base input.
- `python3 ci-bootstrap-proposal/test_isolated_metadata_draft.py --full-current-tree`: two fresh Python 3.11 runs passed the same explicit 138-test selection with zero skips, including the embedded pre-checkout guard. The runner verified the then-current HEAD/base tree metadata and known excluded-blob aliases, copied only the 55 scoped **then-current-HEAD** source blobs into a disposable fixture, and applied the draft there. It did not copy instruction or known protected blobs, historic versions, credentials or cloud data. Linux user, mount and network namespaces, a temporary chroot, read-only runtime and dropped capabilities were used; repository invisibility and one unreachable external route were smoke-checked. Earlier fixture attempts had seven Git errors because the chroot lacked `/dev/urandom`; binding that device into the fixture resolved them before the two successful runs. This does not prove a production security sandbox, content review or hosted CI. A smaller six-file mode passed the 11 draft-specific tests without reading current-HEAD blob contents.
- `python3 ci-bootstrap-proposal/rehearse_live_metadata.py`: current trusted policy rejects the changed paths; the **unapplied** draft accepts both exact event identities and rejects the previous blob. Fixture inputs are checked against trusted-base tree metadata; only the scoped files are copied, never the instruction files.
- `python3 -m unittest tests.test_snapshot_budget_gate`: 12 tests passed. The earlier non-destructive estimate of about 2.5 MB for 32 changed/untracked files is historical, not a current snapshot estimate. A later restricted estimate was 85 files and 3,243,584 bytes before subsequent edits; neither is a full snapshot guarantee. No cleanup or deletion was performed.
- A local heuristic secret scan found no findings in the instruction pair and reconciliation notice; this cannot prove secrecy.
- Six selected media and voice files' fresh Drive metadata and independently computed Dropbox block hashes matched previously reviewed local bytes. Drive read-only content restrictions were observed on all six; these do not lock Dropbox or prevent every kind of deletion. This is not a complete cloud inventory or full playback/rights/release verification.

## Cloud reconciliation and safe handoff

The [CH1-wide correction](https://drive.google.com/file/d/1DsbZ41RcePBPyh3k3KQ6RzTuILzlnE8k/view) is in both folders. The separately updated Drive clarification was re-read at version 4 and a byte-verified copy was added to Dropbox under a distinct name. The older same-named Dropbox clarification was updated with a revision-checked current-rule notice: its previous full text remains verbatim below the notice, and its prior revision appeared in provider history. Its current bytes intentionally differ from the Drive v4 copy. The Drive v4 sentence saying Dropbox was not yet updated is historical and superseded by this later notice. Do not infer a complete cloud sync.

A separately authorized, owner-reviewed trusted-base bootstrap with genuine automated checks is needed before this exception could become effective. This session is restricted to its current Arena branch and cannot create a bootstrap branch or push main. Do not bypass the failing checks or assume bootstrap approval or deployment.

Any future bootstrap needs a fresh scope and independently reviewed trusted-base controls; do not use this two-file draft or its old marker to authorize the expanded PR. Recheck exact base/head, obtain the designated owner's actual review and honor effective GitHub protections. The owner waived a hosted-green prerequisite for proceeding with PR #73, but failures and skips remain failures and skips. A subsequent content or base/head change needs renewed review. Even a scoped pass would not establish full audit, recovery, rights, playback or publishing readiness.

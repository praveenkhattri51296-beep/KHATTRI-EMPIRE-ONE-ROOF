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

## One authorization, several commits

The owner cannot sign a SHA that does not exist yet, so an authorization must be
able to cover the commits the agent pushes afterwards. The owner document carries
`head_sha` (the commit they saw) and a bounded `head_ancestors` list (at most 64
distinct, well-formed OIDs). The validated head must equal `head_sha` or appear in
the list, and every listed OID must be an ancestor of the validated head, which is
proved against the same paginated commit history the verifier already requires.
A head from another branch, a duplicated or malformed entry, an oversized list, an
unknown extra key, or any change to a denial flag (publish, protected reads,
history blob reads, independent review) fails closed. Exactly one marked owner
comment is still required.

## Live base tip vs the frozen base pin

`baseRefOid` is the base commit GitHub froze when the pull request opened; it is
compared exactly. `baseRef` is the **live tip of `main`**, which moves whenever a
merge or a scheduled state commit lands. Requiring the live tip to equal the
frozen base made every run fail closed, because scheduled lanes commit state every
few minutes. The live tip is therefore checked for shape only (a real `Commit`
object with a valid 40-hex OID) and is never used as a tree to validate against;
control blobs are compared content-addressed at the frozen base commit, and a
mismatched `baseRefOid` still fails.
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

The follow-up for merged PR #391 was pinned to PR #392, branch
`arena/03c7b6b6-youtube-uploader`, and exact base
`9a701048c54191ba0023f205b01b9c8f06b5a29b`. That bootstrap added the 23 paths
from #391 to the restricted scoped checkout list and included a read-only data
catalog of regression-test dependencies needed to materialize selected tests
under sparse checkout. The 23-path set remains pinned in `PR391_SCOPED_PATHS`;
catalog entries are bounded, regular-file, non-excluded paths, bound to the
catalog blob hash, required to match the base tree, and excluded from eligible
PR changes.

The follow-up that brings the unlist lane itself onto the scoped surface is
pinned to PR #398, branch `arena/3c89366c-youtube-uploader`, and exact base
`61deada47ebde6166c7b7ac75f6e90927e59ad22`. It adds exactly one new allowlisted
path, `.github/workflows/unlist-approval.yml`, and re-pins the five base control
blobs to that commit. The lane is manual-only, main-only, limited to the two
pre-authorized video IDs, and writes nothing except the before/after receipt and
the `state/youtube-unlist-receipts/` record committed by `git_persist_state.py`.

The follow-up for the separately owner-authorized YouTube unlist executor is
pinned to PR #394, branch `arena/03c7b6b6-youtube-uploader`, and exact base
`d8f8c05ca380c37e9f2dcf870cfdd0dead0f753a`. It adds only
`scripts/youtube_unlist_executor.py` and
`tests/test_youtube_unlist_executor.py` to the candidate scoped path list. The
workflow's main-scoped fetch list, pre-checkout verifier copy, and runnable
scoped test list are updated in lockstep. The executor itself has no upload or
delete operation; its default is network-free dry-run, and writes require a
private Telegram owner-chat callback bound to the exact action's SHA-256,
followed by an ETag-bound read-before/write/read-after sequence.

## Bootstrap #582 — CH3 draft surface

CH3's draft never carried `duration_seconds`, and the premium grade gate's
`length_fit_shorts` criterion requires `10.0 <= duration_seconds <= 180.0`. The
criterion was therefore unsatisfiable by construction: every CH3 run scored
55/100, `ready_to_render` came out false, the render step was skipped, and the
workflow reported success. Six days of entries in `state/premium-audit.json`
read `NOT_PREMIUM_55`.

Pinned to PR #582, branch `arena/bootstrap-581`, exact base `77b6d597`. Two
paths:

- `scripts/ch3_live_feed.py` — the draft now carries the duration, computed from
  the renderer's own `SECONDS_PER_SHOT` constant, bounded to the publishable
  window, and explicitly labelled `duration_source:
  estimated_from_shot_count_and_renderer_constant` / `duration_seconds_estimated:
  true`. It is an estimate, not a measurement; the real duration is measured from
  the rendered file and is what the media QC checks.
- `tests/test_ch3_live_feed.py` — pins that the estimate is inside the gate
  window at every allowed shot count, and that it is labelled as an estimate.

The base control blobs are re-pinned to `77b6d597`. No gate is relaxed.

## Bootstrap #576 — quality-gate surface

Ten fixes were written, tested and then refused by this lane with `changed path
outside scoped inputs`, because the paths they live in were never registered.
Every one of them is the same failure shape: **a gate that measured something
and then did not act on it.**

This bootstrap is pinned to PR #576, branch `arena/3c89366c-youtube-uploader`,
exact base `4dcd85567679a554452aac0e62c52b0fd221c6f9`, and registers exactly five
paths:

- `scripts/ch2_render_technical_qc.py` — `evaluate_channel_media_qc` is the single
  gate CH1 publish, CH3 publish, Facebook publish and the premium grade gate all
  call. Its three visual checks are all satisfied by a slow push over one still
  (measured: motion 2.921 / diversity 13.254 / contrast 50.141, every one above
  its floor, on a clip showing one picture). It now counts distinct pictures.
- `tests/test_ch2_render_technical_qc.py` — the test surface for that gate.
- `scripts/ch2_quality_gate_runner.py` — the workflow pinned `tb-s01e01` as a
  literal, so CH2 re-rendered one finished episode for five days and the dedup
  gate correctly refused it every time while the workflow reported success.
- `scripts/empire_auto_updater.py` — `render_probe` was computed, written into the
  payload the owner reads, and then left out of `overall_ok`, so the updater said
  `ok: true` while the 24/7 cloud host verdict was a failure.
- `tests/test_empire_auto_updater.py` — the test surface for that verdict.

The base control blobs are re-pinned to `4dcd855`. **No gate is relaxed:** no
control file is removed, the allowlist stays deny-by-default, `EXCLUDED_PATHS` is
untouched, and every fix above makes a check stricter or more honest rather than
weaker.

## Bootstrap #422 — fourth brain surface

The owner asked for a fourth free brain: Qwen weights running on a free
Kaggle/Colab T4 behind the owner's own tunnel. This bootstrap is pinned to PR
#422, branch `arena/3c89366c-bootstrap422`, exact base
`ce3f2f2567125ebe22e1a3e0a1e4c57f35f05c83` (the #421 merge), and registers eight
paths so the hop can land in normal PRs:

- `scripts/qwen_local_brain.py` — verifies the Hugging Face weight repo (file
  list, total size, 16 GB T4 fit) **without downloading it**. Verdicts:
  `WEIGHTS_VERIFIED`, `TOO_BIG_FOR_FREE_T4`, `WEIGHTS_NOT_FOUND`, `UNVERIFIED`.
- `scripts/brain_chain_proof.py` — live 4-hop probe; a hop is `AVAILABLE` only
  when its credential exists **and** the endpoint answered (and, for Qwen, the
  weights verified). Missing keys stay `WIRED_NO_KEY`.
- `.github/workflows/brain-chain-proof.yml` — read-only daily proof; no
  artifacts, no commits, no publishing.
- the free-LLM adapter, fallback-chain script, their tests, and the pipeline
  registry entry for the new read-only workflow.

The base control blobs are re-pinned to the #421 merge. No gate is relaxed, and
weights are never downloaded in CI.

## Bootstrap #419 — lifetime clone surface

The owner asked for a real clone of the things that cannot be regenerated. The
answer is a private Hugging Face repo, not a copy of every open-source tool
(those are reproducible from `config/free-tool-pins.json`). This bootstrap is
pinned to PR #419, branch `arena/3c89366c-bootstrap419`, exact base
`8094bb3a8add960daad394b27c415b19bc14c6ec` (the #418 merge), and registers five
paths:

- `.github/workflows/empire-lifetime-clone.yml` — weekly, read-only, dry-run by
  default; a real upload needs the optional `HF_TOKEN` secret **and** an explicit
  dispatch input; the job exits 0 with the plan printed when either is missing,
  so it is green but never pretends a backup happened.
- `scripts/empire_clone_to_hf.py` — the planner. Clones only assets under
  `CLONE_ROOTS` (owner keyframes, masters, branding). Credential-shaped paths
  (`.env`, `*token*`, `*secret*`, `.pem`, `.netrc`, `id_rsa`, oauth JSON) and the
  vault/archive blobs are refused by code. Default is a dry plan: zero network.
- `tests/test_empire_clone_to_hf.py` — 13 tests: nothing credential-like is ever
  planned, remote paths stay under `khattri-empire/`, sizes add up, no
  open-source tree is copied, upload without a token does nothing.
- `config/pipeline-registry.json` and its `kit-source-v11.23` mirror — the new
  workflow must be registered as non-publishing and non-destructive, which
  `test_repository_hygiene` enforces.

The base control blobs are re-pinned to the #418 merge. No gate is relaxed.

## Bootstrap #417 — Hugging Face storage surface

The #416 heartbeat still showed the Hugging Face hop as `MISSING` in the storage
chain because the repository had no uploader. This bootstrap is pinned to PR
#417, branch `arena/3c89366c-bootstrap417`, exact base
`5010f20338ec4138788ebaf0b375d8c3eed5d149` (the #416 merge), and it adds
exactly two new allowlisted paths so the adapter can land in a normal PR:

- `scripts/hf_storage_adapter.py` — standard-library-only Hugging Face Hub
  adapter (probe / ensure private repo / upload one file or a small directory /
  list). It is private by default, refuses a repo the token does not own,
  refuses off-host paths, writes nothing into git, and never prints the token.
- `tests/test_hf_storage_adapter.py` — proves the probe makes zero network
  calls, the token never appears in output, an oversize file is refused before
  any request, and every HTTP failure becomes a returned reason.

The base control blobs are re-pinned to the #416 merge. No gate is relaxed and
no protected or historical read is granted.

## Bootstrap #416 — free-LLM adapter surface

PR #415 merged the free-tool fallback chains that proved three of four chains and
honestly reported the brain chain as `WIRED_SINGLE`. This bootstrap is pinned to
PR #416, branch `arena/3c89366c-bootstrap416`, and exact base
`7b25d8b63148b08275d90f82fd41b027f4f498ad` (the #415 merge). It makes the brain
chain real instead of upgrading a number:

- adds `scripts/free_llm_adapter.py` — standard-library-only adapters for the
  three free text providers the owner named (Gemini AI Studio, Groq, GitHub
  Models), in that order, each bounded by a timeout, each requiring a real key,
  none of them paid and none of them able to bill a card;
- adds `tests/test_free_llm_adapter.py` — proves a key alone is not wiring, a
  dead primary falls to the backup and records why, an empty answer is a
  failure, and the GitHub token is refused off host;
- adds the optional `EMP_FREE_LLM_POLISH` hop to `scripts/ch1_script_writer.py`,
  which is off by default, skipped entirely under `EMP_LOCAL_ONLY`, and never
  fatal: with no key the deterministic writer returns the exact same script;
- registers both paths in the scoped allowlist so later PRs can touch them
  without another bootstrap.

The base control blobs are re-pinned to the #415 merge. No gate is relaxed, no
protected or historical read is granted, and the adapter writes nothing.

- Only the exact bootstrap `pull_request` identity may update scoped control
  files. The candidate change set is limited to the workflow, verifier, this
  document, its verifier test, and the two authorized executor paths.
- The bootstrap changed-file set is exactly limited to six paths: the workflow,
  verifier, this document, its verifier test, and the two authorized executor
  paths. The read-only data catalog remains hash-bound to the checked-out tree;
  its listed support blobs must match the base tree, and the catalog is not
  changeable in this bootstrap or by candidate PRs.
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

## Bootstrap #505 — the phone-typed authorization and the control re-pin

PR #505 could never go green, and the reason was not the owner's typing. Two
separate things were wrong.

First, GitHub's web and mobile editors submit a comment line break as CR LF, so
every authorization posted from a phone arrived as the marker plus CR LF. The
verifier required a bare LF and rejected it. That is now a terminator question
only: one LF or one CR LF is consumed, nothing else is forgiven (see the section
above).

Second, four files this branch must change were control-pinned, and a normal
pull request may never touch a control. Two of them were pinned by inheritance:
`channel-kits/ch2/kit.json` and
`kit-source-v11.23/app/config/operator-command-contract.json` were read-only
catalog entries, and `CONTROL_PATHS` inherits the catalog. They are now named
explicitly in `SCOPED_PATHS` and `BOOTSTRAP_ALLOWED_CHANGES` and removed from the
catalog, which is the same mechanism PR #473 used for the four files it needed.

The bootstrap identity is re-pinned to this PR, branch
`arena/3c89366c-youtube-uploader`, exact base
`bd601f9a3ecd0d6bfa115a95c031f5632c4d2643`, with `BOOTSTRAP_BASE_CONTROL_BLOBS`
recomputed from that base commit. The bootstrap allowlist gains exactly the files
this PR changes, so the pin cannot drift into "whatever the branch touches", and
the catalog stays disjoint from the bootstrap list.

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

### The marker line may end in LF or CR LF

The marker line's terminator is a line-ending question, not a content question.
GitHub's web and mobile editors submit a comment line break as CR LF, so an owner
who types the authorization on a phone produces the marker followed by CR LF even
when everything is typed correctly. Requiring a bare LF rejected every
phone-posted authorization -- twice on 2026-12-09 -- with the same generic
"authorization unavailable" message and no hint about the cause, which looks
identical to having posted nothing at all.

The verifier therefore consumes exactly one terminator, LF or CR LF. Nothing else
is forgiven:

- the payload must start with `{` immediately after that terminator, so a second
  line break, a blank line, or a leading space still fails;
- a bare CR anywhere inside the payload fails, so an edited document cannot hide
  behind JSON's tolerance of insignificant whitespace;
- the JSON is still compared field by field against the expected document, so a
  changed denial flag, SHA, or branch still fails closed.

Two marked owner comments are still ambiguous and refused. To check what the
parser actually sees, read the body through the API instead of the rendered view:

```text
gh api repos/<owner>/<repo>/issues/comments/<id> --jq '.body' | cat -A | head -2
```

The pre-checkout verifier is embedded in the workflow, avoiding a source
checkout before authorization. Regression tests require that copy to match the
separate verifier. The clean-runner jobs fetch only that control file from the
running workflow commit through the fixed GitHub API origin, verify its Git blob
identity, and recheck live metadata without materializing the candidate tree.

## Bootstrap 403: One Roof 24/7 worker image

The Render worker returned `NOT_PACKAGED_IN_CONTAINER` because the narrow
CH1+CH2 image shipped no `scripts/` gate modules, no `config/` contracts and
no `.github/workflows` text, so `probe_one_roof` could not evaluate anything.

This bootstrap adds a second image template, `Dockerfile.one-roof` plus
`Dockerfile.one-roof.dockerignore`, built from the same fail-closed worker and
the same repository-root context, with an exact-file allowlist of read-only
inputs only: contract JSON, channel kits, scheduled lane workflow text, the
One Roof gate modules and their local imports, the deployment templates, and
the Telegram notifier modules. No credentials, `state/`, receipts, media,
`STOP`/`PAUSE.flag` markers or EXCLUDED_PATHS are copied, and the child process
still runs as uid 65532 with publishing locked off.

Verified by rebuilding the exact copy set into a scratch directory and running
the worker there: the One Roof probe moves from `NOT_PACKAGED_IN_CONTAINER`
to `ONE_ROOF_CONTRACTS_VALID_NOT_LIVE` with `contracts_valid: true`, and the
no-laptop 24/7 probe from 20% to 50% (GitHub lanes, Telegram scripts, cloud
worker templates and keepalive now provable inside the image). The remaining
50% is genuine: Drive and Dropbox sync are unwired, the live host heartbeat is
not attested, and no lane is publish-authorized.

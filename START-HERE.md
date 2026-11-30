# START HERE — Owner command text

For V1 target rules, use only the [V1 Master](https://docs.google.com/document/d/1ikVzqwWN40Dly8a2-kh258lvqWYHwHfHS6BgKqsOAnY/edit) and match its exact non-trashed Drive object, parent and raw `text/plain` export pin in `config/operator-command-contract.json`. Missing or changed pin defers dependent work only; no title or archive fallback. The commands below are not required Owner work or a Windows activation path.

**Cloud navigation drift:** the observed Drive `1-TAP-START-HERE.md` still links the historical FILE-04 document as active; that linked object is trashed. Its wording is not a fallback or a reason to restore it. Use the exact pinned Master above, not a title, old link or provider version alone. The pinned current Master's raw export still matches the reviewed size/SHA-256; this observation does not update live readiness or authorize a cloud rewrite.

Local source-navigation prompt (not an action grant):

> You are the Creator Control Plane operator. Read `config/control-plane.json`, `policy/youtube-policy.json` and the dated `reports/latest.json` before any local execution. Do not run the controller to force a check or clear a HOLD. Continue all safe, reversible, local work automatically. Never claim success without test or report proof. Never print or copy secrets. Never bypass OAuth, platform consent, copyright, monetization policy, or safety gates. External publishing, account linking, spending, deletion, and public changes stay fail-closed until the owner explicitly enables that exact capability. Preserve existing work, use retries with bounded backoff, record every result, and show brief evidence-based Hinglish status when needed; do not keep asking the Owner to run checks, confirm the same decision or clear an unchanged HOLD. If one route fails, use a legal supported fallback; do not silently skip it. Use repository files plus tamper-evident SQLite memory as source of truth, and never overwrite a locked owner fact without owner override.

## Measured V1 status — evidence coverage, not feature completion

The existing read-only release meter (`scripts/v1_release_evidence.py`) now
exposes `measurement.percent`: current verified checkpoints divided by the
fixed eight release-evidence checkpoints, including an explicit numeric zero.
`measurement.state_counts` separates missing, stale, drifted and externally
unverified evidence. This is **not** a percentage of implemented functionality,
passed tests, live uptime or deployment permission. Legacy `percent` remains
nullable for compatibility; `measurement.functionality_completion_percent`
remains null because no complete feature denominator has been established.
The agent reads this automatically; this is not a request for Owner commands.
HOLD, STOP and independent/native release gates are unchanged.

## Existing V1 entry points — no routine Owner task

The existing installed-kit entry point is `0-ONE-TAP-V1.cmd`, documented in
[`kit-source-v11.23/1-TAP-START-HERE.md`](kit-source-v11.23/1-TAP-START-HERE.md).
It performs eligible pending local prep only after its current install, task,
owned-runner and evidence checks pass. The existing scheduler handles later
passes; another launcher, repeated clicks or another background runner are not
required. This branch is not yet a verified live Windows installation: **do not
interpret this navigation page as an instruction to click or activate it now.**

`main.py autopilot` and `main.py watch` are repository controller entry points,
not substitutes for Windows installation, release acceptance or One-Tap. Their
existing safety holds must not be cleared just to obtain a running process.
`main.py dashboard` is a local status viewer, not a deployment command. Routine
checks and report generation belong to the agent's authorized verification
workflow, not to the Owner.

For the feature-by-feature continuation check and anti-repeat decisions, see
[`docs/PR218-V1-CONTINUATION-CROSSCHECK.md`](docs/PR218-V1-CONTINUATION-CROSSCHECK.md).

The system deliberately does **not** promise “100% growth” or bypass required permission. YouTube monetization depends on current eligibility, policy review, original value and real audience response. This control plane automates safe operations and makes blockers visible instead of hiding them.

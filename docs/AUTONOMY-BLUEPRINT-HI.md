# Advanced autonomy blueprint — bina confusion ke

## Seedha sach

System safe local kaam, tests, audits, queue checks, stock alerts aur reports bina baar-baar pooche chala sakta hai. Lekin kisi account ka access, OAuth consent, public publish, paise kharchna, ya delete karna owner/platform permission ke bina karna security bypass hoga. Isliye architecture **maximum autonomy + minimum necessary gates** use karta hai, “mana kabhi nahi” nahi. Growth ya monetization 100% guarantee koi software nahi de sakta.

## Structure

```text
Owner command / schedule
        │
        ▼
Controller ── parallel agents: integrity, content, queue, credentials, policy
        │
        ├── SQLite WAL locked memory
        ├── hash-chain audit (tampering detect)
        ├── reports/latest.json proof
        └── dashboard (read-only, 10-second refresh)
```

### Autonomy levels

1. **AUTO:** read, validate, test, compile, report, content-stock calculation, queue inspection.
2. **AUTO-REPAIR:** only allow-listed reversible local fixes, bounded retries, audit trail.
3. **GATED:** OAuth/account link, public upload, cross-platform post, spend, deletion.
4. **DENIED:** credential bypass, fake engagement, copyright theft, policy evasion, secret logging.

## Memory lock

- Owner preferences and system rules are seeded once as locked facts.
- Normal agents cannot overwrite locked facts.
- Explicit `owner_override=True` is required for a deliberate owner change.
- Every memory change enters a SHA-256 chained audit log.
- SQLite uses WAL and busy timeout so concurrent readers do not corrupt normal writes.
- Cloud runners are ephemeral, so their `reports/latest.json` is retained as an artifact. Durable hosted memory requires an owner-approved persistent store.

## YouTube readiness and monetization

Before publish, each item should pass:

- original or provably licensed visuals/audio/script
- meaningful original value; no low-value repetitive mass production
- truthful title/thumbnail/description; no misleading claims
- community-guidelines and advertiser-friendly review
- synthetic/altered media disclosure where YouTube requires it
- rights provenance and source links retained
- no bought views/subscribers/comments, sub-for-sub, spam, or automation pretending to be people
- account security, recovery methods, and official OAuth

Eligibility thresholds and available program paths can change by country and over time. The authoritative live result is the channel’s **YouTube Studio → Earn** page and current official YouTube policy pages. The dashboard should report eligibility data from the official API/owner export when that adapter is connected; it must not guess approval.

## Sustainable growth loop

1. Build at least 14 ready days of original stock.
2. Publish consistently only after rights/quality gates.
3. Measure impressions, CTR, first-30-second retention, average percentage viewed, returning viewers, and subscriber conversion.
4. Change one variable per experiment; keep a control and minimum sample rule.
5. Convert winning long-form ideas into distinct shorts, not duplicate spam.
6. Weekly: stop weak formats, expand winners, refresh titles/thumbnails without deception.
7. Keep human editorial review for sensitive claims and public release.

## Instagram / other tools

Use separate adapters with least-privilege official tokens (Meta Graph API for professional accounts where supported). Never use password scraping, cookie theft, challenge bypass, or private endpoints. A missing token is a visible `blocked` state—not a silent failure. The same adapter contract can cover Dropbox/Drive, but every platform gets isolated credentials and scopes.

## Operations

- `python main.py run` — one complete safe cycle and JSON proof.
- `python main.py watch` — continuous cycles every configured interval.
- `python main.py dashboard` — local dashboard.
- GitHub workflow `Creator Control Plane` — every six hours, tests first, no status artifact upload; a redacted scan attestation is verified in the same step.
- Config: `config/control-plane.json`; policy: `policy/youtube-policy.json`.

## Bounded repository verification queue (not live autonomy)

The existing `scripts/safe_improvement_runner.py` remains exact-checkout authorized and allowlisted; its reviewed queue pin, zero retries and per-task/total ceilings are unchanged. Queue-contract reads are capped at 256 KiB (including a post-read growth check); excessive JSON nesting returns a sanitized refusal before any queued task. This does not replace the reviewed queue digest or protect against hostile concurrent path replacement. Child stdin/stdout/stderr go to `DEVNULL`: output is neither buffered unboundedly nor persisted. Results retain exit status and timing only. After each snapshot-budget preflight, the runner rechecks STOP and recomputes elapsed time before starting the next task; slow preflight cannot grant a task the old remaining-time allowance. These are cooperative checks, not atomic cancellation or whole-process-tree containment. No scheduler, permanent service, live writer or automatic code modification is added. The queue is not activated merely by these source changes or fixture tests.

## Short owner report format

```text
TESTED: 11 tests + compile
FIXED: <verified fixes>
NEW: <implemented components>
BLOCKED: <exact external permission/credential>, impact, official solution
NEXT: highest-value safe action already queued
```

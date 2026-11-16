# Experimental cycle lock and fixture guardian

**Work in progress for the expanded PR #73; not deployed.** Check the live PR head for exact inclusion and hosted check status. No 24/7 uptime, global no-overlap, production readiness, backup, security certification, or Windows behavior is established. Continue to preserve the protected-artifact boundaries in `docs/CONTINUE-HERE.md`.

## What changed locally

- **Write-cycle hold:** the existing agents share a Python process, environment, configuration, memory and root; channel-named folders do not isolate them. The updated source therefore unconditionally blocks `Controller.assert_safe_cycle`, `Controller._run_once`, and the internal pipeline implementation before their actions. This also holds the ordinary CLI cycle/watch, public `pipeline_plan`, and dashboard run admission. No configuration field, environment variable or fixture marker releases this hold. A separate reviewed code change and genuine evidence are required before reconsidering it.
- This is a **local source hold, not deployment or a security sandbox**. It does not stop previously running or installed versions, direct lower-level operations, direct memory calls, dashboard memory initialization, or noncooperating/modified code. It cannot interrupt work already in progress and does not establish isolation or protect against a caller changing the code. The earlier PR head `90204b2` contained neither this source nor the hold; inclusion in a later PR head would not deploy it.
- On Linux, cooperating `Controller.run_once`, public `pipeline_plan`, and the fixture probe lock the same existing root-directory inode with nonblocking `flock`. Contention blocks instead of starting another action; no lock file is created or deleted. The root must be owned by the effective user, not group/world writable, and the lock rejects a final-component symlink and a changed identity. `Controller` resolves its root first, so aliases resolving to the same inode cooperate.
- This is an **advisory, same-inode, cooperating-process** lock. Old or noncooperating code, direct calls to lower-level operations or the internal `_pipeline_plan_locked` implementation, and different copies/inodes are not covered. ACLs, filesystem/mount semantics, hostile replacement after the check, host failure, and cross-host/distributed exclusion are not proven. It fails closed on unsupported platforms, including Windows.
- Controller construction no longer opens SQLite before the cycle safety and locking checks. Configuration reads are bounded and reject symlinks, hardlinks, unsafe ownership/write permissions, ambiguous JSON, and changes observed during a read; the public pipeline also requires explicit safe settings. These Linux-only checks do not prevent later noncooperating changes or establish ACL trust. Dashboard memory endpoints still initialize SQLite on demand outside the cycle lock. Lower-level operations remain write-capable; if the hold were removed, the ordinary pipeline would write local state and reports. Neither is authorized or tested here against real protected data.
- STOP is checked before locking and at the start of a guarded cycle, between memory seed actions and between pipeline steps. An idle watch checks it at nominal intervals of at most one second. Blocking filesystem calls, running agents, and already-started operations are not forcibly interrupted by the ordinary controller. A blocked watch or one returning attention, an error or a malformed result halts instead of silently retrying. A one-shot CLI run returns nonzero for attention/error. When a stop occurs after entry to the action phase, CLI/dashboard report `actions_started: null` and watch reports `interrupted` with nonzero exit rather than falsely claiming a clean stop or no action; this is uncertainty, not evidence that a write did occur.
- For the simulated future-release path in fixtures, malformed or unknown agent statuses and duplicate agent-result names count as errors, and exception text is not copied into agent reports. These checks do not prevent duplicate cloud operations or enforce separation between agents.
- `main.py autopilot` now holds automatic full test discovery: it returns a blocked result before constructing the controller. Some existing discovery tests can inspect or rebuild protected historical artifacts. The full suite and hosted CI have not passed.

## Fixture-only guardian probe

`autopilot/guardian_probe.py` is a small, fixed-purpose experiment, not a production supervisor. It requires an explicit absolute synthetic fixture root, a `.guardian-fixture-only` directory, and a `guardian-scratch` directory. Its preliminary checks reject the source checkout, its ancestors/descendants, symlink roots, and roots with `.git`. These checks and the marker are **not proof** that arbitrary data is synthetic; do not point it at real data or a real installation.

The worker checks metadata for only `guardian-scratch/__pycache__`, `worker.pyc`, and `worker.pyo`; it does not enumerate directories, follow those candidate symlinks, read file contents, or delete anything. Other residue is not assessed. `NO_KNOWN_RESIDUE` means only those three names were absent, not that a system is clean or healthy. The worker shares the cooperative cycle lock, receives a minimal environment, and emits no worker output. This is not an OS security sandbox or defense against a tampered interpreter/source.

The parent uses a bounded timeout and sends `SIGKILL` to the worker process group on STOP or timeout, then waits for the leader. It reports unconfirmed termination rather than retrying if that fails. These mechanisms are tested with synthetic child processes only; uninterruptible kernel I/O, process-group escape, unexpected descendants, PID/host failure, or a killed supervisor are not guaranteed safe. The fixed probe itself does not spawn descendants. No retries occur after a timeout, STOP, lock conflict, or worker error. The optional watch loop is merely an in-process loop: no service installation, independent watchdog, persistence, authenticated heartbeat, alerting, crash restart, or 24/7 monitoring is supplied.

## Reproducible isolated tests

From this working tree, run:

```sh
python3 -B scripts/test_guardian_fixtures.py
```

The runner reads only its explicit source allowlist using bounded, no-follow regular-file reads, copies it into a disposable temporary source fixture, starts tests with a minimal environment, and deletes only its own temporary fixture afterward. It does not perform full discovery, run a production cycle, contact cloud services, or copy protected packages or records. The selected tests cover the **unpatched unconditional hold**, cooperative multi-process contention, lock release after exception and process kill, STOP, unsafe paths/configuration, the public pipeline entrypoint, synthetic fixture inspection without deletion, timeouts/worker termination, environment minimization, and selected existing controller/dashboard/operations regressions. Some tests deliberately mock the hold **inside the disposable fixture** to exercise behavior behind it; they do not release it in the working tree or prove production authorization. Their results do not replace a designated owner review or required hosted checks.

The earlier 136-test selection passed twice in parallel after correcting an interruption test that had globally patched `time.sleep`, inadvertently affecting subprocess reaping. Before that correction, one of two concurrent 132-test runs failed; it is retained as a real test-harness finding, not omitted from the record. The corrected interruption/reaping test also passed 20 isolated repetitions with four concurrent test processes. With the 27 new retry-decision tests below, the selected fixture runner passed **163 tests twice** in parallel. After adding the project-registry tests, later selections passed **186 tests twice**, **187 tests twice**, and then **188 tests twice**. After adding the session-observer tests and connection-scope regressions, the selection passed **226 tests twice**, then **228 tests twice** with two extra transaction recheck tests, and **229 tests twice** after an observer liveness regression. It later included 21 Railway/VPS shadow-probe tests and passed **250 tests twice**. After a synthetic dashboard download-route regression and a Railway deprecation/config check, **252 tests passed twice**; with 21 synthetic CH1 staging/template tests, **273 passed twice**, and with three dashboard UI/hold checks, **276 passed twice** in disposable fixtures. The current expanded selection passed **448 tests twice**, adding explicit CH1/CH2 planning, secret-vault, Windows-source, and fabricated archive-guard cases without reading historical packages. The shadow probe is a hosting stub; the separate CH1 deployment draft packages the existing observer only. Neither is hosted CI or cloud deployment. These observations do not prove that every timing or termination case is safe.

A manual probe also requires an explicit `--fixture-root` and `--fixture-only`; `--watch` is opt-in. Use only a freshly created disposable fixture outside this source tree. Do not schedule or install it against real data while the scope and production controls remain unreviewed.

## Synthetic retry and hold decisions — not integrated

`autopilot/guardian_retry_policy.py` is a pure, unintegrated simulation module; no controller or existing service imports it. It does not contact a provider, sleep, run or stop a process, write a file, enforce a hold, or authorize any operation. The fixture-only caller supplies `assume_isolated_fixture` and a retry count: neither is verified isolation or a durable cross-process budget.

For synthetic read-only transient failures it suggests at most three retry delays after an initial attempt: 5, 10 and 20 seconds, plus bounded fixture-supplied jitter. Rate-limit suggestions also honor a bounded supplied cooldown; a missing cooldown holds rather than guessing. Authentication/permanent/unknown failures do not retry. Financial requests and ambiguous writes receive hold/reconciliation decisions, never approval. Loss of a shared monitor, a security incident, STOP, malformed inputs, or unverified isolation gives a global simulated hold; a layer-only hold is suggested only when the fixture explicitly assumes isolation. Public summaries contain fixed codes and delay only, not raw exceptions, URLs, paths or identities.

The 27 tests exercise these rules and malformed inputs, including a synthetic URL and assertions that planning performs no file, socket or sleep I/O. They do **not** establish a running retry loop, real rate-header handling, authenticated caller, persistent counters, actual channel isolation, provider idempotency, financial authorization, global log sanitization or a safe production integration. A real implementation requires separately reviewed adapters, state, clocks, isolation and failure drills; the unconditional cycle hold remains unchanged.

## Project metadata reservation — not integrated

`autopilot/project_registry.py` adds a dedicated local SQLite metadata prototype
for distinct future project IDs, proposed namespaces, bounded collision handling
and exact-request replay. Thirty-four synthetic tests cover read-only request
lookup, changed requests, existing names, schema drift, temporary triggers,
attached databases, local concurrent threads and processes, and preservation of
existing rows; the Guardian fixture selection includes them.

A new synthetic reproduction exposed a real limitation in the earlier prototype:
a TEMP trigger on the main table could delete existing rows while reservation
still reported `RECORDED`, and a TEMP trigger could write an attached database.
The revised prototype rejects connections with attached databases or any TEMP
schema objects before starting a transaction and checks again inside the schema
verification. Tests exercise both reproductions without touching real data, and
also check initialization, lookup, shadow tables and an empty TEMP schema.

The caller supplies a **trusted, dedicated, unshared** connection; these checks
are not a sandbox against a hostile or noncooperating caller changing that
connection, SQLite callbacks, the filesystem, or database bytes. They do not
prove a database is genuinely fresh or validate its path, ACL or storage. The
module neither opens a path nor stores credentials, creates folders,
authenticates an owner, starts workers or grants permissions. Project metadata
is plaintext. Do not use a Drive-synced/network SQLite database for multi-device
coordination. A metadata reservation is not real access isolation, provider
idempotency, a deployed service or 24/7 operation. See [the owner vault and
project plan](OWNER-VAULT-AND-PROJECTS.md).

## CH1 same-host session observer — not a dead-man service

The separate [`CH1 continuity guide`](CH1-CONTINUITY.md) describes the new
`scripts/ch1_session_observer.py`: it starts one local read-only CH1 watcher,
checks sequence/shape and silence, emits fixed-code exceptions, and attempts to
stop its direct child on failure or STOP. Thirty-two synthetic tests include an
actual observer/watcher pair using six synthetic files and synthetic pins. A
session instance reported its first matching local check and was running at the
last process check. The previous standalone watcher and, later, the preceding
observer were stopped after replacement processes reported their initial match.
There is no external notification, durable hosting,
authenticated heartbeat, automatic restart, or independent failure domain.
Silence does not establish health and no universal termination guarantee is
made.

## Isolation and deduplication: design requirements, not implemented controls

- Treat each authorized project/platform pair (for example CH1/YouTube, CH1/Instagram, CH2/YouTube and CH2/Facebook) as a separate security boundary: separate runtime identities, credentials, queues, state, storage permissions and egress rules. Keep Trading in a completely separate trust domain with no access from the channel workers; its runtime and contents are outside this prototype. CH3 remains standby unless separately authorized. Folder names and a shared owner account are not proof of any of these controls.
- Start with default-deny access. A coordinator, if separately approved, may receive only narrowly defined non-sensitive health metadata; it must not inherit project credentials or the projects' data stores. Any content crossing a boundary requires explicit scoped authorization and provenance. Test denial against traversal, symlinks, inherited handles/environment, shared storage and network paths using synthetic data under each actual runtime identity.
- Duplicates require per-boundary transactional idempotency, not deletion by filename or matching hash. A future scoped ledger should bind a stable source identity, project, platform, operation and version to a unique request, record conflicts instead of overwriting, and use a durable outbox with fenced concurrency. After an ambiguous provider response, reconcile the same provider operation before retrying; where a provider cannot enforce or reconcile idempotency, duplicate prevention remains unproven. Intentionally distinct copies and historical evidence must be preserved.
- A synthetic `unshare` invocation in this sandbox completed, but it only establishes that this specific probe ran; it does not demonstrate a hardened namespace, least-privilege identities, cross-platform enforcement, or isolation of the actual workload.

## Before any future production proposal

Review the exact scope and owner permissions; identify every write-capable entrypoint and all writers; implement and independently test real identity, process, storage and provider boundaries; design a trusted lock namespace and tested local filesystem/ACL policy; define crash/restart and interrupted-write recovery; independently observe actual service/host health; implement safe monitoring and alerting; verify STOP and timeout behavior for the *real* workload; and obtain the required owner review and appropriate independent validation. The owner waived the hosted-green prerequisite for proceeding with PR #73; this does not turn failed checks into passes, change GitHub protections, or establish deployment readiness. Keep cleanup detection-only unless a specific, reviewed deletion scope is authorized. These steps and a separately reviewed trusted-base CI bootstrap remain pending. No absolute 24/7 uptime or zero-risk guarantee can be inferred from a local fixture.

# Railway/VPS hosting rehearsal — shadow and CH1 observer drafts

**Review drafts for the expanded PR #73; not production or deployment.**
Consult the actual GitHub PR head and checks for the current inclusion and status.
The shadow probe and separately prepared CH1-observer templates do not replace
or activate the existing CH1/CH2/CH3, Instagram, Facebook or Trading architecture.
Writing or testing these files has not installed or started a persistent
controller, dashboard, observer, scheduler, publishing, trading, cloud sync or
alerts; tests do start temporary observer processes against synthetic files. No
media or credentials were copied to a provider. Do not treat the drafts as a
running 24/7 ecosystem or as a merge signal for PR #73.

## Why the full ecosystem is held

At the earlier instruction-only PR head, hosted checks failed or were skipped
and no content review was recorded; consult GitHub for the current head.
Local fixture tests are not hosted CI. The owner waived a hosted-CI-green
prerequisite for proceeding with PR #73; the actual failures/skips remain visible
and this does not change GitHub protections or authorize false status claims.
The write-capable working-tree controller remains unconditionally held; earlier
installed copies are unchanged. Financial actions require explicit owner sign-off.

The earlier dashboard source mapped two historical package downloads before
authentication. The **local working-tree** source now holds both routes before any
file read, including for an authenticated session. The synthetic route test
first reproduced eight failing request variants against the earlier code and
then passed after the fix; no archive bytes were read. The local landing page
now marks both downloads as held and retains old instructions only as historical
reference. Two new UI assertions failed before that update and passed afterward.
Deployed/old copies are unchanged. This narrow mitigation does not make the
dashboard internet-safe: do not expose it publicly. Hosting this shadow probe
does not start that dashboard or authorize a worker.

## What this draft does

- `shadow/shadow_probe.py` is a small Python standard-library-only process with
  fixed responses. `GET /livez` returns 200 for **this probe only**; `GET
  /readyz` returns 503 because ecosystem readiness is unverified. Neither
  endpoint reads repository data, starts automation, authenticates a user or
  verifies a backup. Request paths and headers are not logged.
- Shadow mode requires `SHADOW_PROBE_MODE=1`; the default bind is loopback. The
  only accepted binds are `127.0.0.1` and `0.0.0.0`, and `PORT` must be a valid
  nonzero TCP port. A public bind is for the tiny shadow probe only, not the
  existing dashboard. It is not a hardened public application or DoS defense.
- `shadow/Dockerfile` and `shadow/.dockerignore` define a draft Railway
  smoke-test image that copies **only** the fixed shadow process. The Python
  base tag is not digest-pinned; this environment has no container engine, so
  the image/build and provider behavior have not been tested.
- `railway/railway.ts` is an unapplied named-partial Railway IaC draft for a
  single shadow probe. It declares no GitHub source, public domain, volumes,
  secrets or existing services. The no-source setting means that code still
  needs a separately scoped source/deployment; this file does not upload it.
  A partial is not a sandbox or guarantee that a plan cannot modify data.
- `vps/creator-shadow.service.example` is a non-installed, loopback-only systemd
  example with a dedicated user, read-only hardening options and bounded restart
  settings. Its paths/account and target OS need review; no service, user or
  firewall was created or changed.

Railway's [current IaC documentation](https://docs.railway.com/infrastructure-as-code)
says its older `railway.toml`/`railway.json` Config as Code is deprecated, new
services cannot use it, and legacy support ends 2026-12-01. The previous draft
is retained only as `legacy/railway.toml.example`, **outside** the shadow build
root; do not deploy it. Never blindly apply an IaC file to an existing project:
verify the intended project/environment and inspect a fresh plan for any
unintended changes, removals, data loss or cost. No plan, apply or migration has
been run. A provider's `/livez` healthcheck is a deploy-time check, not
continuous monitoring; [Railway documents this distinction](https://docs.railway.com/deployments/healthchecks).

The provider's repository access and build context are separate concerns. Do
not connect the whole repository to a build service until protected-artifact
checkout scope is reviewed; `.dockerignore` is not a Git-access or secrets
boundary. For a future scoped staging deployment, use only an
explicitly targeted, minimal context and service, without real provider keys;
Railway documents `--path-as-root` for scoped CLI uploads, but neither the CLI
nor provider access was available or tested here. Do not use implicit project
creation or give the probe real credentials.

## Existing CH1 local observer — separate, unapplied host draft

This draft reuses `scripts/ch1_session_observer.py`, its existing
`ch1_continuity.py` watcher, the selection-pin metadata and the existing safety
module. It checks **only six local copies**, never downloads or repairs media,
and is not a CH1 production/publishing worker. No provider integration,
external alert, authenticated heartbeat or independent watchdog is added.

- `ch1_observer/stage_context.py` prepares a **new**, private local build
  directory outside the checkout from seven fixed source paths; it generates an
  empty `scripts/__init__.py` and copies no media, archives or credentials. The
  selection-pin JSON **does contain owner-specific identifiers**, so review it
  and the exact upload scope before transferring a context to any provider.
  The script refuses pre-existing destinations, linked/hard-linked sources,
  changed selection pins, unsafe parent permissions and common read races. It
  never uploads or deletes; on a write failure a newly created partial folder
  may remain. These checks do not protect against every same-user race or make
  another provider's checkout safe.
- `ch1_observer/Dockerfile` runs the existing observer as a non-root user with
  `/mnt/ch1-input` as its expected local media directory. The staged image
  would include pin metadata but **no media**. Without separately arranged
  input copies it will report attention and exit. No image was built or run;
  the floating Python base tag is not pinned.
- `railway/ch1-observer.ts` describes a separate single-replica worker with
  **no declared source, volume, domain or credentials**. Its restart policy is
  `NEVER`: drift, missing input or STOP must not trigger an endless replay, but
  a crash will also stay down. The config does not enforce network egress or
  deliver alerts. It cannot provide continuous monitoring without more work.
- `vps/ch1-local-observer.service.example` runs the actual local observer under
  a dedicated account with a read-only input path and requests a private network
  namespace. Logical attention and STOP do not restart; abnormal terminations
  have a bounded restart policy. This is syntax-checked only, not installed or
  tested under systemd. Ordinary filesystem ACLs still matter, and same-host
  monitoring does not provide independent alerting.

For a future local-only context rehearsal, choose an **existing private parent
outside this repository** and an unused output name; the script will not create
or replace that parent and will not upload anything:

```sh
python3 -I -B deployment/ch1_observer/stage_context.py --output "$PRIVATE_STAGING_PARENT/ch1-observer-context"
```

Only synthetic staging and subprocess tests were run here; the real pinned
metadata has not been packaged or transferred by this work. Before any provider
upload, verify the exact new context, target project/environment, ownership,
cost, network boundaries and data handling; do not deploy from the whole repo or
assume `.dockerignore` controls what a provider or CLI initially uploads.

## Owner laptop: run the worker permanently (no cloud, no account)

The Owner designates the laptop as the 24/7 host. It runs while the Owner is
offline: close the lid's network and the process keeps looping, because nothing in
it depends on a session, a browser tab, or the Owner being present.

Owner KHATTRI's standing order (2026-11-19) replaces the earlier "monitoring only,
uploads are manual" framing. The laptop is the host. Auto-upload is the target.
What is still missing is not the host and not the intent -- it is two Owner-held
inputs: the OAuth refresh token (vault-only, never in Git) and the reviewed gate
bootstrap that makes `publish_authorized: true` an expected value.

So: the host is real, the loop is real, the credential is absent. Until both Owner
inputs land, the worker's normal state stays `MONITORING_READY_PUBLISH_LOCKED` --
not because the laptop cannot upload, but because no credential exists for it to
upload with. A green page is still not proof of an upload.

### One-time: create two files next to `worker.py`

Windows. Save both with **ANSI or UTF-8 without BOM**; `.bat` files break on a BOM.

**`START-WORKER.bat`** — runs until you close the window:

```bat
@echo off
title Khattri Sovereign Core - Local Worker
cd /d "%~dp0"
python worker.py --interval 60 --health-host 127.0.0.1 --health-port 8099 --open-browser
pause
```

**`RUN-ONCE.bat`** — one cycle, prints the full report, exits:

```bat
@echo off
cd /d "%~dp0"
python worker.py --once
pause
```

Double-clicking `START-WORKER.bat` opens `http://127.0.0.1:8099/` in the browser.
`127.0.0.1` means the page is reachable only from that laptop, never the network.

### Verify the file you are running

The worker does integrity checks on itself, but confirm the copy on disk first:

```bat
certutil -hashfile worker.py SHA256
```

Expected at this revision:

```
e6b2b2716e032236870ab601e797da42cf39ab63055729feb5e2bc103d9b76ed
```

If it differs, the file was edited after this commit. Re-download rather than run it.

### What a green page does and does not mean

Green means the read-only checks passed and every lock still reads false. It does
**not** mean CH1 is live, auto-uploading, rights-cleared, or deployed. Those stay
separate Owner steps, exactly as FILE 04 §E4 lists them.

### Cloud vs laptop: how each one actually works

These are two different mechanisms, and confusing them is how backups get lost.

**How you talk to me right now (cloud agent).** Your message goes to a remote
sandbox. Code runs there, in a disposable checkout of the repo. When the session
ends, that sandbox is gone. Nothing on it is durable, and it cannot see your
laptop's disk. That is why "check my laptop from the cloud" has no answer.

**How the laptop runs (local process).** A Python process on your own machine,
looping on its own timer, writing its own dashboard to `127.0.0.1`. It needs no
network round trip and no session. It keeps running when you are offline, and it
stops when the lid closes or the machine reboots.

So: the cloud is reachable-but-temporary; the laptop is permanent-but-unreachable
from here. Neither one is a backup of the other by itself.

### Backup: the automation is on hold, and that is deliberate

`personal-vault/auto-backup.ps1` exits with code 2 on its third line. That is not
a bug to route around — `personal-vault/README.md` explains the reason: the old
automation could **delete paths after a verification failure**, and its
test-restore cleanup still has no proven-safe design. A backup tool that deletes
when it fails is worse than no backup.

Do not remove that guard, and do not run old removal or cleanup scripts against
real data.

### What to do instead (3-2-1-1-0, no automation)

The vault contract requires three copies, two media types, one offsite, one
offline-or-immutable, and zero unverified restore errors. Done by hand:

1. **Copy 1 — laptop.** `C:\` working copy. Never the only one.
2. **Copy 2 — external drive.** Plug in, copy, unplug. Unplugged is the point:
   ransomware and sync errors cannot reach a drive that is not connected.
3. **Copy 3 — Drive, encrypted only.** Upload the **Cryptomator container**, never
   loose plaintext. `owner-priv.pem` and its passphrase live in the encrypted vault
   and nowhere else (RULE 10).
4. **Verify, do not assume.** Re-open one file from each copy after writing it. An
   unopened backup is a hope, not a backup.

Never upload plaintext private keys to Drive, Dropbox or Git. Never let a sync
client watch the vault directory — a sync that mirrors a delete deletes the backup
too.

### Keep-awake, and what it honestly cannot do

Windows suspends the process tree on sleep. `keep_awake.py` holds
`SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` so the worker,
heartbeat and bridge agent are not suspended while the machine is plugged in.

It does **not** set `ES_DISPLAY_REQUIRED` — the screen may still turn off. That is
the smaller claim and the true one.

And it cannot **wake** a laptop that has already slept. Nothing running inside a
suspended process can. If the lid-close action suspends the machine, the worker
pauses until the machine resumes. Fix that in Windows power settings
("When I close the lid → Do nothing"), not in software.

### Safe cleanup of old workshop clutter

`safe_cleanup.py` is DRY-RUN by default. Nothing is deleted, ever:

```sh
python safe_cleanup.py --root <workshop> --min-age-days 30            # preview only
python safe_cleanup.py --root <workshop> --min-age-days 30 --apply    # archive + manifest
python safe_cleanup.py --rollback <path>/cleanup-manifest.json        # put it all back
```

`--apply` **moves** folders into `SAFE-ARCHIVE/` and writes a SHA-256 manifest so
the move reverses exactly. It refuses, by name **and by content**, anything matching
`client_secret`, `token.local`, `owner-priv`, `.pem`, `.kdbx`, and any folder under
vault / cryptomator / trading / finance, plus the three protected Drive IDs and the
active v11 core.

The content check exists because a folder named `old-build` can contain a key file.
An earlier version of this script archived one such folder; the fixture test caught
it and the check was added.

## Local tests

```sh
python3 -B deployment/tests/test_shadow_probe.py
python3 -B deployment/tests/test_ch1_observer_context.py
python3 -B scripts/test_guardian_fixtures.py
```

The expanded disposable Guardian selection of **448 tests passed twice**,
including CH1/CH2 planning, synthetic vault and archive guards, 22 shadow/config
tests, four dashboard route/UI tests, and 21 CH1 context and template tests;
these groups overlap. No historical protected archives were copied. The CH1 integration test assembled
and ran the existing observer against six synthetic files and synthetic pins,
then sent SIGTERM and observed `STOP_REQUESTED`; selected media and providers
were not accessed. Both IaC drafts typechecked locally against Railway SDK 3.17.0
and TypeScript 5.9.3 in a disposable environment. `systemd-analyze verify` accepted both VPS example units'
syntax in this Linux sandbox, not an installed service or a target-VPS test.

The tests use loopback and synthetic inputs only. They verify fixed liveness,
held readiness, method/route behavior and draft configuration; they do not
provision Railway or a VPS, execute the historical packages, inspect a protected
archive, run the existing dashboard, access an external provider, authenticate a
host, or prove failover, storage durability, backups, production isolation or
24/7 uptime. A green hosting smoke check must never be interpreted as a green
CH1/CH2/CH3, social or Trading service.

Before a real ecosystem deployment, review exact source/build inputs and the
whole dashboard threat model, define actual per-project identities and
permissions, choose secure persistent state and test backup/restore, and create
independent health/alert delivery. The owner's PR #73 CI waiver does not turn a
local fixture into hosted or deployment evidence; verify the exact deployed code
and actual host behavior and preserve any effective GitHub protections. Real
provider account changes, costs and financial operations remain separate; this
local draft has not performed them.

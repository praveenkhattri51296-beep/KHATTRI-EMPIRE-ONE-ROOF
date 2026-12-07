# One Roof status

**The 24/7 worker did not answer at 2026-12-07T22:43:55.049982Z** (`OSError`).

<<<<<<< HEAD
That is downtime evidence, not permission to publish. Nothing was authorized or changed. See `state/one-roof-live.json`.
=======
- **Probe time:** `2026-12-07T22:39:45.176085Z`
- **Container live:** `True` (worker cycle `15`)
- **One Roof state:** `NOT_PACKAGED_IN_CONTAINER` — contracts valid: `False`
- **Container image packaged for probes:** no (container is still the narrow image)
- **No-laptop 24/7 checkpoints:** `1/10` (`10.0%`)
- **Publish authorized by this file:** `False` (always false)
- **Uploads performed by this file:** `0` (always 0)

## Lanes

| Lane | Live state | Blocked on |
|---|---|---|
| CH1 | `OWNER_PROTECTED_STATUS_ONLY` | owner-protected status only |
| CH2 | `NOT_PACKAGED` | production readiness |
| CH3 | `NOT_PACKAGED` | live research feed |
| FACEBOOK | `NOT_PACKAGED` | verified CH2 release |
| INSTAGRAM | `NOT_PACKAGED` | independent content |
| TRADING | `LOCKED_CANON` | locked by canon |

## Checkpoints not yet proven

- `cloud_worker_templates_and_healthcheck_wired`
- `drive_automated_cloud_sync_wired`
- `drive_mapping_and_security_verified`
- `dropbox_automated_cloud_sync_wired`
- `dropbox_sync_and_security_verified`
- `github_ch1_and_notifier_workflows`
- `github_one_roof_and_ch2_workflows`
- `live_cloud_host_heartbeat_attested`
- `telegram_gates_and_notifiers_wired`

## How to read this page

- `publish_authorized` and `uploads_performed` stay false/zero by design: this
  page mirrors a read-only probe, it never grants a publish.
- If `Probe time` is older than ~20 minutes, the 24/7 runtime is down. That is
  the evidence; nobody has to be asked.
- A lane in `BLOCKED_*` is failing closed on purpose. Nothing publishes from
  a lane that is not proven ready.

Runtime map (GitHub cron + Render, no laptop) and the honest not-done list live
in `docs/ONE-ROOF-STATUS.md`.
>>>>>>> origin/main

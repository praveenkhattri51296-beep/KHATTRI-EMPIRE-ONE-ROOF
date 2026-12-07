# WORKFLOW HEARTBEAT — what runs without you

Generated `2026-12-07T23:00:45+00:00`  ·  **12/13 lanes live = 92.3%**

A lane is LIVE only if its scheduled workflow exists **and** its own state file is fresher than 24 hours. Scheduled but silent is not live.

| Lane | Status | Last evidence |
|---|---|---|
| CH1 | **LIVE** | present · 0.3h old |
| CH1-publish | **LIVE** | present · 15.5h old |
| CH2 | **WIRED-IDLE** | CH2_QUALITY_GATE_RUNNER_V1 · 32.3h old |
| CH3 | **LIVE** | CH3_TOPIC_ROTATION_V1 · 9.4h old |
| INSTAGRAM | **LIVE** | INSTAGRAM_TOPIC_ROTATION_V1 · 8.7h old |
| FACEBOOK | **LIVE** | ARMED_24X7_FAIL_CLOSED · 14.0h old |
| TELEGRAM | **LIVE** | present · 14.6h old |
| KEEPALIVE | **LIVE** | ONE_ROOF_LIVE_STATE_V1 · 0.1h old |
| SNAPSHOT | **LIVE** | ONE_ROOF_LIVE_STATE_V1 · 0.1h old |
| WATCHDOG | **LIVE** | WATCHDOG_HEARTBEAT_V1 · 7.6h old |
| TOKEN | **LIVE** | EMPIRE_TOKEN_LIFECYCLE_STATE_V1 · 14.2h old |
| AUTOUPDATE | **LIVE** | EMPIRE_AUTO_UPDATE_V1 · 14.6h old |
| CONTROL | **LIVE** | BACKEND_AUDIT_RECEIPT_V1 · 0.1h old |

## Free-tool fallback chains — 3/4 proven

| Chain | Live | Backup | Status |
|---|---|---|---|
| brain_script_writer | `local_topic_bank` | — | **WIRED_SINGLE** |
| gpu_render | `cached_keyframes` | cpu_10x_cinema | **PROVEN** |
| storage_backup | `github_releases` | google_drive, dropbox | **PROVEN** |
| voice | `kokoro_onnx` | edge_tts | **PROVEN** |

Owner click still pending for the cloud image: **no**


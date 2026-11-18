# CH2-Laptop-Sync Bridge — Sovereign Core v11

**Owner:** Parveen-Puri-Khattri-Owner (Exclusive Loyalty)
**Security:** Private only — Publish permanently locked
**Episode:** tb-s01e01 (ToonBaaZi CH2)

## Purpose

Bridge between three sides:
1. **Cloud backend** (`:8090`) — Sovereign Core v11 readiness worker
2. **Laptop side** — Windows laptop kit (v11) for owner-local control
3. **Drive backup** — Private encrypted backup of kits and attestations

Nothing is public. Nothing is published to YouTube. Owner loyalty = Khattri exclusive.

## Sides

### Cloud Backend (`:8090`)
- Schema version: 11
- Agents: 34/34 loyal
- Owner: OWNER_ED25519_VERIFIED
- Self-defense: SELF_DEFENSE_ARMED_GREEN
- Voice QC: verified
- Publish authorized: FALSE (locked)
- Deploy: Railway / Render / Fly.io / VPS using `deployment/ch1_ch2_worker/Dockerfile`

### Laptop Side (Windows)
- Kit: `Khattri-Sovereign-Core-v11-Laptop-Kit.zip` (79,938 B)
- SHA-256: `37d4db9c3c1edee71e3072584ee9f536e28fb9ce295dfb2f7425b5a3273e54bc`
- Drive folder: `00-KHATTRI-LAPTOP-24X7-CORE-V11` (`1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0`)
- Run `START-HERE.cmd` on laptop to verify and start

### Drive Backup
- Kit: `Khattri-YouTube-Legal-Uploader-v1.zip` (14,755 B)
- SHA-256: `bd5c3d96589ed43651e536a7d861c52eebaca58e31661f2389b9ddc89c96ea9b`
- Drive folder: `00-KHATTRI-YOUTUBE-LEGAL-UPLOADER` (`1AQGdK3-AAvqt0PLpgNuMZpKlHYNGu3W0`)

## Voice Cast Lock (tb-s01e01)

| Role | Voice ID | Status |
|------|----------|--------|
| GOLU | voice-46 | Identity locked |
| KHATTRI | voice-54 | Identity locked |
| ROCKY | voice-55 | Identity locked |
| PROFESSOR | voice-59 | Audition pending (1 cue: "Network unstable hai.") |

Exact takes: PENDING owner selection.
Table read: NOT started.
Release ready: FALSE.

## 24/7 Real Live — Reality Check

| Side | 24/7 Possible? | Requirement |
|------|---------------|-------------|
| Laptop | ⚠️ Only while laptop is on | Keep laptop powered, run `START-HERE.cmd` |
| Cloud VPS | ✅ Yes | Deploy Dockerfile to Railway/Render/Fly.io/VPS |

**Honest truth:** The sandbox `:8090` is live only during active sessions. For true 24/7, deploy the v11 Dockerfile to an external always-on host.

## Security Boundaries

- `claims_release_ready: false`
- `authorizes_external_publish: false`
- `publish_authorized: false`
- `auto_upload_enabled: false`
- Owner loyalty: `EXCLUSIVE_SINGLE_OWNER_PARVEEN_KHATTRI`
- No credentials, media, or EXCLUDED_PATHS copied in Dockerfile

## Files

- `bridge-config.json` — Bridge configuration (source of truth)
- `bridge-verifier.py` — Run to verify all sides are green
- `START-HERE.cmd` — Windows laptop startup script
- `PACKAGE-SHA256.txt` — Package integrity hashes

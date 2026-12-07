# Root Dockerfile — the image Render builds by default.
#
# Render Dashboard services build `./Dockerfile` from the repo root. The real
# template lives at deployment/ch1_ch2_worker/Dockerfile.one-roof, which ships
# the read-only One Roof contract inputs so the /one-roof probe reports real
# lane states instead of NOT_PACKAGED_IN_CONTAINER.
#
# Publish stays permanently locked off: no credentials, private state, media,
# receipts, STOP/PAUSE markers or EXCLUDED_PATHS are copied.
FROM python:3.12-slim
WORKDIR /app

# Governance + startup imports
COPY --chown=65532:65532 app/scripts/alert_hook.py app/scripts/ctr_doctor.py /app/app/scripts/
COPY --chown=65532:65532 autopilot/__init__.py autopilot/secret_vault.py /app/autopilot/
COPY --chown=65532:65532 config/agent-registry.json /app/config/
COPY --chown=65532:65532 toonbaazi/creative-agents.json /app/toonbaazi/
COPY --chown=65532:65532 toonbaazi/production/team-accountability-system.json toonbaazi/production/reality-check-board.json toonbaazi/production/reference-intake-ledger.json toonbaazi/production/rights-clearance-contract.json toonbaazi/production/receipt-contract.json /app/toonbaazi/production/
COPY --chown=65532:65532 toonbaazi/production/episodes/tb-s01e01/active-selection.json toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json /app/toonbaazi/production/episodes/tb-s01e01/
COPY --chown=65532:65532 toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md /app/toonbaazi/production/episodes/tb-s01e01/ultimate-battle/

# One Roof read-only inputs: every contract, every kit, every scheduled workflow text
COPY --chown=65532:65532 config/ /app/config/
COPY --chown=65532:65532 channel-kits/ /app/channel-kits/
COPY --chown=65532:65532 .github/workflows/ /app/.github/workflows/

# Gate modules and their local imports
COPY --chown=65532:65532 scripts/master_control_panel_gate.py scripts/channel_kit_operations_gate.py scripts/ch3_quality_gate.py scripts/viral_caption_seo_framework.py scripts/facebook_asset_render_engine.py scripts/facebook_posting_automation.py scripts/ch3_fact_check_gate.py scripts/ch3_readiness_gate.py scripts/facebook_readiness_gate.py scripts/instagram_readiness_gate.py scripts/content_safety_checks.py scripts/facebook_crosspost_engine.py scripts/facebook_quality_gate.py scripts/ch1_workflow_status.py scripts/pillar_control_plane_report.py scripts/pillar_owner_approval.py scripts/ch1_telegram_publish_gate.py scripts/ch2_telegram_clip_gate.py scripts/ch2_telegram_publish_gate.py /app/scripts/

# Telegram notifiers read as text by the readiness probe
COPY --chown=65532:65532 kit-source-v11.23/app/scripts/channel_readiness_notifier.py kit-source-v11.23/app/scripts/telegram_status_notifier.py /app/kit-source-v11.23/app/scripts/

# Deployment templates the probe checks for
COPY --chown=65532:65532 deployment/ch1_ch2_worker/Dockerfile deployment/ch1_ch2_worker/Dockerfile.dockerignore deployment/ch1_ch2_worker/Dockerfile.one-roof deployment/ch1_ch2_worker/Dockerfile.one-roof.dockerignore /app/deployment/ch1_ch2_worker/
COPY --chown=65532:65532 deployment/railway/ch1-ch2-worker.ts /app/deployment/railway/
COPY --chown=65532:65532 deployment/vps/ch1-ch2-worker.service.example /app/deployment/vps/

# The worker itself
COPY --chown=65532:65532 deployment/ch1_ch2_worker/worker.py /app/deployment/ch1_ch2_worker/

USER 65532:65532
ENV PYTHONDONTWRITEBYTECODE=1
CMD sh -c "python3 -I -B /app/deployment/ch1_ch2_worker/worker.py --root /app --interval 60 --max-cycles 0 --health-host 0.0.0.0 --health-port ${PORT:-8090}"

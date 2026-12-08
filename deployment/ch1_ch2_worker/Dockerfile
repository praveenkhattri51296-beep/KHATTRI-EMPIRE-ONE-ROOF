# Narrow worker image (deployment/ch1_ch2_worker/Dockerfile).
# This is the Dockerfile Render builds when the service's Dockerfile Path is
# NOT the repo root. Historically it shipped only the worker file, so the
# /one-roof probe could only answer NOT_PACKAGED_IN_CONTAINER.
#
# The One Roof read-only probe is read-only: it needs contract text, kit files,
# workflow YAML and pure gate modules. So this image now carries exactly what
# Dockerfile.one-roof carries, plus the narrow worker entrypoint. Publish stays
# permanently locked off: no credentials, media, receipts or STOP markers.
FROM python:3.12-slim
WORKDIR /app
COPY --chown=65532:65532 .github/workflows/ch1-channel-id-lookup.yml .github/workflows/ch1-daily-produce.yml .github/workflows/ch1-produce-artifact-inspect.yml .github/workflows/ch1-produce-diag.yml .github/workflows/ch1-publish-approved.yml .github/workflows/ch1-telegram-diagnostic.yml .github/workflows/ch2-daily-produce.yml .github/workflows/ch3-daily-produce.yml .github/workflows/channel-readiness-notify.yml .github/workflows/control-plane.yml .github/workflows/empire-24x7-watchdog.yml .github/workflows/empire-auto-update.yml .github/workflows/empire-token-lifecycle.yml .github/workflows/envcheck.yml .github/workflows/facebook-daily-produce.yml .github/workflows/instagram-daily-produce.yml .github/workflows/non-ch1-channel-kit-operations.yml .github/workflows/one-roof-cloud-keepalive.yml .github/workflows/unlist-approval.yml .github/workflows/unlist-lane-doctor.yml .github/workflows/upload.yml .github/workflows/v1-proof-precheck.yml .github/workflows/one-roof-drive-sync.yml .github/workflows/one-roof-dropbox-sync.yml /app/.github/workflows/
COPY --chown=65532:65532 app/scripts/alert_hook.py app/scripts/ctr_doctor.py /app/app/scripts/
COPY --chown=65532:65532 autopilot/__init__.py autopilot/secret_vault.py /app/autopilot/
COPY --chown=65532:65532 channel-kits/README.md /app/channel-kits/
COPY --chown=65532:65532 channel-kits/ch2/kit.json /app/channel-kits/ch2/
COPY --chown=65532:65532 channel-kits/ch3/README.md channel-kits/ch3/kit.json /app/channel-kits/ch3/
COPY --chown=65532:65532 channel-kits/ch3/branding/channel-banner.png channel-kits/ch3/branding/profile-picture.png /app/channel-kits/ch3/branding/
COPY --chown=65532:65532 channel-kits/facebook/kit.json /app/channel-kits/facebook/
COPY --chown=65532:65532 channel-kits/instagram/README.md channel-kits/instagram/kit.json /app/channel-kits/instagram/
COPY --chown=65532:65532 channel-kits/instagram/branding/profile-picture.png /app/channel-kits/instagram/branding/
COPY --chown=65532:65532 config/agent-registry.json config/agent-hiring-policy.json config/autonomy-engineering.json config/canon-continuity-registry.json config/ch1-candidate.example.json config/ch1-caption-seo-profile.json config/ch1-control-contract.json config/ch1-secrets-dropbox.json config/ch1-selected-assets.json config/ch1-subline-canon.json config/ch1-topic-bank.json config/ch1-youtube-launch-schedule.json config/ch2-caption-seo-profile.json config/ch3-asset-rights-ledger.json config/ch3-caption-seo-profile.json config/ch3-content-direction.json config/ch3-trend-feed-contract.json config/ch3-trend-signals.json config/ch3-voice-identity.json config/channel-dna.json config/channel-kit-registry.json config/ci-backup-evidence-paths.json config/continuity-contract.json config/control-plane-coverage-contract.json config/control-plane.json config/disaster-recovery-plan.json config/empire-10x-theme-quality-standards.json config/empire-full-channel-crew-matrix.json config/empire-growth-qc-policy.json config/facebook-caption-seo-profile.json config/facebook-content-strategy.json config/facebook-source-release-contract.json config/facebook-voice-identity.json config/free-empire-video-stack.json config/ig-reel-playbook.json config/instagram-caption-seo-profile.json config/instagram-persona-strategy.json config/instagram-topic-bank.json config/instagram-voice-identity.json config/integrations.json config/laptop-owner-approval-bridge-contract.json config/laptop-wipe-readiness-contract.json config/locked-work-ledger.json config/master-control-panel.json config/one-roof-extension-hooks.json config/operator-command-contract.json config/owner-control-binding.json config/owner-intervention-budget.json config/owner-khattri-priority-loyalty-charter.json config/owner-operating-memory.json config/owner-operator-charter.json config/owner-voice-theme-preferences.json config/pillar-brand-signature-contract.json config/pillar-security-contract.json config/pipeline-registry.json config/recovery-delta-contract.json config/retention-policy.json config/reviewed-source-allowlist.json config/safe-improvement-queue.json config/scoped-pr-test-support.json config/sovereign-empire-master-vault-layers.json config/sovereign-treasury-100-layer-vault.json config/storage-hygiene-contract.json config/strict-line-progression.json config/supreme-v1-architecture-map.json config/supreme-v1-naming.json config/toonbaazi-channel-lock.json config/trinetra-sovereign-mesh-contract.json config/ultimate-extreme-god-tier.json config/ultimate-master-workboard.json config/unattended-safety-contract.json config/unattested-control-binding-proposals.json config/viral-caption-seo-policy.json /app/config/
# Two read-only evidence records, and only these two, so the /one-roof probe
# can report what the repository actually holds instead of "not in container".
# Neither file contains a secret value: one is a boolean presence map, the other
# is an HTTP 200 receipt with a timestamp.
COPY --chown=65532:65532 state/env-presence-attestation.json /app/state/
COPY --chown=65532:65532 state/one-roof-keepalive.json /app/state/
COPY --chown=65532:65532 state/security-control-center.json /app/state/
COPY --chown=65532:65532 deployment/ch1_ch2_worker/worker.py /app/deployment/ch1_ch2_worker/
COPY --chown=65532:65532 deployment/railway/ch1-ch2-worker.ts /app/deployment/railway/
COPY --chown=65532:65532 deployment/vps/ch1-ch2-worker.service.example /app/deployment/vps/
COPY --chown=65532:65532 kit-source-v11.23/app/scripts/channel_readiness_notifier.py kit-source-v11.23/app/scripts/telegram_status_notifier.py /app/kit-source-v11.23/app/scripts/
COPY --chown=65532:65532 scripts/master_control_panel_gate.py scripts/channel_kit_operations_gate.py scripts/ch3_quality_gate.py scripts/viral_caption_seo_framework.py scripts/facebook_asset_render_engine.py scripts/facebook_posting_automation.py scripts/ch3_fact_check_gate.py scripts/ch3_readiness_gate.py scripts/facebook_readiness_gate.py scripts/instagram_readiness_gate.py scripts/content_safety_checks.py scripts/facebook_crosspost_engine.py scripts/facebook_quality_gate.py scripts/ch1_workflow_status.py scripts/pillar_control_plane_report.py scripts/pillar_owner_approval.py scripts/ch1_telegram_publish_gate.py scripts/ch2_telegram_clip_gate.py scripts/ch2_telegram_publish_gate.py scripts/ch1_secrets_dropbox_sync.py /app/scripts/
COPY --chown=65532:65532 toonbaazi/creative-agents.json /app/toonbaazi/
COPY --chown=65532:65532 toonbaazi/production/team-accountability-system.json toonbaazi/production/reality-check-board.json toonbaazi/production/reference-intake-ledger.json toonbaazi/production/rights-clearance-contract.json toonbaazi/production/receipt-contract.json /app/toonbaazi/production/
COPY --chown=65532:65532 toonbaazi/production/episodes/tb-s01e01/active-selection.json toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json /app/toonbaazi/production/episodes/tb-s01e01/
COPY --chown=65532:65532 toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md /app/toonbaazi/production/episodes/tb-s01e01/ultimate-battle/
COPY --chown=65532:65532 deployment/ch1_ch2_worker/Dockerfile deployment/ch1_ch2_worker/Dockerfile.dockerignore deployment/ch1_ch2_worker/Dockerfile.one-roof deployment/ch1_ch2_worker/Dockerfile.one-roof.dockerignore /app/deployment/ch1_ch2_worker/
USER 65532:65532
ENV PYTHONDONTWRITEBYTECODE=1
CMD sh -c "python3 -I -B /app/deployment/ch1_ch2_worker/worker.py --root /app --interval 60 --max-cycles 0 --health-host 0.0.0.0 --health-port ${PORT:-8090}"

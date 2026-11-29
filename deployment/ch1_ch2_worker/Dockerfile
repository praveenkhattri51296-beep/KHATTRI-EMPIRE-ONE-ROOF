# Sovereign Core v11 CH1 + CH2 24/7 readiness worker — cloud deployable (Railway / Render / Fly.io / VPS).
# Publish is permanently locked off; no credentials, media, or EXCLUDED_PATHS are copied.
# Repository-root context; Dockerfile.dockerignore is the sole exact-file allowlist.
# The plain nested .dockerignore is only a deny-all wrong-context guard.
FROM python:3.12-slim
WORKDIR /app
COPY --chown=65532:65532 deployment/ch1_ch2_worker/worker.py /app/deployment/ch1_ch2_worker/worker.py
# Local, standard-library-only startup imports; do not broaden the context.
COPY --chown=65532:65532 app/scripts/alert_hook.py app/scripts/ctr_doctor.py /app/app/scripts/
COPY --chown=65532:65532 autopilot/__init__.py autopilot/secret_vault.py /app/autopilot/
COPY --chown=65532:65532 config/agent-registry.json config/ch1-selected-assets.json config/ch1-control-contract.json config/ch1-youtube-launch-schedule.json config/laptop-owner-approval-bridge-contract.json config/laptop-wipe-readiness-contract.json config/owner-control-binding.json config/trinetra-sovereign-mesh-contract.json /app/config/
# The inspector expects all five governance records once the registry is present.
COPY --chown=65532:65532 toonbaazi/creative-agents.json /app/toonbaazi/
COPY --chown=65532:65532 toonbaazi/production/team-accountability-system.json toonbaazi/production/reality-check-board.json toonbaazi/production/reference-intake-ledger.json /app/toonbaazi/production/
COPY --chown=65532:65532 toonbaazi/production/rights-clearance-contract.json toonbaazi/production/receipt-contract.json /app/toonbaazi/production/
COPY --chown=65532:65532 toonbaazi/production/episodes/tb-s01e01/active-selection.json toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json /app/toonbaazi/production/episodes/tb-s01e01/
COPY --chown=65532:65532 toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md /app/toonbaazi/production/episodes/tb-s01e01/ultimate-battle/
USER 65532:65532
ENV PYTHONDONTWRITEBYTECODE=1
CMD sh -c "python3 -I -B /app/deployment/ch1_ch2_worker/worker.py --root /app --interval 60 --max-cycles 0 --health-host 0.0.0.0 --health-port \${PORT:-8090}"

# Unapplied 24/7 read-only CH1 + CH2 readiness worker template.
# Publish is permanently locked off; no credentials, media, or EXCLUDED_PATHS are copied.
FROM python:3.12-slim
WORKDIR /app
COPY --chown=65532:65532 deployment/ch1_ch2_worker/worker.py /app/deployment/ch1_ch2_worker/worker.py
COPY --chown=65532:65532 autopilot/__init__.py autopilot/secret_vault.py /app/autopilot/
COPY --chown=65532:65532 config/ch1-selected-assets.json config/ch1-control-contract.json config/ch1-youtube-launch-schedule.json config/trinetra-sovereign-mesh-contract.json /app/config/
COPY --chown=65532:65532 toonbaazi/production/rights-clearance-contract.json /app/toonbaazi/production/
COPY --chown=65532:65532 toonbaazi/production/episodes/tb-s01e01/active-selection.json toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json /app/toonbaazi/production/episodes/tb-s01e01/
COPY --chown=65532:65532 toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md /app/toonbaazi/production/episodes/tb-s01e01/ultimate-battle/
USER 65532:65532
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python3", "-I", "-B", "/app/deployment/ch1_ch2_worker/worker.py", "--root", "/app", "--interval", "300", "--summary-only"]

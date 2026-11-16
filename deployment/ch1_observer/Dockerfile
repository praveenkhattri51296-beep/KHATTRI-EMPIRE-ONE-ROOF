# Staging draft for the existing CH1 local observer; no media or credentials.
# The base tag is not digest-pinned; neither this image nor its runtime was tested.
FROM python:3.12-slim
WORKDIR /app
COPY --chown=65532:65532 autopilot/__init__.py autopilot/safety.py /app/autopilot/
COPY --chown=65532:65532 scripts/__init__.py scripts/ch1_continuity.py scripts/ch1_session_observer.py /app/scripts/
COPY --chown=65532:65532 config/ch1-selected-assets.json /app/config/ch1-selected-assets.json
USER 65532:65532
CMD ["python3", "-I", "-B", "/app/scripts/ch1_session_observer.py", "--media-dir", "/mnt/ch1-input", "--interval", "300", "--max-silence", "900", "--max-event-age", "900"]

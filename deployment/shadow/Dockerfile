# Staging-only example; base tag is not digest-pinned and has not been built here.
FROM python:3.12-slim

ENV SHADOW_PROBE_MODE=1 \
    SHADOW_BIND=0.0.0.0
WORKDIR /app
COPY --chown=65532:65532 shadow_probe.py /app/shadow_probe.py
USER 65532:65532
CMD ["python3", "-I", "-B", "/app/shadow_probe.py"]

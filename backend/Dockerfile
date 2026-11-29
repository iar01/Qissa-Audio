FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# fpcalc (Chromaprint) makes the acoustic fingerprints for near-duplicate detection.
# ffmpeg turns chapters recorded in the browser (WebM/Opus or MP4/AAC) into retail-spec MP3s.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libchromaprint-tools ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first, so code changes don't reinstall them.
# Set INSTALL_DEV=1 to include pytest and ruff (used by `docker compose run --rm api pytest`).
ARG INSTALL_DEV=0
COPY requirements.txt requirements-dev.txt ./
RUN if [ "$INSTALL_DEV" = "1" ]; then pip install -r requirements-dev.txt; else pip install -r requirements.txt; fi

COPY . .

# Run as a non-root user. The audio volume is mounted at /data/audio.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /data/audio \
    && chown -R app:app /data /app
USER app

ENV AUDIO_DIR=/data/audio \
    WEB_CONCURRENCY=2

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/api/health').status != 200)"

# Uvicorn runs and supervises WEB_CONCURRENCY worker processes.
# Migrations are run by the separate "migrate" service, so scaled API containers never race on them.
# The worker processes share their metrics through PROMETHEUS_MULTIPROC_DIR (app/metrics.py),
# emptied at each start so a restart doesn't add up old values. --no-access-log: the app writes
# its own access line, with the request ID (app/observability.py).
CMD ["sh", "-c", "export PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus && rm -rf $PROMETHEUS_MULTIPROC_DIR && mkdir -p $PROMETHEUS_MULTIPROC_DIR && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY} --proxy-headers --no-access-log"]

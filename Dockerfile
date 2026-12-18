# Default image intentionally excludes real model binaries, hardware and secrets.
FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements-deploy.lock /tmp/requirements-deploy.lock
RUN python -m pip install --no-cache-dir --require-hashes -r /tmp/requirements-deploy.lock
COPY pyproject.toml VERSION ./
COPY src/ ./src/
RUN python -m pip install --no-cache-dir --no-deps . \
    && test "$(python -c 'from src.version import __version__; print(__version__)')" = "$(cat VERSION)" \
    && rm -rf /app/src /app/build /app/*.egg-info /tmp/requirements-deploy.lock \
    && mkdir -p /app/data \
    && chown 10001:10001 /app/data \
    && chmod 0700 /app/data
USER 10001:10001
ENV HAZARD_DATA_DIR=/app/data HAZARD_BIND_HOST=0.0.0.0 HAZARD_WEB_PORT=5000 HAZARD_MODE=simulation
EXPOSE 5000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 CMD ["python", "-c", "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('HAZARD_WEB_PORT','5000')+'/readyz',timeout=2).close()"]
CMD ["hazard-prototype", "serve"]

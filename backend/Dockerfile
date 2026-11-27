# AppShowcase API image: FastAPI plus a local Playwright Chromium.
#
# The official Playwright image ships Chromium together with every shared
# library it links against (libnss3, gtk3, libgbm, libxkbcommon, ...), which
# minimal serverless images do not. Keep the tag in step with the pinned
# `playwright` version in requirements.txt / pyproject.toml.
FROM mcr.microsoft.com/playwright/python:v1.65.0-noble

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PORT=8080

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8080

# API service. The embedded worker loop stays enabled by default so a single
# service processes its own jobs; for a separate worker replica set
# EMBEDDED_WORKER=false here and run `python worker.py` in its own service
# (see docs/PRODUCTION.md §4).
#
# serve.py binds IPv4 and IPv6 on $PORT. `--host 0.0.0.0` answers IPv4 only, so a
# platform that healthchecks the container's IPv6 address (Railway) reports
# "connection refused" even with the app up.
CMD ["python", "serve.py"]

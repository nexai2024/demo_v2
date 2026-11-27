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
    EMBEDDED_WORKER=false \
    PORT=8080

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8080

# API service. Run the same image with `python worker.py` for the durable
# job worker (see docs/PRODUCTION.md §4).
CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-8080}"]

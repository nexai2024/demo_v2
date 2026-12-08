#!/usr/bin/env bash
# One command for local development: the FastAPI app (via backend/serve.py, so
# it binds IPv4 and IPv6 exactly like the container) on a free port, then the
# Vite dev server pointed at that port through its /api proxy.
#
#   ./scripts/dev.sh                 # API on a free port, Vite on 3000 or the next free one
#   API_PORT=8000 ./scripts/dev.sh   # pin the API port
#
# The SPA keeps calling /api on its own origin, so the proxy handles the hop:
# no VITE_BACKEND_URL and no CORS_ORIGINS edit are needed locally.
# Ctrl-C stops both.
#
# OPEN_PATH=/share/<id> opens that page in the browser once Vite is up (used by
# scripts/demo.sh); NO_OPEN=1 suppresses the browser window.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
PY="$BACKEND_DIR/.venv/bin/python"
TMP_DIR="${TMPDIR:-/tmp}"
LOG="${TMP_DIR%/}/appshowcase-dev-api.log"

die() {
  printf 'dev: %s\n' "$*" >&2
  exit 1
}

[ -x "$PY" ] || die "no virtualenv at backend/.venv. Create it once with:
  cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/playwright install chromium"
[ -d "$FRONTEND_DIR/node_modules" ] || die "frontend/node_modules is missing. Run: cd frontend && npm install"

# Ask the OS for a free port rather than guessing one and colliding with
# whatever is already listening (3000, 8000 and 8080 are the usual suspects).
free_port() {
  "$PY" - <<'PY'
import socket

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    print(sock.getsockname()[1])
PY
}

PORT="${API_PORT:-$(free_port)}"

cd "$BACKEND_DIR"
PORT="$PORT" "$PY" serve.py >"$LOG" 2>&1 &
API_PID=$!

cleanup() {
  kill "$API_PID" 2>/dev/null || true
  wait "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# Start Vite only once the API answers, so the first page load cannot hit the
# proxy before uvicorn is listening.
for _ in $(seq 1 90); do
  kill -0 "$API_PID" 2>/dev/null || {
    tail -n 20 "$LOG" >&2
    die "the API exited during startup (full log: $LOG)"
  }
  # -s without -S: a refused connection is expected for the first few tries.
  curl -fs -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/api/health" && break
  sleep 0.5
done
curl -fs -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/api/health" || {
  tail -n 20 "$LOG" >&2
  die "the API did not answer /api/health within 45s (full log: $LOG)"
}

printf '\n==> API   http://127.0.0.1:%s  (health: /api/health, docs: /docs)\n' "$PORT"
printf '==> API log  %s\n' "$LOG"
printf '==> Web   starting Vite; it prints its URL below (3000, or the next free port)\n\n'

cd "$FRONTEND_DIR"
if [ -n "${OPEN_PATH:-}" ] && [ "${NO_OPEN:-0}" != "1" ]; then
  BACKEND_PROXY_URL="http://127.0.0.1:$PORT" VITE_BACKEND_URL= npm start -- --open "$OPEN_PATH"
else
  BACKEND_PROXY_URL="http://127.0.0.1:$PORT" VITE_BACKEND_URL= npm start
fi

#!/usr/bin/env bash
# "Demo in a box": seed a finished sample project, then boot the whole stack and
# open its public share page. One command, no sign-in, nothing to record.
#
#   ./scripts/demo.sh              # seed + start API and Vite + open /share/<id>
#   NO_OPEN=1 ./scripts/demo.sh    # same, but don't launch a browser
#   ./scripts/demo.sh --reseed     # seed again, keep running nothing
#   backend/.venv/bin/python scripts/seed_demo.py --remove   # delete the demo
#
# Existing projects and data are untouched: the demo lives under its own
# project id and is replaced in place on every run. The seeder refuses to run
# when backend/.env points at production (APP_ENV, remote Mongo, remote S3);
# pass --allow-remote to seed_demo.py directly if you really mean that store.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"

die() {
  printf 'demo: %s\n' "$*" >&2
  exit 1
}

[ -x "$PY" ] || die "no virtualenv at backend/.venv. Create it once with:
  cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/playwright install chromium"

if [ "${1:-}" = "--reseed" ]; then
  exec "$PY" "$ROOT/scripts/seed_demo.py"
fi

SHARE_ID="$("$PY" "$ROOT/scripts/seed_demo.py" --print-share-id)" || die "seeding failed (see the error above)"
[ -n "$SHARE_ID" ] || die "seeding printed no share id (see the error above)"

printf '==> Demo ready: /share/%s on the Vite URL below\n' "$SHARE_ID"
OPEN_PATH="/share/$SHARE_ID" exec "$ROOT/scripts/dev.sh"

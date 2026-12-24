#!/usr/bin/env bash
# Starts everything for local development: API, worker, scheduler and web interface. Ctrl+C stops them.
# PostgreSQL and Redis come from scripts/local-services.sh, unless .env points somewhere else.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
API_PORT="${API_PORT:-8000}"
[ -x backend/.venv/bin/python ] || { echo "Missing backend/.venv. Follow “Run it locally” in README.md first." >&2; exit 1; }
[ -d frontend/node_modules ] || { echo "Missing frontend/node_modules. Run: npm --prefix frontend ci" >&2; exit 1; }
if [ ! -f .env ]; then
  secret="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
  sed "s|^JWT_SECRET=.*|JWT_SECRET=$secret|" backend/.env.example > .env; chmod 600 .env
  echo "Created .env with a new secret."
fi
if grep -q '127.0.0.1:55432' .env; then scripts/local-services.sh start; fi
pids=()
stop() { trap - EXIT INT TERM; kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap stop EXIT INT TERM
cd backend
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --port "$API_PORT" --reload --reload-dir app & pids+=($!)
# The worker keeps the code it started with. It must restart after a change, or old and new modules mix and searches crash.
# A running search may finish first, which is why the timeout is longer than any search.
.venv/bin/watchfiles --filter python --sigint-timeout 3600 \
  '.venv/bin/celery -A app.workers.celery_app worker --concurrency 2 --loglevel INFO' app & pids+=($!)
.venv/bin/celery -A app.workers.celery_app beat --schedule "$ROOT/.local/celerybeat-schedule" --loglevel INFO & pids+=($!)
cd ../frontend
API_URL="http://127.0.0.1:$API_PORT" node_modules/.bin/vite & pids+=($!)
wait -n   # if one part stops, stop the rest

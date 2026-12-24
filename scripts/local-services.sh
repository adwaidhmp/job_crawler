#!/usr/bin/env bash
# PostgreSQL and Redis without Docker or root, for local development on Linux x86-64.
# Everything stays in .local/ inside the project. Usage: local-services.sh start | stop | status
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
L="$ROOT/.local"
PG_PORT="${PG_PORT:-55432}" REDIS_PORT="${REDIS_PORT:-56379}"
PG_VERSION=17.12.0
PG_URL="https://repo1.maven.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-linux-amd64/$PG_VERSION/embedded-postgres-binaries-linux-amd64-$PG_VERSION.jar"
SOCK="$(printf '%s' "$L" | cksum | cut -d' ' -f1)"; SOCK="/tmp/jobhunter-pg-$SOCK"   # socket paths have a length limit

install() {
  mkdir -p "$L"
  if [ ! -x "$L/pg/bin/postgres" ]; then
    echo "Downloading PostgreSQL $PG_VERSION..."
    curl -fsSL -o "$L/pg.jar" "$PG_URL"
    echo "$(curl -fsSL "$PG_URL.sha1")  $L/pg.jar" | sha1sum -c --quiet
    mkdir -p "$L/pg"; unzip -p "$L/pg.jar" '*.txz' | tar -xJ -C "$L/pg"; rm "$L/pg.jar"
  fi
  if [ ! -x "$L/redis-server" ]; then
    echo "Downloading Redis..."
    "$ROOT/backend/.venv/bin/pip" download -q --no-deps --only-binary=:all: -d "$L/redis-wheel" redislite==6.2.912183
    unzip -p "$L"/redis-wheel/*.whl redislite/bin/redis-server > "$L/redis-server"; chmod +x "$L/redis-server"; rm -r "$L/redis-wheel"
  fi
}
pg_up() { [ -d "$L/pgdata" ] && "$L/pg/bin/pg_ctl" -D "$L/pgdata" status >/dev/null 2>&1; }
redis_up() { [ -f "$L/redis.pid" ] && kill -0 "$(cat "$L/redis.pid")" 2>/dev/null; }

case "${1:-}" in
  start)
    install
    if [ ! -d "$L/pgdata" ]; then
      printf jobhunter > "$L/pw"
      "$L/pg/bin/initdb" -D "$L/pgdata" -U jobhunter --pwfile="$L/pw" --auth=scram-sha-256 -E UTF8 --locale=C >/dev/null; rm "$L/pw"
    fi
    mkdir -p -m 700 "$SOCK"
    pg_up || "$L/pg/bin/pg_ctl" -D "$L/pgdata" -l "$L/postgres.log" -w -o "-p $PG_PORT -c listen_addresses=127.0.0.1 -c unix_socket_directories=$SOCK" start >/dev/null
    "$ROOT/backend/.venv/bin/python" - "$PG_PORT" <<'PY'
import sys, psycopg
with psycopg.connect(f"postgresql://jobhunter:jobhunter@127.0.0.1:{sys.argv[1]}/postgres", autocommit=True) as c:
    if not c.execute("SELECT 1 FROM pg_database WHERE datname='jobhunter'").fetchone():
        c.execute("CREATE DATABASE jobhunter")
PY
    redis_up || (cd "$L" && ./redis-server --port "$REDIS_PORT" --bind 127.0.0.1 --daemonize yes --pidfile "$L/redis.pid" --dir "$L" --save 300 1 --logfile "$L/redis.log" >/dev/null)
    echo "PostgreSQL: postgresql+psycopg://jobhunter:jobhunter@127.0.0.1:$PG_PORT/jobhunter"
    echo "Redis:      redis://127.0.0.1:$REDIS_PORT/0" ;;
  stop)
    if pg_up; then "$L/pg/bin/pg_ctl" -D "$L/pgdata" -m fast -w stop >/dev/null; fi
    if redis_up; then kill "$(cat "$L/redis.pid")"; fi
    echo "Stopped." ;;
  status)
    pg_up && echo "PostgreSQL: running" || echo "PostgreSQL: stopped"
    redis_up && echo "Redis: running" || echo "Redis: stopped" ;;
  *) echo "Usage: $0 start | stop | status" >&2; exit 2 ;;
esac

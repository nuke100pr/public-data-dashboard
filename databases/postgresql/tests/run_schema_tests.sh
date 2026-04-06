#!/usr/bin/env bash
# Spins up a throw-away PostgreSQL cluster, applies the schema in order, runs the smoke test.
# Usage: databases/postgresql/tests/run_schema_tests.sh   (needs PostgreSQL 16 server binaries)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SCHEMA="$HERE/../schema"
PGBIN="${PGBIN:-$(dirname "$(command -v pg_ctl 2>/dev/null || echo /usr/lib/postgresql/16/bin/pg_ctl)")}"
TMP="$(mktemp -d)"
PORT="${PORT:-55432}"
trap '"$PGBIN/pg_ctl" -D "$TMP/data" stop -m fast >/dev/null 2>&1 || true; rm -rf "$TMP"' EXIT

"$PGBIN/initdb" -D "$TMP/data" -U postgres --auth=trust -E UTF8 --locale=C.UTF-8 >/dev/null
"$PGBIN/pg_ctl" -D "$TMP/data" -o "-p $PORT -k $TMP -c listen_addresses=''" -l "$TMP/log" start -w >/dev/null

PSQL=(psql -h "$TMP" -p "$PORT" -U postgres -v ON_ERROR_STOP=1 -q)
"${PSQL[@]}" -c "CREATE DATABASE pdd_test"
for f in "$SCHEMA"/0*.sql; do
  echo "applying $(basename "$f")"
  "${PSQL[@]}" -d pdd_test -f "$f"
done
# Seed and roles must be re-runnable.
"${PSQL[@]}" -d pdd_test -f "$SCHEMA/003_roles.sql"
"${PSQL[@]}" -d pdd_test -f "$SCHEMA/010_reference_seed.sql"
"${PSQL[@]}" -d pdd_test -f "$HERE/schema_smoke_test.sql"
[ -n "${EXTRA_SQL:-}" ] && "${PSQL[@]}" -d pdd_test -f "$EXTRA_SQL"

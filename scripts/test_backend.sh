#!/usr/bin/env bash
# ==============================================================================
# Runs every backend test file in its own process, each on a fresh database.
#
#   ./scripts/test_backend.sh                 SQLite (a new temporary file per test file)
#   ./scripts/test_backend.sh postgres        PostgreSQL: a new database per test file, dropped afterwards.
#       Needs TEST_PG_ADMIN_URL, a plain URL of a role that may create databases, for example
#       postgresql://urban_admin:urban_password123@localhost:5432/postgres  (docker-compose's database)
#
# Install first: pip install -r backend/services/core_service/requirements.txt -r backend/services/core_service/requirements-dev.txt
# ==============================================================================
set -euo pipefail

MODE="${1:-sqlite}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT/backend/services/core_service"

python -m compileall -q app tests

failed=0
for test_file in $(find tests -name 'test_*.py' | sort); do
  echo "== $test_file ($MODE)"
  if [ "$MODE" = "postgres" ]; then
    : "${TEST_PG_ADMIN_URL:?set TEST_PG_ADMIN_URL, for example postgresql://user:password@localhost:5432/postgres}"
    db="erp_test_$(basename "$test_file" .py)_$$"
    psql "$TEST_PG_ADMIN_URL" -q -c "CREATE DATABASE \"$db\"" >/dev/null
    base="${TEST_PG_ADMIN_URL%/*}"
    export TEST_DATABASE_URL="${base/postgresql:/postgresql+asyncpg:}/$db"
    python -m pytest -q "$test_file" || failed=$((failed + 1))
    psql "$TEST_PG_ADMIN_URL" -q -c "DROP DATABASE IF EXISTS \"$db\" WITH (FORCE)" >/dev/null || true
    unset TEST_DATABASE_URL
  else
    python -m pytest -q "$test_file" || failed=$((failed + 1))
  fi
done

echo "Backend tests: $failed file(s) failed."
[ "$failed" -eq 0 ]

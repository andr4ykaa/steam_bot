#!/usr/bin/env bash
set -euo pipefail

root_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
legacy_compose="$root_dir/tests/integration/compose.postgres-legacy.yaml"
current_compose="$root_dir/compose.yaml"
project="steam_bot_upgrade_${GITHUB_RUN_ID:-local}_$$"

export POSTGRES_ADMIN_PASSWORD="${POSTGRES_ADMIN_PASSWORD:-upgrade_test_admin_password}"
export POSTGRES_APP_PASSWORD="${POSTGRES_APP_PASSWORD:-upgrade_test_app_password}"
export POSTGRES_PASSWORD="$POSTGRES_ADMIN_PASSWORD"
export POSTGRES_PORT="${POSTGRES_PORT:-55432}"

cleanup() {
  docker compose -p "$project" -f "$current_compose" down \
    --volumes --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

# Reproduce the database layout created by compose.yaml on the old main branch.
docker compose -p "$project" -f "$legacy_compose" up -d --wait postgres
docker compose -p "$project" -f "$legacy_compose" exec -T postgres \
  psql --username steam_bot --dbname steam_bot --set=ON_ERROR_STOP=1 \
  --command='CREATE TABLE legacy_volume_marker (id INTEGER PRIMARY KEY);'
docker compose -p "$project" -f "$legacy_compose" down

# Start the same volume with the current Compose definition. PostgreSQL must use
# the existing steam_bot bootstrap role; initdb variables are ignored here.
docker compose -p "$project" -f "$current_compose" up -d --wait postgres
docker compose -p "$project" -f "$current_compose" exec -T postgres \
  sh docker-entrypoint-initdb.d/01-create-app-role.sh

marker="$({
  docker compose -p "$project" -f "$current_compose" exec -T postgres \
    psql --username steam_bot --dbname steam_bot --tuples-only --no-align \
    --command="SELECT to_regclass('public.legacy_volume_marker') IS NOT NULL;"
} | tr -d '\r')"
test "$marker" = "t"

role_flags="$({
  docker compose -p "$project" -f "$current_compose" exec -T postgres \
    psql --username steam_bot --dbname steam_bot --tuples-only --no-align \
    --command="SELECT rolsuper, rolcreatedb, rolcreaterole, rolinherit, rolreplication FROM pg_roles WHERE rolname = 'steam_bot_app';"
} | tr -d '\r')"
test "$role_flags" = "f|f|f|f|f"

app_psql=(
  docker compose -p "$project" -f "$current_compose" exec -T
  -e "PGPASSWORD=$POSTGRES_APP_PASSWORD" postgres
  psql --host 127.0.0.1 --username steam_bot_app --dbname steam_bot
  --set=ON_ERROR_STOP=1
)

current_user="$("${app_psql[@]}" --tuples-only --no-align --command='SELECT current_user;' | tr -d '\r')"
test "$current_user" = "steam_bot_app"

"${app_psql[@]}" \
  --command='CREATE TABLE app_upgrade_probe (id INTEGER PRIMARY KEY);' \
  --command='DROP TABLE app_upgrade_probe;'

if "${app_psql[@]}" --command='CREATE ROLE app_must_not_create_roles;'; then
  echo "restricted runtime role unexpectedly created another role" >&2
  exit 1
fi

echo "Legacy PostgreSQL volume upgrade test passed"

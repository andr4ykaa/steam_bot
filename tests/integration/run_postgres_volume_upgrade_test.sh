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

if [[ -n "${PYTHON_BIN:-}" ]]; then
  python_bin="$PYTHON_BIN"
elif [[ -x "$root_dir/.venv/Scripts/python.exe" ]]; then
  python_bin="$root_dir/.venv/Scripts/python.exe"
else
  python_bin="python"
fi

admin_database_url="postgresql://steam_bot:${POSTGRES_ADMIN_PASSWORD}@127.0.0.1:${POSTGRES_PORT}/steam_bot"
app_database_url="postgresql://steam_bot_app:${POSTGRES_APP_PASSWORD}@127.0.0.1:${POSTGRES_PORT}/steam_bot"

cleanup() {
  docker compose -p "$project" -f "$current_compose" down \
    --volumes --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

assert_equal() {
  local expected="$1"
  local actual="$2"
  local label="$3"
  if [[ "$actual" != "$expected" ]]; then
    printf '%s: expected %q, got %q\n' "$label" "$expected" "$actual" >&2
    exit 1
  fi
}

# Reproduce the database layout created by compose.yaml on the old main branch.
docker compose -p "$project" -f "$legacy_compose" up -d --wait postgres
DATABASE_URL="$admin_database_url" POSTGRES_POOL_MAX_SIZE=2 \
  "$python_bin" "$root_dir/tests/integration/run_repository_initialize.py"
docker compose -p "$project" -f "$legacy_compose" exec -T postgres \
  psql --username steam_bot --dbname steam_bot --set=ON_ERROR_STOP=1 \
  --command='CREATE SEQUENCE steam_users_legacy_sequence OWNED BY steam_users.last_known_level;' \
  --command="INSERT INTO steam_users (steam_id) VALUES ('legacy-owner-test');"
docker compose -p "$project" -f "$legacy_compose" down

# Start the same volume with the current Compose definition. PostgreSQL must use
# the existing steam_bot bootstrap role; initdb variables are ignored here.
docker compose -p "$project" -f "$current_compose" up -d --wait postgres
docker compose -p "$project" -f "$current_compose" exec -T postgres \
  sh docker-entrypoint-initdb.d/01-create-app-role.sh

DATABASE_URL="$app_database_url" POSTGRES_POOL_MAX_SIZE=2 \
  "$python_bin" "$root_dir/tests/integration/run_repository_initialize.py"

legacy_row="$({
  docker compose -p "$project" -f "$current_compose" exec -T \
    -e "PGPASSWORD=$POSTGRES_APP_PASSWORD" postgres \
    psql --host 127.0.0.1 --username steam_bot_app --dbname steam_bot \
    --tuples-only --no-align \
    --command="SELECT steam_id FROM steam_users WHERE steam_id = 'legacy-owner-test';"
} | tr -d '\r')"
assert_equal "legacy-owner-test" "$legacy_row" "legacy row"

table_ownership="$({
  docker compose -p "$project" -f "$current_compose" exec -T postgres \
    psql --username steam_bot --dbname steam_bot --tuples-only --no-align \
    --command="SELECT count(*), count(*) FILTER (WHERE tableowner = 'steam_bot_app') FROM pg_tables WHERE schemaname = 'public' AND tablename IN ('steam_users', 'telegram_profile_history', 'telegram_context_profile_history', 'telegram_users', 'telegram_chats');"
} | tr -d '\r')"
assert_equal "5|5" "$table_ownership" "application table ownership"

wrong_index_owners="$({
  docker compose -p "$project" -f "$current_compose" exec -T postgres \
    psql --username steam_bot --dbname steam_bot --tuples-only --no-align \
    --command="SELECT count(*) FROM pg_index JOIN pg_class index_relation ON index_relation.oid = pg_index.indexrelid JOIN pg_class application_table ON application_table.oid = pg_index.indrelid WHERE application_table.relname IN ('steam_users', 'telegram_profile_history', 'telegram_context_profile_history', 'telegram_users', 'telegram_chats') AND pg_get_userbyid(index_relation.relowner) <> 'steam_bot_app';"
} | tr -d '\r')"
assert_equal "0" "$wrong_index_owners" "application index ownership"

sequence_owner="$({
  docker compose -p "$project" -f "$current_compose" exec -T postgres \
    psql --username steam_bot --dbname steam_bot --tuples-only --no-align \
    --command="SELECT sequenceowner FROM pg_sequences WHERE schemaname = 'public' AND sequencename = 'steam_users_legacy_sequence';"
} | tr -d '\r')"
assert_equal "steam_bot_app" "$sequence_owner" "application sequence ownership"

role_flags="$({
  docker compose -p "$project" -f "$current_compose" exec -T postgres \
    psql --username steam_bot --dbname steam_bot --tuples-only --no-align \
    --command="SELECT rolsuper, rolcreatedb, rolcreaterole, rolinherit, rolreplication FROM pg_roles WHERE rolname = 'steam_bot_app';"
} | tr -d '\r')"
assert_equal "f|f|f|f|f" "$role_flags" "runtime role attributes"

app_psql=(
  docker compose -p "$project" -f "$current_compose" exec -T
  -e "PGPASSWORD=$POSTGRES_APP_PASSWORD" postgres
  psql --host 127.0.0.1 --username steam_bot_app --dbname steam_bot
  --set=ON_ERROR_STOP=1
)

current_user="$("${app_psql[@]}" --tuples-only --no-align --command='SELECT current_user;' | tr -d '\r')"
assert_equal "steam_bot_app" "$current_user" "runtime connection user"

if "${app_psql[@]}" --command='CREATE ROLE app_must_not_create_roles;'; then
  echo "restricted runtime role unexpectedly created another role" >&2
  exit 1
fi

echo "Legacy PostgreSQL volume repository-initialize test passed"

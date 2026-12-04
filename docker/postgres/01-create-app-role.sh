#!/bin/sh
set -eu

: "${POSTGRES_USER:?POSTGRES_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${POSTGRES_APP_USER:?POSTGRES_APP_USER is required}"
: "${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD is required}"

psql \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set=ON_ERROR_STOP=1 \
  --set=app_user="$POSTGRES_APP_USER" \
  --set=app_password="$POSTGRES_APP_PASSWORD" <<'EOSQL'
SELECT format(
  'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION',
  :'app_user',
  :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_user')
\gexec

SELECT format(
  'ALTER ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION',
  :'app_user',
  :'app_password'
)
\gexec

SELECT format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), :'app_user')
\gexec
SELECT format('GRANT USAGE, CREATE ON SCHEMA public TO %I', :'app_user')
\gexec

-- Runtime startup performs idempotent ALTER TABLE and CREATE INDEX statements.
-- Transfer only SteamPicBot objects; unrelated tables in public keep their owner.
WITH app_table(table_name) AS (
  VALUES
    ('steam_users'),
    ('telegram_profile_history'),
    ('telegram_context_profile_history'),
    ('telegram_users'),
    ('telegram_chats')
)
SELECT format('ALTER TABLE %I.%I OWNER TO %I', 'public', table_name, :'app_user')
FROM app_table
WHERE to_regclass(format('%I.%I', 'public', table_name)) IS NOT NULL
\gexec

-- Cover SERIAL/IDENTITY sequences owned by the application tables, if a legacy
-- or future schema contains any. Index ownership follows table ownership.
WITH app_table(table_name) AS (
  VALUES
    ('steam_users'),
    ('telegram_profile_history'),
    ('telegram_context_profile_history'),
    ('telegram_users'),
    ('telegram_chats')
)
SELECT DISTINCT format(
  'ALTER SEQUENCE %I.%I OWNER TO %I', sequence_ns.nspname, sequence.relname, :'app_user'
)
FROM app_table
JOIN pg_class application_table
  ON application_table.oid = to_regclass(format('%I.%I', 'public', app_table.table_name))
JOIN pg_depend dependency
  ON dependency.refobjid = application_table.oid
 AND dependency.deptype IN ('a', 'i')
JOIN pg_class sequence
  ON sequence.oid = dependency.objid
 AND sequence.relkind = 'S'
JOIN pg_namespace sequence_ns ON sequence_ns.oid = sequence.relnamespace
\gexec

SELECT format(
  'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO %I',
  :'app_user'
)
\gexec
SELECT format(
  'GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO %I',
  :'app_user'
)
\gexec
EOSQL

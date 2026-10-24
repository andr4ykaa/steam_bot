"""One-time, non-destructive SQLite -> PostgreSQL migration.

Usage:
    python scripts/migrate_sqlite_to_postgres.py --sqlite /path/to/steam_bot.sqlite3

Make a backup and stop the bot before migrating. Existing PostgreSQL rows
are not overwritten: ON CONFLICT DO NOTHING makes reruns safe.
"""

import argparse
import asyncio
import datetime as dt
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database_logics.database import SteamUserRepository

TABLES = (
    "steam_users",
    "telegram_users",
    "telegram_chats",
    "telegram_profile_history",
    "telegram_context_profile_history",
)
DATE_COLUMNS = frozenset({
    "steam_created_at", "first_seen_at", "last_seen_at",
    "last_profile_update_at", "last_successful_render_at",
    "first_requested_at", "last_requested_at",
})


def to_utc(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def read_legacy_data(source: Path) -> dict[str, list[dict]]:
    if not source.is_file():
        raise FileNotFoundError(f"SQLite file not found: {source}")
    # Open in read-only mode: the migration cannot mutate the original data.
    connection = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        available = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        absent = set(TABLES) - available
        if absent:
            raise RuntimeError(f"The SQLite database is missing tables: {sorted(absent)}")
        result = {}
        for table in TABLES:
            result[table] = []
            for sqlite_row in connection.execute(f'SELECT * FROM "{table}"'):
                row = dict(sqlite_row)
                for column in DATE_COLUMNS.intersection(row):
                    row[column] = to_utc(row[column])
                if table == "telegram_users":
                    row["is_bot"] = bool(row["is_bot"])
                result[table].append(row)
        return result
    finally:
        connection.close()


async def migrate(source: Path) -> dict[str, int]:
    data = read_legacy_data(source)
    repository = SteamUserRepository()
    try:
        pool = await repository._get_pool()
        results: dict[str, int] = {}
        async with pool.acquire() as connection:
            # Entire import is atomic; any conversion/insert error rolls it all back.
            async with connection.transaction():
                for table, rows in data.items():
                    inserted = 0
                    for row in rows:
                        cols = list(row)
                        placeholders = ", ".join(f"${i}" for i in range(1, len(cols) + 1))
                        # Identifiers originate from the known SQLite schema, not user input.
                        column_names = ", ".join(f'"{name}"' for name in cols)
                        statement = (
                            f'INSERT INTO "{table}" ({column_names}) '
                            f'VALUES ({placeholders}) ON CONFLICT DO NOTHING'
                        )
                        status = await connection.execute(statement, *(row[c] for c in cols))
                        inserted += int(status.rsplit(" ", 1)[-1])
                    results[table] = inserted
        return results
    finally:
        await repository.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy existing SteamPicBot SQLite data into PostgreSQL")
    parser.add_argument("--sqlite", type=Path, required=True, help="Path to original steam_bot.sqlite3")
    args = parser.parse_args()
    rows = asyncio.run(migrate(args.sqlite))
    for table in TABLES:
        print(f"{table}: imported {rows[table]} rows")
    print("Done. Original SQLite file was not modified.")


if __name__ == "__main__":
    main()

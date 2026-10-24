"""Offline checks for the legacy import parser (no PostgreSQL server needed)."""

import datetime as dt
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from scripts.migrate_sqlite_to_postgres import TABLES, read_legacy_data, to_utc


class LegacyMigrationParserTest(unittest.TestCase):
    def test_timestamp_is_converted_to_utc(self) -> None:
        value = to_utc("2025-10-24 12:30:00")
        self.assertEqual(value, dt.datetime(2025, 10, 24, 12, 30, tzinfo=dt.timezone.utc))
        offset_value = to_utc("2025-10-24T15:30:00+03:00")
        self.assertEqual(offset_value, value)
        self.assertIsNone(to_utc(None))

    def test_reads_every_table_without_mutating_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "old.sqlite3"
            # sqlite3.Connection.__exit__ commits but does not close the handle.
            # Windows refuses to delete the temporary DB until it is closed.
            with closing(sqlite3.connect(db)) as conn, conn:
                for table in TABLES:
                    # Minimal legacy fixtures; integration tests validate the full PG schema.
                    if table == "steam_users":
                        conn.execute(
                            "CREATE TABLE steam_users (steam_id TEXT PRIMARY KEY, "
                            "steam_created_at TEXT, first_seen_at TEXT)"
                        )
                        conn.execute(
                            "INSERT INTO steam_users VALUES (?, ?, ?)",
                            ("76561199123456789", "2023-11-14T22:13:20+00:00", "2026-10-24 12:00:00"),
                        )
                    elif table == "telegram_users":
                        conn.execute("CREATE TABLE telegram_users (telegram_user_id INTEGER, is_bot INTEGER)")
                        conn.execute("INSERT INTO telegram_users VALUES (42, 1)")
                    else:
                        conn.execute(f"CREATE TABLE {table} (telegram_user_id INTEGER)")
            before = db.read_bytes()
            records = read_legacy_data(db)
            self.assertEqual(db.read_bytes(), before)
            self.assertEqual(len(records), 5)
            self.assertTrue(records["telegram_users"][0]["is_bot"])
            self.assertEqual(records["steam_users"][0]["steam_created_at"].year, 2023)
            self.assertEqual(records["steam_users"][0]["first_seen_at"].tzinfo, dt.timezone.utc)


if __name__ == "__main__":
    unittest.main()

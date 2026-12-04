"""Live PostgreSQL integration tests.

These run in CI against an ephemeral PostgreSQL service. To run locally, provide
PG_TEST_DATABASE_URL pointing to a dedicated, disposable testing database.
"""

import asyncio
import datetime
import os
import unittest
from unittest.mock import patch

from src.database_logics.database import SteamUserRepository


@unittest.skipUnless(os.environ.get("PG_TEST_DATABASE_URL"), "PG_TEST_DATABASE_URL not set")
class DatabaseHistoryTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.repository = SteamUserRepository()
        self.url_patch = patch(
            "src.database_logics.database.get_database_url",
            return_value=os.environ["PG_TEST_DATABASE_URL"],
        )
        self.url_patch.start()
        self.user_id = 9876543212345000
        self.chat_id = -9876543212345000
        self.steam_id = "76561199123456789"
        await self.repository.initialize()
        await self._cleanup()

    async def asyncTearDown(self) -> None:
        try:
            await self._cleanup()
            await self.repository.close()
        finally:
            self.url_patch.stop()

    async def _cleanup(self) -> None:
        pool = await self.repository._get_pool()
        async with pool.acquire() as connection:
            for table in ("telegram_profile_history", "telegram_context_profile_history"):
                await connection.execute(f"DELETE FROM {table} WHERE telegram_user_id = $1", self.user_id)
            await connection.execute("DELETE FROM telegram_users WHERE telegram_user_id = $1", self.user_id)
            await connection.execute("DELETE FROM telegram_chats WHERE chat_id = $1", self.chat_id)
            await connection.execute("DELETE FROM steam_users WHERE steam_id = $1", self.steam_id)

    async def test_clear_removes_both_histories(self) -> None:
        await self.repository.upsert_telegram_profile_history(self.user_id, self.steam_id, source="test")
        await self.repository.upsert_telegram_context_profile_history(
            self.user_id, "chat-a", self.steam_id, source="inline"
        )
        self.assertEqual(len(await self.repository.fetch_telegram_recent_profiles(self.user_id)), 1)
        self.assertEqual(len(await self.repository.fetch_telegram_context_recent_profiles(self.user_id, "chat-a")), 1)
        self.assertEqual(await self.repository.clear_telegram_profile_history(self.user_id), 2)
        self.assertEqual(await self.repository.fetch_telegram_recent_profiles(self.user_id), [])
        self.assertEqual(await self.repository.fetch_telegram_context_recent_profiles(self.user_id, "chat-a"), [])

    async def test_delete_account_removes_identity_and_both_histories(self) -> None:
        await self.repository.upsert_telegram_user(self.user_id, username="sample")
        await self.repository.upsert_telegram_profile_history(
            self.user_id, self.steam_id, source="test"
        )
        await self.repository.upsert_telegram_context_profile_history(
            self.user_id, "chat-a", self.steam_id, source="inline"
        )

        self.assertEqual(
            await self.repository.delete_telegram_account_data(self.user_id), 3
        )
        pool = await self.repository._get_pool()
        async with pool.acquire() as connection:
            user_count = await connection.fetchval(
                "SELECT count(*) FROM telegram_users WHERE telegram_user_id = $1",
                self.user_id,
            )
        self.assertEqual(user_count, 0)
        self.assertEqual(
            await self.repository.fetch_telegram_recent_profiles(self.user_id), []
        )

    async def test_retention_cleanup_removes_expired_rows(self) -> None:
        await self.repository.upsert_telegram_user(self.user_id, username="sample")
        await self.repository.upsert_telegram_chat(self.chat_id, "group", "Testing")
        await self.repository.upsert_telegram_profile_history(
            self.user_id, self.steam_id, source="test"
        )
        await self.repository.upsert_telegram_context_profile_history(
            self.user_id, "chat-a", self.steam_id, source="inline"
        )
        await self.repository.upsert_seen_user(self.steam_id, 1_700_000_000)
        pool = await self.repository._get_pool()
        async with pool.acquire() as connection:
            for table in (
                "telegram_profile_history",
                "telegram_context_profile_history",
            ):
                await connection.execute(
                    f"UPDATE {table} SET last_requested_at = NOW() - INTERVAL '10 days' "
                    "WHERE telegram_user_id = $1",
                    self.user_id,
                )
            await connection.execute(
                "UPDATE telegram_users SET last_seen_at = NOW() - INTERVAL '10 days' "
                "WHERE telegram_user_id = $1",
                self.user_id,
            )
            await connection.execute(
                "UPDATE telegram_chats SET last_seen_at = NOW() - INTERVAL '10 days' "
                "WHERE chat_id = $1",
                self.chat_id,
            )
            await connection.execute(
                "UPDATE steam_users SET last_seen_at = NOW() - INTERVAL '10 days' "
                "WHERE steam_id = $1",
                self.steam_id,
            )

        deleted = await self.repository.cleanup_expired_data(
            history_retention_days=1,
            identity_retention_days=1,
            steam_profile_retention_days=1,
        )

        self.assertEqual(deleted["profile_history"], 1)
        self.assertEqual(deleted["context_history"], 1)
        self.assertEqual(deleted["telegram_users"], 1)
        self.assertEqual(deleted["telegram_chats"], 1)
        self.assertEqual(deleted["steam_users"], 1)

    async def test_concurrent_requests_increment_history_atomically(self) -> None:
        await asyncio.gather(*[
            self.repository.upsert_telegram_profile_history(self.user_id, self.steam_id, source="test")
            for _ in range(20)
        ])
        rows = await self.repository.fetch_telegram_recent_profiles(self.user_id)
        self.assertEqual(rows[0]["request_count"], 20)

    async def test_only_first_user_and_chat_are_new(self) -> None:
        values = await asyncio.gather(*[
            self.repository.upsert_telegram_user(self.user_id, username="sample") for _ in range(10)
        ])
        self.assertEqual(values.count(True), 1)
        self.assertEqual(values.count(False), 9)
        self.assertTrue(await self.repository.upsert_telegram_chat(self.chat_id, "group", "Testing"))
        self.assertFalse(await self.repository.upsert_telegram_chat(self.chat_id, "supergroup", "Testing"))

    async def test_snapshot_timestamp_and_new_flag(self) -> None:
        timestamp = 1_700_000_000
        snapshot = {"personaname": "Test user", "level": 42, "ban_status": {"vac": False}}
        self.assertTrue(await self.repository.upsert_profile_snapshot(self.steam_id, timestamp, snapshot))
        self.assertFalse(await self.repository.upsert_profile_snapshot(self.steam_id, timestamp, snapshot))
        self.assertEqual(await self.repository.fetch_steam_created_timestamp(self.steam_id), timestamp)
        await self.repository.mark_successful_render(self.steam_id, 187)
        pool = await self.repository._get_pool()
        async with pool.acquire() as connection:
            row = await connection.fetchrow(
                "SELECT last_known_personaname, last_known_level, last_render_elapsed_ms, "
                "steam_created_at FROM steam_users WHERE steam_id = $1", self.steam_id,
            )
        self.assertEqual(row["last_known_personaname"], "Test user")
        self.assertEqual(row["last_known_level"], 42)
        self.assertEqual(row["last_render_elapsed_ms"], 187)
        self.assertIsInstance(row["steam_created_at"], datetime.datetime)


if __name__ == "__main__":
    unittest.main()

"""PostgreSQL repository for SteamPicBot (asyncpg, pooled, non-blocking)."""

import asyncio
import datetime
import json
import logging

import asyncpg

from src.config import get_database_url, get_postgres_pool_max_size

logger = logging.getLogger(__name__)

CREATE_STEAM_USERS_SQL = """
CREATE TABLE IF NOT EXISTS steam_users (
    steam_id TEXT PRIMARY KEY,
    steam_created_at TIMESTAMPTZ,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_profile_update_at TIMESTAMPTZ,
    last_successful_render_at TIMESTAMPTZ,
    last_render_elapsed_ms INTEGER,
    last_known_personaname TEXT,
    last_known_realname TEXT,
    last_known_avatar_url TEXT,
    last_known_profile_background_url TEXT,
    last_known_location TEXT,
    last_known_country_code TEXT,
    last_known_level INTEGER,
    last_known_games_count INTEGER,
    last_known_featured_badge_name TEXT,
    last_known_featured_badge_xp TEXT,
    last_known_last_online_text TEXT,
    last_known_ban_status_json TEXT
);
"""

UPSERT_STEAM_USER_SQL = """
INSERT INTO steam_users (steam_id, steam_created_at, first_seen_at, last_seen_at)
VALUES ($1, $2, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
ON CONFLICT(steam_id) DO UPDATE SET
    steam_created_at = COALESCE(steam_users.steam_created_at, excluded.steam_created_at),
    last_seen_at = CURRENT_TIMESTAMP;
"""

UPSERT_PROFILE_SNAPSHOT_SQL = """
INSERT INTO steam_users (
    steam_id,
    steam_created_at,
    first_seen_at,
    last_seen_at,
    last_profile_update_at,
    last_known_personaname,
    last_known_realname,
    last_known_avatar_url,
    last_known_profile_background_url,
    last_known_location,
    last_known_country_code,
    last_known_level,
    last_known_games_count,
    last_known_featured_badge_name,
    last_known_featured_badge_xp,
    last_known_last_online_text,
    last_known_ban_status_json
)
VALUES ($1, $2, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
ON CONFLICT(steam_id) DO UPDATE SET
    steam_created_at = COALESCE(steam_users.steam_created_at, excluded.steam_created_at),
    last_seen_at = CURRENT_TIMESTAMP,
    last_profile_update_at = CURRENT_TIMESTAMP,
    last_known_personaname = COALESCE(excluded.last_known_personaname, steam_users.last_known_personaname),
    last_known_realname = COALESCE(excluded.last_known_realname, steam_users.last_known_realname),
    last_known_avatar_url = COALESCE(excluded.last_known_avatar_url, steam_users.last_known_avatar_url),
    last_known_profile_background_url = COALESCE(excluded.last_known_profile_background_url, steam_users.last_known_profile_background_url),
    last_known_location = COALESCE(excluded.last_known_location, steam_users.last_known_location),
    last_known_country_code = COALESCE(excluded.last_known_country_code, steam_users.last_known_country_code),
    last_known_level = COALESCE(excluded.last_known_level, steam_users.last_known_level),
    last_known_games_count = COALESCE(excluded.last_known_games_count, steam_users.last_known_games_count),
    last_known_featured_badge_name = COALESCE(excluded.last_known_featured_badge_name, steam_users.last_known_featured_badge_name),
    last_known_featured_badge_xp = COALESCE(excluded.last_known_featured_badge_xp, steam_users.last_known_featured_badge_xp),
    last_known_last_online_text = COALESCE(excluded.last_known_last_online_text, steam_users.last_known_last_online_text),
    last_known_ban_status_json = COALESCE(excluded.last_known_ban_status_json, steam_users.last_known_ban_status_json);
"""

MARK_SUCCESSFUL_RENDER_SQL = """
UPDATE steam_users
SET last_successful_render_at = CURRENT_TIMESTAMP,
    last_render_elapsed_ms = $1
WHERE steam_id = $2;
"""

CREATE_TELEGRAM_PROFILE_HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS telegram_profile_history (
    telegram_user_id BIGINT NOT NULL,
    steam_id TEXT NOT NULL,
    profile_input TEXT,
    display_name TEXT,
    photo_file_id TEXT,
    source TEXT,
    first_requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    request_count INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (telegram_user_id, steam_id)
);
"""

CREATE_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS telegram_context_profile_history (
    telegram_user_id BIGINT NOT NULL,
    chat_instance TEXT NOT NULL,
    steam_id TEXT NOT NULL,
    profile_input TEXT,
    display_name TEXT,
    photo_file_id TEXT,
    source TEXT,
    first_requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    request_count INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (telegram_user_id, chat_instance, steam_id)
);
"""

CREATE_TELEGRAM_USERS_SQL = """
CREATE TABLE IF NOT EXISTS telegram_users (
    telegram_user_id BIGINT PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    last_name TEXT,
    language_code TEXT,
    is_bot BOOLEAN NOT NULL DEFAULT FALSE,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

CREATE_TELEGRAM_CHATS_SQL = """
CREATE TABLE IF NOT EXISTS telegram_chats (
    chat_id BIGINT PRIMARY KEY,
    chat_type TEXT NOT NULL,
    title TEXT,
    username TEXT,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

UPSERT_TELEGRAM_PROFILE_HISTORY_SQL = """
INSERT INTO telegram_profile_history (
    telegram_user_id,
    steam_id,
    profile_input,
    display_name,
    photo_file_id,
    source,
    first_requested_at,
    last_requested_at,
    request_count
)
VALUES ($1, $2, $3, $4, $5, $6, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1)
ON CONFLICT(telegram_user_id, steam_id) DO UPDATE SET
    profile_input = COALESCE(excluded.profile_input, telegram_profile_history.profile_input),
    display_name = COALESCE(excluded.display_name, telegram_profile_history.display_name),
    photo_file_id = COALESCE(excluded.photo_file_id, telegram_profile_history.photo_file_id),
    source = COALESCE(excluded.source, telegram_profile_history.source),
    last_requested_at = CURRENT_TIMESTAMP,
    request_count = telegram_profile_history.request_count + 1;
"""

UPSERT_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL = """
INSERT INTO telegram_context_profile_history (
    telegram_user_id,
    chat_instance,
    steam_id,
    profile_input,
    display_name,
    photo_file_id,
    source,
    first_requested_at,
    last_requested_at,
    request_count
)
VALUES ($1, $2, $3, $4, $5, $6, $7, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1)
ON CONFLICT(telegram_user_id, chat_instance, steam_id) DO UPDATE SET
    profile_input = COALESCE(excluded.profile_input, telegram_context_profile_history.profile_input),
    display_name = COALESCE(excluded.display_name, telegram_context_profile_history.display_name),
    photo_file_id = COALESCE(excluded.photo_file_id, telegram_context_profile_history.photo_file_id),
    source = COALESCE(excluded.source, telegram_context_profile_history.source),
    last_requested_at = CURRENT_TIMESTAMP,
    request_count = telegram_context_profile_history.request_count + 1;
"""

UPSERT_TELEGRAM_USER_SQL = """
INSERT INTO telegram_users (
    telegram_user_id,
    username,
    first_name,
    last_name,
    language_code,
    is_bot,
    first_seen_at,
    last_seen_at
)
VALUES ($1, $2, $3, $4, $5, $6, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
ON CONFLICT(telegram_user_id) DO UPDATE SET
    username = COALESCE(excluded.username, telegram_users.username),
    first_name = COALESCE(excluded.first_name, telegram_users.first_name),
    last_name = COALESCE(excluded.last_name, telegram_users.last_name),
    language_code = COALESCE(excluded.language_code, telegram_users.language_code),
    is_bot = excluded.is_bot,
    last_seen_at = CURRENT_TIMESTAMP;
"""

UPSERT_TELEGRAM_CHAT_SQL = """
INSERT INTO telegram_chats (
    chat_id,
    chat_type,
    title,
    username,
    first_seen_at,
    last_seen_at
)
VALUES ($1, $2, $3, $4, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
ON CONFLICT(chat_id) DO UPDATE SET
    chat_type = excluded.chat_type,
    title = COALESCE(excluded.title, telegram_chats.title),
    username = COALESCE(excluded.username, telegram_chats.username),
    last_seen_at = CURRENT_TIMESTAMP;
"""

DELETE_TELEGRAM_PROFILE_HISTORY_SQL = """
DELETE FROM telegram_profile_history
WHERE telegram_user_id = $1;
"""

DELETE_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL = """
DELETE FROM telegram_context_profile_history
WHERE telegram_user_id = $1;
"""

DELETE_TELEGRAM_USER_SQL = """
DELETE FROM telegram_users
WHERE telegram_user_id = $1;
"""

DELETE_TELEGRAM_CHAT_SQL = """
DELETE FROM telegram_chats
WHERE chat_id = $1;
"""


# Additional indexes for the "recent profiles" queries.
CREATE_INDEXES_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_profile_history_recent "
    "ON telegram_profile_history (telegram_user_id, last_requested_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_context_history_recent "
    "ON telegram_context_profile_history (telegram_user_id, chat_instance, last_requested_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_steam_users_recent "
    "ON steam_users (last_seen_at DESC)",
)

# Incremental additions support existing PostgreSQL installations of this application.
PROFILE_COLUMNS = {
    "last_profile_update_at": "TIMESTAMPTZ",
    "last_successful_render_at": "TIMESTAMPTZ",
    "last_render_elapsed_ms": "INTEGER",
    "last_known_personaname": "TEXT",
    "last_known_realname": "TEXT",
    "last_known_avatar_url": "TEXT",
    "last_known_profile_background_url": "TEXT",
    "last_known_location": "TEXT",
    "last_known_country_code": "TEXT",
    "last_known_level": "INTEGER",
    "last_known_games_count": "INTEGER",
    "last_known_featured_badge_name": "TEXT",
    "last_known_featured_badge_xp": "TEXT",
    "last_known_last_online_text": "TEXT",
    "last_known_ban_status_json": "TEXT",
}


class SteamUserRepository:
    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()

    async def initialize(self) -> bool:
        if self._pool is not None:
            return True
        async with self._lock:
            if self._pool is not None:
                return True
            # No pool escapes until DDL succeeds. Bad credentials fail startup.
            pool = await asyncpg.create_pool(
                dsn=get_database_url(),
                min_size=1,
                max_size=get_postgres_pool_max_size(),
                command_timeout=15,
            )
            try:
                async with pool.acquire() as connection:
                    async with connection.transaction():
                        for statement in (
                            CREATE_STEAM_USERS_SQL,
                            CREATE_TELEGRAM_PROFILE_HISTORY_SQL,
                            CREATE_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL,
                            CREATE_TELEGRAM_USERS_SQL,
                            CREATE_TELEGRAM_CHATS_SQL,
                        ):
                            await connection.execute(statement)
                        for name, column_type in PROFILE_COLUMNS.items():
                            # Both the column names and their types are internal constants.
                            await connection.execute(
                                f"ALTER TABLE steam_users ADD COLUMN IF NOT EXISTS {name} {column_type}"
                            )
                        for statement in CREATE_INDEXES_SQL:
                            await connection.execute(statement)
            except BaseException:
                await pool.close()
                raise
            self._pool = pool
        return True

    async def _get_pool(self) -> asyncpg.Pool:
        await self.initialize()
        assert self._pool is not None
        return self._pool

    @staticmethod
    def _timestamp_to_datetime(timestamp: int | None) -> datetime.datetime | None:
        if timestamp is None or timestamp == 0:
            return None
        return datetime.datetime.fromtimestamp(int(timestamp), tz=datetime.timezone.utc)

    async def upsert_seen_user(self, steam_id: str, steam_created_timestamp: int | None) -> None:
        if not steam_id:
            return
        try:
            pool = await self._get_pool()
            async with pool.acquire() as connection:
                await connection.execute(
                    UPSERT_STEAM_USER_SQL,
                    steam_id,
                    self._timestamp_to_datetime(steam_created_timestamp),
                )
        except Exception:
            logger.exception("Steam user database upsert failed")

    async def upsert_profile_snapshot(
        self, steam_id: str, steam_created_timestamp: int | None, snapshot: dict
    ) -> bool:
        if not steam_id:
            return False
        try:
            pool = await self._get_pool()
            steam_created_at = self._timestamp_to_datetime(steam_created_timestamp)
            ban_status = snapshot.get("ban_status")
            featured_badge = snapshot.get("featured_badge") or {}
            values = (
                steam_id,
                steam_created_at,
                snapshot.get("personaname") or None,
                snapshot.get("realname") or None,
                snapshot.get("avatar_url") or None,
                snapshot.get("profile_background_url") or None,
                snapshot.get("location") or None,
                snapshot.get("country_code") or None,
                snapshot.get("level"),
                snapshot.get("games_count"),
                featured_badge.get("name") or None,
                featured_badge.get("xp") or None,
                snapshot.get("last_online_text") or None,
                json.dumps(ban_status, ensure_ascii=False, sort_keys=True) if ban_status else None,
            )
            async with pool.acquire() as connection:
                async with connection.transaction():
                    # DO NOTHING RETURNING identifies first insert correctly during
                    # concurrent requests without race-prone SELECT-then-INSERT.
                    inserted = await connection.fetchval(
                        "INSERT INTO steam_users (steam_id, steam_created_at) "
                        "VALUES ($1, $2) ON CONFLICT (steam_id) DO NOTHING RETURNING 1",
                        steam_id, steam_created_at,
                    )
                    await connection.execute(UPSERT_PROFILE_SNAPSHOT_SQL, *values)
            return inserted is not None
        except Exception:
            logger.exception("Steam user profile snapshot upsert failed")
            return False

    async def mark_successful_render(self, steam_id: str, elapsed_ms: int | None = None) -> None:
        if not steam_id:
            return
        try:
            pool = await self._get_pool()
            async with pool.acquire() as connection:
                await connection.execute(MARK_SUCCESSFUL_RENDER_SQL, elapsed_ms, steam_id)
        except Exception:
            logger.exception("Steam user render metric update failed")

    async def upsert_telegram_user(
        self,
        telegram_user_id: int,
        username: str = "",
        first_name: str = "",
        last_name: str = "",
        language_code: str = "",
        is_bot: bool = False,
    ) -> bool:
        if not telegram_user_id:
            return False
        try:
            pool = await self._get_pool()
            async with pool.acquire() as connection:
                async with connection.transaction():
                    inserted = await connection.fetchval(
                        "INSERT INTO telegram_users (telegram_user_id) VALUES ($1) "
                        "ON CONFLICT (telegram_user_id) DO NOTHING RETURNING 1",
                        telegram_user_id,
                    )
                    await connection.execute(
                        UPSERT_TELEGRAM_USER_SQL,
                        telegram_user_id, username or None, first_name or None,
                        last_name or None, language_code or None, bool(is_bot),
                    )
            return inserted is not None
        except Exception:
            logger.exception("Telegram user database upsert failed")
            return False

    async def upsert_telegram_chat(
        self, chat_id: int, chat_type: str, title: str = "", username: str = ""
    ) -> bool:
        if not chat_id or not chat_type:
            return False
        try:
            pool = await self._get_pool()
            async with pool.acquire() as connection:
                async with connection.transaction():
                    inserted = await connection.fetchval(
                        "INSERT INTO telegram_chats (chat_id, chat_type) VALUES ($1, $2) "
                        "ON CONFLICT (chat_id) DO NOTHING RETURNING 1",
                        chat_id, chat_type,
                    )
                    await connection.execute(
                        UPSERT_TELEGRAM_CHAT_SQL, chat_id, chat_type, title or None, username or None
                    )
            return inserted is not None
        except Exception:
            logger.exception("Telegram chat database upsert failed")
            return False

    async def upsert_telegram_profile_history(
        self, telegram_user_id: int, steam_id: str, profile_input: str = "",
        display_name: str = "", photo_file_id: str = "", source: str = "",
    ) -> None:
        if not telegram_user_id or not steam_id:
            return
        try:
            pool = await self._get_pool()
            async with pool.acquire() as connection:
                await connection.execute(
                    UPSERT_TELEGRAM_PROFILE_HISTORY_SQL,
                    telegram_user_id, steam_id, profile_input or None,
                    display_name or None, photo_file_id or None, source or None,
                )
        except Exception:
            logger.exception("Telegram profile history upsert failed")

    async def fetch_telegram_recent_profiles(self, telegram_user_id: int, limit: int = 5) -> list[dict]:
        if not telegram_user_id:
            return []
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            rows = await connection.fetch(
                """SELECT telegram_user_id, steam_id, profile_input, display_name,
                          photo_file_id, source, first_requested_at, last_requested_at,
                          request_count
                   FROM telegram_profile_history
                   WHERE telegram_user_id = $1
                   ORDER BY last_requested_at DESC, steam_id
                   LIMIT $2""",
                telegram_user_id, max(0, limit),
            )
            return [dict(row) for row in rows]

    async def upsert_telegram_context_profile_history(
        self, telegram_user_id: int, chat_instance: str, steam_id: str,
        profile_input: str = "", display_name: str = "", photo_file_id: str = "",
        source: str = "",
    ) -> None:
        if not telegram_user_id or not chat_instance or not steam_id:
            return
        try:
            pool = await self._get_pool()
            async with pool.acquire() as connection:
                await connection.execute(
                    UPSERT_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL,
                    telegram_user_id, chat_instance, steam_id, profile_input or None,
                    display_name or None, photo_file_id or None, source or None,
                )
        except Exception:
            logger.exception("Telegram context profile history upsert failed")

    async def fetch_telegram_context_recent_profiles(
        self, telegram_user_id: int, chat_instance: str, limit: int = 5,
    ) -> list[dict]:
        if not telegram_user_id or not chat_instance:
            return []
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            rows = await connection.fetch(
                """SELECT telegram_user_id, chat_instance, steam_id, profile_input,
                          display_name, photo_file_id, source, first_requested_at,
                          last_requested_at, request_count
                   FROM telegram_context_profile_history
                   WHERE telegram_user_id = $1 AND chat_instance = $2
                   ORDER BY last_requested_at DESC, steam_id
                   LIMIT $3""",
                telegram_user_id, chat_instance, max(0, limit),
            )
            return [dict(row) for row in rows]

    async def clear_telegram_profile_history(self, telegram_user_id: int) -> int:
        if not telegram_user_id:
            return 0
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                deleted_a = await connection.execute(DELETE_TELEGRAM_PROFILE_HISTORY_SQL, telegram_user_id)
                deleted_b = await connection.execute(DELETE_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL, telegram_user_id)
        return int(deleted_a.rsplit(" ", 1)[-1]) + int(deleted_b.rsplit(" ", 1)[-1])

    async def delete_telegram_account_data(self, telegram_user_id: int) -> int:
        if not telegram_user_id:
            return 0
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                results = (
                    await connection.execute(
                        DELETE_TELEGRAM_PROFILE_HISTORY_SQL, telegram_user_id
                    ),
                    await connection.execute(
                        DELETE_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL,
                        telegram_user_id,
                    ),
                    await connection.execute(
                        DELETE_TELEGRAM_USER_SQL, telegram_user_id
                    ),
                    # Older installations may have stored private chats as rows.
                    await connection.execute(
                        DELETE_TELEGRAM_CHAT_SQL, telegram_user_id
                    ),
                )
        return sum(int(result.rsplit(" ", 1)[-1]) for result in results)

    async def delete_telegram_chat(self, chat_id: int) -> int:
        if not chat_id:
            return 0
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            result = await connection.execute(DELETE_TELEGRAM_CHAT_SQL, chat_id)
        return int(result.rsplit(" ", 1)[-1])

    async def cleanup_expired_data(
        self,
        *,
        history_retention_days: int,
        identity_retention_days: int,
        steam_profile_retention_days: int,
    ) -> dict[str, int]:
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                results = {
                    "profile_history": await connection.execute(
                        "DELETE FROM telegram_profile_history "
                        "WHERE last_requested_at < NOW() - ($1 * INTERVAL '1 day')",
                        history_retention_days,
                    ),
                    "context_history": await connection.execute(
                        "DELETE FROM telegram_context_profile_history "
                        "WHERE last_requested_at < NOW() - ($1 * INTERVAL '1 day')",
                        history_retention_days,
                    ),
                    "telegram_users": await connection.execute(
                        "DELETE FROM telegram_users "
                        "WHERE last_seen_at < NOW() - ($1 * INTERVAL '1 day')",
                        identity_retention_days,
                    ),
                    "telegram_chats": await connection.execute(
                        "DELETE FROM telegram_chats "
                        "WHERE last_seen_at < NOW() - ($1 * INTERVAL '1 day')",
                        identity_retention_days,
                    ),
                    "steam_users": await connection.execute(
                        "DELETE FROM steam_users s "
                        "WHERE s.last_seen_at < NOW() - ($1 * INTERVAL '1 day') "
                        "AND NOT EXISTS ("
                        "SELECT 1 FROM telegram_profile_history h "
                        "WHERE h.steam_id = s.steam_id"
                        ") AND NOT EXISTS ("
                        "SELECT 1 FROM telegram_context_profile_history h "
                        "WHERE h.steam_id = s.steam_id"
                        ")",
                        steam_profile_retention_days,
                    ),
                }
        return {
            name: int(result.rsplit(" ", 1)[-1])
            for name, result in results.items()
        }

    async def fetch_steam_created_timestamp(self, steam_id: str) -> int | None:
        if not steam_id:
            return None
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            created_at = await connection.fetchval(
                "SELECT steam_created_at FROM steam_users WHERE steam_id = $1", steam_id
            )
        if created_at is None:
            return None
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=datetime.timezone.utc)
        return int(created_at.timestamp())

    async def fetch_recent_users(self, limit: int = 20) -> list[dict]:
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            rows = await connection.fetch(
                """SELECT steam_id, steam_created_at, first_seen_at, last_seen_at,
                          last_profile_update_at, last_successful_render_at,
                          last_render_elapsed_ms, last_known_personaname,
                          last_known_realname, last_known_level, last_known_games_count,
                          last_known_location, last_known_country_code,
                          last_known_featured_badge_name
                   FROM steam_users ORDER BY last_seen_at DESC, steam_id LIMIT $1""",
                max(0, limit),
            )
            return [dict(row) for row in rows]

    async def close(self) -> None:
        async with self._lock:
            pool, self._pool = self._pool, None
            if pool is not None:
                await pool.close()


steam_user_repository = SteamUserRepository()

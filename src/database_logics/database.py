import asyncio
import datetime
import json
import logging
import sqlite3
from pathlib import Path

from src.config import get_database_path


CREATE_STEAM_USERS_SQL = """
CREATE TABLE IF NOT EXISTS steam_users (
    steam_id TEXT PRIMARY KEY,
    steam_created_at TEXT,
    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_profile_update_at TEXT,
    last_successful_render_at TEXT,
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
VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
ON CONFLICT(steam_id) DO UPDATE SET
    steam_created_at = COALESCE(steam_users.steam_created_at, excluded.steam_created_at),
    last_seen_at = CURRENT_TIMESTAMP;
"""


PROFILE_COLUMNS = {
    "last_profile_update_at": "TEXT",
    "last_successful_render_at": "TEXT",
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
VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
    last_render_elapsed_ms = ?
WHERE steam_id = ?;
"""


CREATE_TELEGRAM_PROFILE_HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS telegram_profile_history (
    telegram_user_id INTEGER NOT NULL,
    steam_id TEXT NOT NULL,
    profile_input TEXT,
    display_name TEXT,
    photo_file_id TEXT,
    source TEXT,
    first_requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    request_count INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (telegram_user_id, steam_id)
);
"""


CREATE_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS telegram_context_profile_history (
    telegram_user_id INTEGER NOT NULL,
    chat_instance TEXT NOT NULL,
    steam_id TEXT NOT NULL,
    profile_input TEXT,
    display_name TEXT,
    photo_file_id TEXT,
    source TEXT,
    first_requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    request_count INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (telegram_user_id, chat_instance, steam_id)
);
"""


CREATE_TELEGRAM_USERS_SQL = """
CREATE TABLE IF NOT EXISTS telegram_users (
    telegram_user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    last_name TEXT,
    language_code TEXT,
    is_bot INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


CREATE_TELEGRAM_CHATS_SQL = """
CREATE TABLE IF NOT EXISTS telegram_chats (
    chat_id INTEGER PRIMARY KEY,
    chat_type TEXT NOT NULL,
    title TEXT,
    username TEXT,
    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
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
VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1)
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
VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1)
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
VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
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
VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
ON CONFLICT(chat_id) DO UPDATE SET
    chat_type = excluded.chat_type,
    title = COALESCE(excluded.title, telegram_chats.title),
    username = COALESCE(excluded.username, telegram_chats.username),
    last_seen_at = CURRENT_TIMESTAMP;
"""


DELETE_TELEGRAM_PROFILE_HISTORY_SQL = """
DELETE FROM telegram_profile_history
WHERE telegram_user_id = ?;
"""


class SteamUserRepository:
    def __init__(self):
        self._schema_ready = False
        self._lock = asyncio.Lock()

    async def upsert_seen_user(self, steam_id: str, steam_created_timestamp: int | None) -> None:
        if not steam_id:
            return

        try:
            await self.initialize()
            steam_created_at = self._timestamp_to_text(steam_created_timestamp)
            await asyncio.to_thread(self._upsert_seen_user_sync, steam_id, steam_created_at)
        except Exception as e:
            logging.error(f"Steam user database upsert failed: {type(e).__name__}")

    async def initialize(self) -> bool:
        if self._schema_ready:
            return True

        async with self._lock:
            if self._schema_ready:
                return True

            await asyncio.to_thread(self._initialize_sync)
            self._schema_ready = True
            return True

    def _initialize_sync(self) -> None:
        database_path = get_database_path()
        database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect(database_path) as connection:
            connection.execute(CREATE_STEAM_USERS_SQL)
            connection.execute(CREATE_TELEGRAM_PROFILE_HISTORY_SQL)
            connection.execute(CREATE_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL)
            connection.execute(CREATE_TELEGRAM_USERS_SQL)
            connection.execute(CREATE_TELEGRAM_CHATS_SQL)
            self._migrate_steam_users_sync(connection)

    def _migrate_steam_users_sync(self, connection: sqlite3.Connection) -> None:
        existing_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(steam_users)").fetchall()
        }
        for column, column_type in PROFILE_COLUMNS.items():
            if column not in existing_columns:
                try:
                    connection.execute(f"ALTER TABLE steam_users ADD COLUMN {column} {column_type}")
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error).lower():
                        raise

    def _upsert_seen_user_sync(self, steam_id: str, steam_created_at: str | None) -> None:
        with self._connect(get_database_path()) as connection:
            connection.execute(UPSERT_STEAM_USER_SQL, (steam_id, steam_created_at))

    async def upsert_profile_snapshot(
        self,
        steam_id: str,
        steam_created_timestamp: int | None,
        snapshot: dict,
    ) -> bool:
        if not steam_id:
            return False

        try:
            await self.initialize()
            steam_created_at = self._timestamp_to_text(steam_created_timestamp)
            return await asyncio.to_thread(self._upsert_profile_snapshot_sync, steam_id, steam_created_at, snapshot)
        except Exception as e:
            logging.error(f"Steam user profile snapshot upsert failed: {type(e).__name__}")
            return False

    def _upsert_profile_snapshot_sync(self, steam_id: str, steam_created_at: str | None, snapshot: dict) -> bool:
        ban_status = snapshot.get("ban_status")
        ban_status_json = json.dumps(ban_status, ensure_ascii=False, sort_keys=True) if ban_status else None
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
            ban_status_json,
        )
        with self._connect(get_database_path()) as connection:
            exists = connection.execute(
                "SELECT 1 FROM steam_users WHERE steam_id = ?",
                (steam_id,),
            ).fetchone()
            connection.execute(UPSERT_PROFILE_SNAPSHOT_SQL, values)
            return exists is None

    async def mark_successful_render(self, steam_id: str, elapsed_ms: int | None = None) -> None:
        if not steam_id:
            return

        try:
            await self.initialize()
            await asyncio.to_thread(self._mark_successful_render_sync, steam_id, elapsed_ms)
        except Exception as e:
            logging.error(f"Steam user render metric update failed: {type(e).__name__}")

    def _mark_successful_render_sync(self, steam_id: str, elapsed_ms: int | None) -> None:
        with self._connect(get_database_path()) as connection:
            connection.execute(MARK_SUCCESSFUL_RENDER_SQL, (elapsed_ms, steam_id))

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
            await self.initialize()
            return await asyncio.to_thread(
                self._upsert_telegram_user_sync,
                telegram_user_id,
                username,
                first_name,
                last_name,
                language_code,
                is_bot,
            )
        except Exception as e:
            logging.error(f"Telegram user database upsert failed: {type(e).__name__}")
            return False

    def _upsert_telegram_user_sync(
        self,
        telegram_user_id: int,
        username: str,
        first_name: str,
        last_name: str,
        language_code: str,
        is_bot: bool,
    ) -> bool:
        with self._connect(get_database_path()) as connection:
            exists = connection.execute(
                "SELECT 1 FROM telegram_users WHERE telegram_user_id = ?",
                (telegram_user_id,),
            ).fetchone()
            connection.execute(
                UPSERT_TELEGRAM_USER_SQL,
                (
                    telegram_user_id,
                    username or None,
                    first_name or None,
                    last_name or None,
                    language_code or None,
                    1 if is_bot else 0,
                ),
            )
            return exists is None

    async def upsert_telegram_chat(
        self,
        chat_id: int,
        chat_type: str,
        title: str = "",
        username: str = "",
    ) -> bool:
        if not chat_id or not chat_type:
            return False

        try:
            await self.initialize()
            return await asyncio.to_thread(
                self._upsert_telegram_chat_sync,
                chat_id,
                chat_type,
                title,
                username,
            )
        except Exception as e:
            logging.error(f"Telegram chat database upsert failed: {type(e).__name__}")
            return False

    def _upsert_telegram_chat_sync(
        self,
        chat_id: int,
        chat_type: str,
        title: str,
        username: str,
    ) -> bool:
        with self._connect(get_database_path()) as connection:
            exists = connection.execute(
                "SELECT 1 FROM telegram_chats WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
            connection.execute(
                UPSERT_TELEGRAM_CHAT_SQL,
                (
                    chat_id,
                    chat_type,
                    title or None,
                    username or None,
                ),
            )
            return exists is None

    async def upsert_telegram_profile_history(
        self,
        telegram_user_id: int,
        steam_id: str,
        profile_input: str = "",
        display_name: str = "",
        photo_file_id: str = "",
        source: str = "",
    ) -> None:
        if not telegram_user_id or not steam_id:
            return

        try:
            await self.initialize()
            await asyncio.to_thread(
                self._upsert_telegram_profile_history_sync,
                telegram_user_id,
                steam_id,
                profile_input,
                display_name,
                photo_file_id,
                source,
            )
        except Exception as e:
            logging.error(f"Telegram profile history upsert failed: {type(e).__name__}")

    def _upsert_telegram_profile_history_sync(
        self,
        telegram_user_id: int,
        steam_id: str,
        profile_input: str,
        display_name: str,
        photo_file_id: str,
        source: str,
    ) -> None:
        with self._connect(get_database_path()) as connection:
            connection.execute(
                UPSERT_TELEGRAM_PROFILE_HISTORY_SQL,
                (
                    telegram_user_id,
                    steam_id,
                    profile_input or None,
                    display_name or None,
                    photo_file_id or None,
                    source or None,
                ),
            )

    async def fetch_telegram_recent_profiles(self, telegram_user_id: int, limit: int = 5) -> list[dict]:
        if not telegram_user_id:
            return []

        await self.initialize()
        return await asyncio.to_thread(self._fetch_telegram_recent_profiles_sync, telegram_user_id, limit)

    def _fetch_telegram_recent_profiles_sync(self, telegram_user_id: int, limit: int) -> list[dict]:
        with self._connect(get_database_path()) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT
                    telegram_user_id,
                    steam_id,
                    profile_input,
                    display_name,
                    photo_file_id,
                    source,
                    first_requested_at,
                    last_requested_at,
                    request_count
                FROM telegram_profile_history
                WHERE telegram_user_id = ?
                ORDER BY last_requested_at DESC
                LIMIT ?
                """,
                (telegram_user_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    async def upsert_telegram_context_profile_history(
        self,
        telegram_user_id: int,
        chat_instance: str,
        steam_id: str,
        profile_input: str = "",
        display_name: str = "",
        photo_file_id: str = "",
        source: str = "",
    ) -> None:
        if not telegram_user_id or not chat_instance or not steam_id:
            return

        try:
            await self.initialize()
            await asyncio.to_thread(
                self._upsert_telegram_context_profile_history_sync,
                telegram_user_id,
                chat_instance,
                steam_id,
                profile_input,
                display_name,
                photo_file_id,
                source,
            )
        except Exception as e:
            logging.error(f"Telegram context profile history upsert failed: {type(e).__name__}")

    def _upsert_telegram_context_profile_history_sync(
        self,
        telegram_user_id: int,
        chat_instance: str,
        steam_id: str,
        profile_input: str,
        display_name: str,
        photo_file_id: str,
        source: str,
    ) -> None:
        with self._connect(get_database_path()) as connection:
            connection.execute(
                UPSERT_TELEGRAM_CONTEXT_PROFILE_HISTORY_SQL,
                (
                    telegram_user_id,
                    chat_instance,
                    steam_id,
                    profile_input or None,
                    display_name or None,
                    photo_file_id or None,
                    source or None,
                ),
            )

    async def fetch_telegram_context_recent_profiles(
        self,
        telegram_user_id: int,
        chat_instance: str,
        limit: int = 5,
    ) -> list[dict]:
        if not telegram_user_id or not chat_instance:
            return []

        await self.initialize()
        return await asyncio.to_thread(
            self._fetch_telegram_context_recent_profiles_sync,
            telegram_user_id,
            chat_instance,
            limit,
        )

    def _fetch_telegram_context_recent_profiles_sync(
        self,
        telegram_user_id: int,
        chat_instance: str,
        limit: int,
    ) -> list[dict]:
        with self._connect(get_database_path()) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT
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
                FROM telegram_context_profile_history
                WHERE telegram_user_id = ?
                  AND chat_instance = ?
                ORDER BY last_requested_at DESC
                LIMIT ?
                """,
                (telegram_user_id, chat_instance, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    async def clear_telegram_profile_history(self, telegram_user_id: int) -> int:
        if not telegram_user_id:
            return 0

        await self.initialize()
        return await asyncio.to_thread(self._clear_telegram_profile_history_sync, telegram_user_id)

    def _clear_telegram_profile_history_sync(self, telegram_user_id: int) -> int:
        with self._connect(get_database_path()) as connection:
            cursor = connection.execute(DELETE_TELEGRAM_PROFILE_HISTORY_SQL, (telegram_user_id,))
            return cursor.rowcount

    async def fetch_steam_created_timestamp(self, steam_id: str) -> int | None:
        if not steam_id:
            return None

        await self.initialize()
        return await asyncio.to_thread(self._fetch_steam_created_timestamp_sync, steam_id)

    def _fetch_steam_created_timestamp_sync(self, steam_id: str) -> int | None:
        with self._connect(get_database_path()) as connection:
            row = connection.execute(
                "SELECT steam_created_at FROM steam_users WHERE steam_id = ?",
                (steam_id,),
            ).fetchone()

        if not row or not row[0]:
            return None

        try:
            created_at = datetime.datetime.fromisoformat(row[0])
            return int(created_at.timestamp())
        except ValueError:
            return None

    @staticmethod
    def _connect(database_path: Path) -> sqlite3.Connection:
        connection = sqlite3.connect(database_path, timeout=15)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=15000")
        return connection

    @staticmethod
    def _timestamp_to_text(timestamp: int | None) -> str | None:
        if not timestamp:
            return None
        return datetime.datetime.fromtimestamp(int(timestamp), tz=datetime.UTC).isoformat()

    async def fetch_recent_users(self, limit: int = 20) -> list[dict]:
        await self.initialize()
        return await asyncio.to_thread(self._fetch_recent_users_sync, limit)

    def _fetch_recent_users_sync(self, limit: int) -> list[dict]:
        with self._connect(get_database_path()) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT
                    steam_id,
                    steam_created_at,
                    first_seen_at,
                    last_seen_at,
                    last_profile_update_at,
                    last_successful_render_at,
                    last_render_elapsed_ms,
                    last_known_personaname,
                    last_known_realname,
                    last_known_level,
                    last_known_games_count,
                    last_known_location,
                    last_known_country_code,
                    last_known_featured_badge_name
                FROM steam_users
                ORDER BY last_seen_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    async def close(self) -> None:
        return None


steam_user_repository = SteamUserRepository()

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"

_ENV_LOADED = False


def load_env(path: Path = ENV_PATH):
    global _ENV_LOADED
    if _ENV_LOADED:
        return

    _ENV_LOADED = True
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        name, value = line.split("=", 1)
        name = name.strip().lstrip("\ufeff")
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(name, value)


def get_env(name: str, default: str = "", required: bool = False) -> str:
    load_env()
    value = os.environ.get(name, default)
    if required and not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def get_int_env(name: str, default: int, minimum: int = 1) -> int:
    value = get_env(name, str(default))
    try:
        parsed = int(value)
    except ValueError:
        return default
    return max(minimum, parsed)


def get_optional_int_env(name: str) -> int | None:
    value = get_env(name, "")
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def get_bool_env(name: str, default: bool = False) -> bool:
    value = get_env(name, "true" if default else "false").strip().lower()
    return value in {"1", "true", "yes", "on"}


def get_steam_api_key() -> str:
    return get_env("STEAM_API_KEY", required=True)


def get_default_steam_profile() -> str:
    return get_env("STEAM_PROFILE_INPUT", "tankovvv")


def get_telegram_bot_token() -> str:
    return get_env("TELEGRAM_BOT_TOKEN")


def get_telegram_service_chat_id() -> int | None:
    return get_optional_int_env("TELEGRAM_SERVICE_CHAT_ID")


def get_database_url() -> str:
    return get_env("DATABASE_URL", required=True)


def get_postgres_pool_max_size() -> int:
    return get_int_env("POSTGRES_POOL_MAX_SIZE", 10, minimum=1)


def get_profile_render_concurrency() -> int:
    return get_int_env("PROFILE_RENDER_CONCURRENCY", 3)


def get_profile_render_timeout_seconds() -> int:
    return get_int_env("PROFILE_RENDER_TIMEOUT_SECONDS", 45)


def get_profile_queue_timeout_seconds() -> int:
    return get_int_env("PROFILE_QUEUE_TIMEOUT_SECONDS", 5)


def get_profile_render_queue_max_size() -> int:
    return get_int_env("PROFILE_RENDER_QUEUE_MAX_SIZE", 100)


def get_profile_requests_per_user() -> int:
    return get_int_env("PROFILE_REQUESTS_PER_USER", 3)


def get_profile_rate_limit_window_seconds() -> int:
    return get_int_env("PROFILE_RATE_LIMIT_WINDOW_SECONDS", 60)


def get_profile_rate_limit_user_requests() -> int:
    return get_int_env("PROFILE_RATE_LIMIT_USER_REQUESTS", 10, minimum=0)


def get_profile_rate_limit_chat_requests() -> int:
    return get_int_env("PROFILE_RATE_LIMIT_CHAT_REQUESTS", 30, minimum=0)


def get_profile_rate_limit_global_requests() -> int:
    return get_int_env("PROFILE_RATE_LIMIT_GLOBAL_REQUESTS", 120, minimum=0)


def get_telegram_history_retention_days() -> int:
    return get_int_env("TELEGRAM_HISTORY_RETENTION_DAYS", 30, minimum=1)


def get_telegram_identity_retention_days() -> int:
    return get_int_env("TELEGRAM_IDENTITY_RETENTION_DAYS", 90, minimum=1)


def get_steam_profile_retention_days() -> int:
    return get_int_env("STEAM_PROFILE_RETENTION_DAYS", 90, minimum=1)


def get_retention_cleanup_interval_seconds() -> int:
    return get_int_env("RETENTION_CLEANUP_INTERVAL_SECONDS", 21600, minimum=60)


def get_privacy_contact() -> str:
    return get_env("PRIVACY_CONTACT", "не указан оператором")


def get_service_notifications_include_personal_data() -> bool:
    return get_bool_env("SERVICE_NOTIFICATIONS_INCLUDE_PERSONAL_DATA", False)


def get_log_personal_data() -> bool:
    return get_bool_env("LOG_PERSONAL_DATA", False)


def get_inline_background_task_max() -> int:
    return get_int_env("INLINE_BACKGROUND_TASK_MAX", 100)


def get_inline_background_tasks_per_user() -> int:
    return get_int_env("INLINE_BACKGROUND_TASKS_PER_USER", 3)


def get_profile_png_cache_ttl() -> int:
    return get_int_env("PROFILE_PNG_CACHE_TTL", 30, minimum=0)


def get_profile_png_cache_max_items() -> int:
    return get_int_env("PROFILE_PNG_CACHE_MAX_ITEMS", 256, minimum=0)


def get_profile_png_cache_max_mb() -> int:
    return get_int_env("PROFILE_PNG_CACHE_MAX_MB", 128, minimum=0)


def get_steam_cache_max_items() -> int:
    return get_int_env("STEAM_CACHE_MAX_ITEMS", 4096, minimum=0)


def get_steam_cache_resolve_ttl() -> int:
    return get_int_env("STEAM_CACHE_RESOLVE_TTL", 3600, minimum=0)


def get_steam_cache_summary_ttl() -> int:
    return get_int_env("STEAM_CACHE_SUMMARY_TTL", 30, minimum=0)


def get_steam_cache_html_ttl() -> int:
    return get_int_env("STEAM_CACHE_HTML_TTL", 300, minimum=0)


def get_steam_cache_recent_ttl() -> int:
    return get_int_env("STEAM_CACHE_RECENT_TTL", 45, minimum=0)


def get_steam_cache_level_ttl() -> int:
    return get_int_env("STEAM_CACHE_LEVEL_TTL", 900, minimum=0)


def get_steam_cache_bans_ttl() -> int:
    return get_int_env("STEAM_CACHE_BANS_TTL", 600, minimum=0)


def get_steam_cache_games_ttl() -> int:
    return get_int_env("STEAM_CACHE_GAMES_TTL", 900, minimum=0)


def get_asset_memory_cache_items() -> int:
    return get_int_env("ASSET_MEMORY_CACHE_ITEMS", 256, minimum=0)


def get_asset_memory_cache_max_mb() -> int:
    return get_int_env("ASSET_MEMORY_CACHE_MAX_MB", 128, minimum=0)


def get_asset_max_urls_per_profile() -> int:
    return get_int_env("ASSET_MAX_URLS_PER_PROFILE", 64)


def get_asset_disk_cache_ttl_seconds() -> int:
    return get_int_env("ASSET_DISK_CACHE_TTL_SECONDS", 604800, minimum=0)


def get_asset_disk_cache_max_mb() -> int:
    return get_int_env("ASSET_DISK_CACHE_MAX_MB", 512, minimum=0)


def get_asset_fetch_concurrency() -> int:
    return get_int_env("ASSET_FETCH_CONCURRENCY", 8)


def get_render_image_cache_items() -> int:
    return get_int_env("RENDER_IMAGE_CACHE_ITEMS", 128, minimum=0)


def get_render_image_cache_max_mb() -> int:
    return get_int_env("RENDER_IMAGE_CACHE_MAX_MB", 256, minimum=0)

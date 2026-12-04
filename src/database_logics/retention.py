import asyncio
import logging

from src.config import (
    get_retention_cleanup_interval_seconds,
    get_steam_profile_retention_days,
    get_telegram_history_retention_days,
    get_telegram_identity_retention_days,
)
from src.database_logics.database import SteamUserRepository, steam_user_repository
from src.steam_logics.metrics import metric_info, metric_warning

logger = logging.getLogger(__name__)


async def run_retention_once(
    repository: SteamUserRepository = steam_user_repository,
) -> dict[str, int]:
    deleted = await repository.cleanup_expired_data(
        history_retention_days=get_telegram_history_retention_days(),
        identity_retention_days=get_telegram_identity_retention_days(),
        steam_profile_retention_days=get_steam_profile_retention_days(),
    )
    metric_info("retention.cleanup", **deleted)
    return deleted


async def retention_cleanup_loop(
    repository: SteamUserRepository = steam_user_repository,
) -> None:
    while True:
        try:
            await run_retention_once(repository)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.exception("Data retention cleanup failed")
            metric_warning("retention.cleanup_failed", error=type(error).__name__)
        await asyncio.sleep(get_retention_cleanup_interval_seconds())

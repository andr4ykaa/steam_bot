import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from src.config import get_steam_api_key, get_telegram_bot_token
from src.database_logics.database import steam_user_repository
from src.database_logics.retention import retention_cleanup_loop
from src.steam_logics.async_profile_service import ProfileGenerationService
from src.steam_logics.http_client import async_close_http_client
from src.telegram_logics.background_tasks import inline_background_tasks
from src.telegram_logics.handlers import setup_handlers
from src.telegram_logics.retry_middleware import RetryRequestMiddleware
from src.telegram_logics.service_notifications import notify_bot_started

ALLOWED_UPDATES = [
    "message",
    "callback_query",
    "inline_query",
    "chosen_inline_result",
    "my_chat_member",
]


async def main() -> None:
    bot_token = get_telegram_bot_token()
    if not bot_token:
        raise RuntimeError("Missing required environment variable: TELEGRAM_BOT_TOKEN")

    session = AiohttpSession()
    session.middleware(RetryRequestMiddleware())
    bot = Bot(
        token=bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = Dispatcher(storage=MemoryStorage())
    profile_service = ProfileGenerationService()
    retention_task = None

    try:
        await steam_user_repository.initialize()
        retention_task = asyncio.create_task(
            retention_cleanup_loop(), name="data-retention-cleanup"
        )
        setup_handlers(dispatcher, profile_service, get_steam_api_key())
        await notify_bot_started(bot)
        await dispatcher.start_polling(bot, allowed_updates=ALLOWED_UPDATES)
    finally:
        if retention_task is not None:
            retention_task.cancel()
            await asyncio.gather(retention_task, return_exceptions=True)
        await inline_background_tasks.close()
        await profile_service.close()
        await steam_user_repository.close()
        await async_close_http_client()
        await bot.session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())

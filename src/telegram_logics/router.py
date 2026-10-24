from aiogram import Dispatcher, Router

from src.steam_logics.async_profile_service import ProfileGenerationService
from src.telegram_logics import callbacks, commands, inline, message_handlers, service_events
from src.telegram_logics.middlewares import TelegramActivityMiddleware, TelegramDependenciesMiddleware


router = Router()
router.include_routers(
    commands.router,
    callbacks.router,
    inline.router,
    message_handlers.router,
    service_events.router,
)


def setup_handlers(dispatcher: Dispatcher, profile_service: ProfileGenerationService, api_key: str) -> None:
    activity = TelegramActivityMiddleware()
    dependencies = TelegramDependenciesMiddleware(profile_service, api_key)
    router.message.middleware(activity)
    router.callback_query.middleware(activity)
    router.inline_query.middleware(activity)
    router.chosen_inline_result.middleware(activity)
    router.message.middleware(dependencies)
    router.callback_query.middleware(dependencies)
    router.inline_query.middleware(dependencies)
    router.chosen_inline_result.middleware(dependencies)
    dispatcher.include_router(router)

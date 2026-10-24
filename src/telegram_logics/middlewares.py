from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Chat, ChosenInlineResult, InlineQuery, Message, TelegramObject, User

from src.database_logics.database import steam_user_repository
from src.steam_logics.async_profile_service import ProfileGenerationService
from src.telegram_logics.service_notifications import notify_new_group, notify_new_user


class TelegramDependenciesMiddleware(BaseMiddleware):
    def __init__(self, profile_service: ProfileGenerationService, api_key: str) -> None:
        self.profile_service = profile_service
        self.api_key = api_key

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        data["profile_service"] = self.profile_service
        data["steam_api_key"] = self.api_key
        return await handler(event, data)


class TelegramActivityMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        bot = data.get("bot")
        user = self._extract_user(event)
        chat = self._extract_chat(event)

        if user:
            is_new_user = await steam_user_repository.upsert_telegram_user(
                telegram_user_id=user.id,
                username=user.username or "",
                first_name=user.first_name or "",
                last_name=user.last_name or "",
                language_code=user.language_code or "",
                is_bot=user.is_bot,
            )
            if is_new_user and bot:
                await notify_new_user(bot, user)

        if chat and chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}:
            is_new_chat = await steam_user_repository.upsert_telegram_chat(
                chat_id=chat.id,
                chat_type=chat.type,
                title=chat.title or "",
                username=chat.username or "",
            )
            if is_new_chat and bot:
                await notify_new_group(bot, chat)

        return await handler(event, data)

    @staticmethod
    def _extract_user(event: TelegramObject) -> User | None:
        if isinstance(event, (Message, CallbackQuery, InlineQuery, ChosenInlineResult)):
            return event.from_user
        return None

    @staticmethod
    def _extract_chat(event: TelegramObject) -> Chat | None:
        if isinstance(event, Message):
            return event.chat
        if isinstance(event, CallbackQuery):
            message = event.message
            return getattr(message, "chat", None) if message else None
        return None

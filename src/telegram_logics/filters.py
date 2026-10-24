from aiogram.enums import ChatType
from aiogram.filters import BaseFilter
from aiogram.types import Message

from src.telegram_logics.utils import (
    clean_inline_profile_input,
    clean_profile_input,
    is_profile_input_candidate,
)


class PrivateOnly(BaseFilter):
    async def __call__(self, message: Message) -> bool:
        return message.chat.type == ChatType.PRIVATE


class GroupCommandOnly(BaseFilter):
    async def __call__(self, message: Message) -> bool:
        if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
            return False
        return bool(message.text)


class SteamInputFilter(BaseFilter):
    async def __call__(self, message: Message) -> bool | dict[str, str]:
        profile_input = clean_profile_input(message.text or "")
        if message.reply_to_message:
            return False
        if message.via_bot:
            return False
        if profile_input.lower().startswith(("steam-карточка:", "собираю steam-карточку:")):
            return False
        if not profile_input or profile_input.startswith("/") or not is_profile_input_candidate(profile_input):
            return False
        return {"profile_input": profile_input}


class InlineStubFilter(BaseFilter):
    async def __call__(self, message: Message) -> bool | dict[str, str]:
        if not message.via_bot or message.via_bot.id != message.bot.id:
            return False
        if message.reply_markup:
            return False

        raw_text = clean_profile_input(message.text or "")
        profile_input = clean_inline_profile_input(raw_text)
        if raw_text == profile_input or not is_profile_input_candidate(profile_input):
            return False
        return {"profile_input": profile_input}

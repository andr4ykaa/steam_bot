from aiogram import F, Router
from aiogram.types import Message

from src.steam_logics.async_profile_service import ProfileGenerationService
from src.steam_logics.metrics import metric_info
from src.telegram_logics.filters import GroupCommandOnly, InlineStubFilter, PrivateOnly, SteamInputFilter
from src.telegram_logics.rendering import render_and_send


router = Router()


@router.message(F.text, InlineStubFilter())
async def handle_inline_stub_message(
    message: Message,
    profile_input: str,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    metric_info(
        "telegram.inline_message_fallback",
        user_id=message.from_user.id,
        chat_id=message.chat.id,
        input=profile_input,
    )
    status = await message.reply("Собираю профиль...")
    await render_and_send(
        message.bot,
        message.chat.id,
        message.from_user.id,
        profile_input,
        source="inline_message_fallback",
        profile_service=profile_service,
        steam_api_key=steam_api_key,
        status_message=status,
    )


@router.message(F.text, PrivateOnly(), SteamInputFilter())
async def handle_text_profile(
    message: Message,
    profile_input: str,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    status = await message.answer("Собираю профиль...")
    await render_and_send(
        message.bot,
        message.chat.id,
        message.from_user.id,
        profile_input,
        source="message",
        profile_service=profile_service,
        steam_api_key=steam_api_key,
        status_message=status,
    )


@router.message(F.text, GroupCommandOnly())
async def ignore_group_text(message: Message) -> None:
    return

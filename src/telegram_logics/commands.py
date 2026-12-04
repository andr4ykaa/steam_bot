from aiogram import Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.filters.command import CommandObject
from aiogram.types import Message

from src.database_logics.database import steam_user_repository
from src.steam_logics.async_profile_service import ProfileGenerationService
from src.telegram_logics.filters import PrivateOnly
from src.telegram_logics.messages import START_TEXT, privacy_text
from src.telegram_logics.rendering import render_and_send, send_recent_profiles
from src.telegram_logics.utils import clean_profile_input

router = Router()


@router.message(CommandStart(), PrivateOnly())
async def handle_start(
    message: Message,
    command: CommandObject,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    if command.args and command.args.startswith("profile_"):
        status = await message.answer("Собираю профиль...")
        await render_and_send(
            message.bot,
            message.chat.id,
            message.from_user.id,
            command.args.removeprefix("profile_"),
            source="start_deeplink",
            profile_service=profile_service,
            steam_api_key=steam_api_key,
            status_message=status,
        )
        return

    await message.answer(START_TEXT)
    await send_recent_profiles(message)


@router.message(Command("profile"))
async def handle_profile_command(
    message: Message,
    command: CommandObject,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    profile_input = clean_profile_input(command.args or "")
    if not profile_input:
        if message.chat.type != ChatType.PRIVATE:
            await message.answer("Напиши так: <code>/profile andr4yka1</code>")
            return
        await send_recent_profiles(message)
        return

    status = await message.answer("Собираю профиль...")
    await render_and_send(
        message.bot,
        message.chat.id,
        message.from_user.id,
        profile_input,
        source="command",
        profile_service=profile_service,
        steam_api_key=steam_api_key,
        status_message=status,
    )


@router.message(Command("recent"), PrivateOnly())
async def handle_recent_command(message: Message) -> None:
    await send_recent_profiles(message)


@router.message(Command("clear", "clear_history"))
async def handle_clear_history_command(message: Message) -> None:
    removed_count = await steam_user_repository.clear_telegram_profile_history(message.from_user.id)
    if removed_count:
        await message.answer(f"Очистил твою историю генераций: {removed_count}.")
        return

    await message.answer("Твоя история генераций уже пустая.")


@router.message(Command("privacy"))
async def handle_privacy_command(message: Message) -> None:
    await message.answer(privacy_text())


@router.message(Command("delete_me", "delete_my_data"), PrivateOnly())
async def handle_delete_me_command(message: Message) -> None:
    removed_count = await steam_user_repository.delete_telegram_account_data(
        message.from_user.id
    )
    await message.answer(
        "Удалил историю и запись твоего Telegram-аккаунта из рабочей базы. "
        f"Удалённых строк: {removed_count}. Новое сообщение создаст запись снова."
    )

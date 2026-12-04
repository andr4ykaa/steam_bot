import html
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Chat, User

from src.config import (
    get_service_notifications_include_personal_data,
    get_telegram_service_chat_id,
)


async def send_service_log(bot: Bot, text: str) -> bool:
    service_chat_id = get_telegram_service_chat_id()
    if service_chat_id is None:
        return False

    try:
        await bot.send_message(service_chat_id, text, disable_notification=True)
        return True
    except TelegramAPIError as error:
        logging.warning("Service Telegram log failed: %s", type(error).__name__)
        return False


async def notify_bot_started(bot: Bot) -> None:
    try:
        me = await bot.get_me()
        bot_name = me.username or me.full_name
    except TelegramAPIError:
        bot_name = "SteamPicBot"

    await send_service_log(
        bot,
        (
            "#BOTSTART\n"
            "Steam profile bot успешно запущен.\n"
            f"Bot: @{html.escape(bot_name)}"
        ),
    )


async def notify_new_user(bot: Bot, user: User) -> None:
    if not get_service_notifications_include_personal_data():
        await send_service_log(bot, "#NEWUSER\nЗарегистрирован новый пользователь.")
        return
    username = f"@{user.username}" if user.username else "-"
    full_name = user.full_name or "-"
    language_code = user.language_code or "-"

    await send_service_log(
        bot,
        (
            "#NEWUSER\n"
            "Новый пользователь был добавлен в БД!\n"
            f"Telegram ID: <code>{user.id}</code>\n"
            f"Name: {html.escape(full_name)}\n"
            f"Username: {html.escape(username)}\n"
            f"Language: {html.escape(language_code)}"
        ),
    )


async def notify_new_group(bot: Bot, chat: Chat) -> None:
    if not get_service_notifications_include_personal_data():
        await send_service_log(bot, "#NEWGROUP\nБот добавлен в новую группу.")
        return
    title = chat.title or chat.full_name or "-"
    username = f"@{chat.username}" if chat.username else "-"

    await send_service_log(
        bot,
        (
            "#NEWGROUP\n"
            "Новая группа была добавлена в БД!\n"
            f"Chat ID: <code>{chat.id}</code>\n"
            f"Type: {html.escape(chat.type)}\n"
            f"Title: {html.escape(title)}\n"
            f"Username: {html.escape(username)}"
        ),
    )


async def notify_profile_generated(
    bot: Bot,
    telegram_user_id: int,
    profile_input: str,
    steam_id: str,
    display_name: str,
    elapsed_seconds: float,
    source: str,
    is_new_profile: bool,
) -> None:
    tag = "#NEWPROFILE" if is_new_profile else "#PROFILEGEN"
    title = "Steam-профиль впервые добавлен в БД!" if is_new_profile else "Steam-профиль повторно сгенерирован."

    if not get_service_notifications_include_personal_data():
        await send_service_log(
            bot,
            (
                f"{tag}\n"
                f"{title}\n"
                f"Source: {html.escape(source or '-')}\n"
                f"Сборка: {elapsed_seconds:.2f} сек."
            ),
        )
        return

    await send_service_log(
        bot,
        (
            f"{tag}\n"
            f"{title}\n"
            f"Telegram ID: <code>{telegram_user_id}</code>\n"
            f"Input: <code>{html.escape(profile_input)}</code>\n"
            f"SteamID: <code>{html.escape(steam_id)}</code>\n"
            f"Profile: {html.escape(display_name or '-')}\n"
            f"Source: {html.escape(source or '-')}\n"
            f"Сборка: {elapsed_seconds:.2f} сек."
        ),
    )


async def notify_profile_generation_failed(
    bot: Bot,
    telegram_user_id: int,
    profile_input: str,
    source: str,
    error: Exception,
) -> None:
    if not get_service_notifications_include_personal_data():
        await send_service_log(
            bot,
            (
                "#PROFILEERROR\n"
                "Генерация Steam-профиля не удалась.\n"
                f"Source: {html.escape(source or '-')}\n"
                f"Error: <code>{html.escape(type(error).__name__)}</code>"
            ),
        )
        return

    await send_service_log(
        bot,
        (
            "#PROFILEERROR\n"
            "Генерация Steam-профиля не удалась.\n"
            f"Telegram ID: <code>{telegram_user_id}</code>\n"
            f"Input: <code>{html.escape(profile_input)}</code>\n"
            f"Source: {html.escape(source or '-')}\n"
            f"Error: <code>{html.escape(type(error).__name__)}</code>\n"
            f"Message: {html.escape(str(error))}"
        ),
    )

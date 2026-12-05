from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from src.telegram_logics.callback_factories import (
    INLINE_GENERATE_ACTION,
    INLINE_WAIT_ACTION,
    INLINE_WAIT_TOKEN,
    InlineGenerateCallback,
    PROFILE_REFRESH_ACTION,
    ProfileCallback,
    RECENT_OPEN_ACTION,
    RecentCallback,
)


def _profile_refresh_data(steam_id: str) -> str:
    return ProfileCallback(action=PROFILE_REFRESH_ACTION, steam_id=steam_id).pack()


def _recent_open_data() -> str:
    return RecentCallback(action=RECENT_OPEN_ACTION).pack()


def _inline_wait_data(token: str) -> str:
    return InlineGenerateCallback(action=INLINE_WAIT_ACTION, token=token).pack()


def _inline_generate_data(token: str) -> str:
    return InlineGenerateCallback(action=INLINE_GENERATE_ACTION, token=token).pack()


def profile_keyboard(steam_id: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="Обновить", callback_data=_profile_refresh_data(steam_id))
    builder.button(text="Последние 5", callback_data=_recent_open_data())
    builder.row(
        InlineKeyboardButton(
            text="Открыть Steam",
            url=f"https://steamcommunity.com/profiles/{steam_id}",
        )
    )
    builder.adjust(2, 1)
    return builder.as_markup()


def inline_generate_keyboard(token: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    # An inline keyboard makes Telegram include inline_message_id in
    # chosen_inline_result. The callback remains a fallback when Telegram does
    # not deliver statistical chosen-result feedback.
    builder.button(text="Собираю…", callback_data=_inline_generate_data(token))
    return builder.as_markup()


def inline_generating_keyboard(token: str = INLINE_WAIT_TOKEN) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="Собираю...", callback_data=_inline_wait_data(token))
    return builder.as_markup()


def open_bot_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    username = (bot_username or "").strip().lstrip("@")
    builder = InlineKeyboardBuilder()
    builder.button(
        text="Открыть ЛС с ботом",
        url=f"https://t.me/{username}?start=inline_error",
    )
    return builder.as_markup()


def recent_profiles_keyboard(rows: list[dict]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for row in rows[:5]:
        steam_id = row.get("steam_id", "")
        display_name = row.get("display_name") or row.get("profile_input") or steam_id
        request_count = row.get("request_count")
        suffix = f" x{request_count}" if request_count and request_count > 1 else ""
        builder.button(
            text=f"{display_name}{suffix}",
            callback_data=_profile_refresh_data(steam_id),
        )

    if rows:
        builder.adjust(1)
    return builder.as_markup()

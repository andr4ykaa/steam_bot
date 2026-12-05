from aiogram import F, Router
from aiogram.types import CallbackQuery

from src.database_logics.database import steam_user_repository
from src.steam_logics.async_profile_service import ProfileGenerationService
from src.telegram_logics.callback_factories import (
    INLINE_GENERATE_ACTION,
    INLINE_WAIT_ACTION,
    InlineGenerateCallback,
    PROFILE_REFRESH_ACTION,
    ProfileCallback,
    RECENT_OPEN_ACTION,
    RecentCallback,
)
from src.telegram_logics.inline import generate_inline_profile
from src.telegram_logics.inline_state import claim_inline_generation, pop_inline_input
from src.telegram_logics.keyboards import recent_profiles_keyboard
from src.telegram_logics.rendering import render_and_send


router = Router()


@router.callback_query(RecentCallback.filter(F.action == RECENT_OPEN_ACTION))
async def handle_recent_callback(callback: CallbackQuery, callback_data: RecentCallback) -> None:
    if not callback.message:
        if not callback.inline_message_id:
            await callback.answer("Открой бота, чтобы посмотреть историю.", show_alert=True)
            return

        rows = await steam_user_repository.fetch_telegram_context_recent_profiles(
            callback.from_user.id,
            callback.chat_instance,
            limit=5,
        )
        if not rows:
            await callback.answer("В этом чате история пока пустая", show_alert=False)
            return

        await callback.bot.edit_message_reply_markup(
            inline_message_id=callback.inline_message_id,
            reply_markup=recent_profiles_keyboard(rows),
        )
        await callback.answer("Показал последние 5")
        return

    rows = await steam_user_repository.fetch_telegram_recent_profiles(callback.from_user.id, limit=5)
    if not rows:
        await callback.answer("История пока пустая", show_alert=False)
        return

    await callback.message.answer("Последние 5 профилей:", reply_markup=recent_profiles_keyboard(rows))
    await callback.answer()


@router.callback_query(InlineGenerateCallback.filter(F.action == INLINE_WAIT_ACTION))
async def handle_inline_generating_callback(callback: CallbackQuery, callback_data: InlineGenerateCallback) -> None:
    await callback.answer("Собираю профиль...")


@router.callback_query(InlineGenerateCallback.filter(F.action == INLINE_GENERATE_ACTION))
async def handle_inline_generate_callback(
    callback: CallbackQuery,
    callback_data: InlineGenerateCallback,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    profile_input = pop_inline_input(callback_data.token)
    if not profile_input:
        await callback.answer("Запрос устарел. Введи ник заново.", show_alert=True)
        return

    if not claim_inline_generation(callback_data.token):
        await callback.answer("Карточка уже собирается.")
        return

    await callback.answer("Генерирую...")
    if callback.inline_message_id:
        await generate_inline_profile(
            bot=callback.bot,
            telegram_user_id=callback.from_user.id,
            profile_input=profile_input,
            inline_message_id=callback.inline_message_id,
            profile_service=profile_service,
            steam_api_key=steam_api_key,
            chat_instance=callback.chat_instance,
        )
        return

    if not callback.message:
        await callback.answer("Не вижу сообщение для ответа.", show_alert=True)
        return

    status = await callback.message.answer("Собираю профиль...")
    await render_and_send(
        callback.bot,
        callback.message.chat.id,
        callback.from_user.id,
        profile_input,
        source="inline_generate_button",
        profile_service=profile_service,
        steam_api_key=steam_api_key,
        status_message=status,
    )


@router.callback_query(ProfileCallback.filter(F.action == PROFILE_REFRESH_ACTION))
async def handle_profile_callback(
    callback: CallbackQuery,
    callback_data: ProfileCallback,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    if not callback.message:
        if not callback.inline_message_id:
            await callback.answer("Открой бота, чтобы обновить профиль.", show_alert=True)
            return

        await callback.answer("Обновляю профиль...")
        await generate_inline_profile(
            bot=callback.bot,
            telegram_user_id=callback.from_user.id,
            profile_input=callback_data.steam_id,
            inline_message_id=callback.inline_message_id,
            profile_service=profile_service,
            steam_api_key=steam_api_key,
            chat_instance=callback.chat_instance,
            force_refresh=True,
        )
        return

    steam_id = callback_data.steam_id
    await callback.answer("Обновляю профиль...")
    status = await callback.message.answer("Собираю профиль...")
    await render_and_send(
        callback.bot,
        callback.message.chat.id,
        callback.from_user.id,
        steam_id,
        source="inline_button",
        profile_service=profile_service,
        force_refresh=True,
        steam_api_key=steam_api_key,
        status_message=status,
    )

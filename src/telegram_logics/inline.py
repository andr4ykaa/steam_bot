import asyncio
import html
import time

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import (
    BufferedInputFile,
    ChosenInlineResult,
    InlineQuery,
    InlineQueryResultArticle,
    InlineQueryResultCachedPhoto,
    InputMediaPhoto,
    InputTextMessageContent,
)

from src.database_logics.database import steam_user_repository
from src.steam_logics.async_profile_service import (
    ProfileAdmissionError,
    ProfileGenerationService,
)
from src.steam_logics.metrics import metric_info, metric_warning
from src.telegram_logics.inline_state import (
    claim_inline_generation,
    get_inline_input,
    is_latest_inline_query,
    mark_latest_inline_query,
    remember_inline_input,
)
from src.telegram_logics.keyboards import (
    inline_generating_keyboard,
    open_bot_keyboard,
    profile_keyboard,
)
from src.telegram_logics.messages import profile_caption
from src.telegram_logics.rendering import admission_error_text
from src.telegram_logics.service_notifications import (
    notify_profile_generated,
    notify_profile_generation_failed,
)
from src.telegram_logics.utils import (
    can_generate_from_inline_query,
    clean_profile_input,
)

router = Router()
_ACTIVE_INLINE_QUERIES: dict[int, asyncio.Task] = {}


@router.inline_query()
async def handle_inline_query(
    inline_query: InlineQuery,
    bot: Bot,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    user_id = inline_query.from_user.id
    current_task = asyncio.current_task()
    previous_task = _ACTIVE_INLINE_QUERIES.get(user_id)
    if (
        previous_task is not None
        and previous_task is not current_task
        and not previous_task.done()
    ):
        previous_task.cancel()
    if current_task is not None:
        _ACTIVE_INLINE_QUERIES[user_id] = current_task

    try:
        await _handle_inline_query(
            inline_query=inline_query,
            bot=bot,
            profile_service=profile_service,
            steam_api_key=steam_api_key,
        )
    except asyncio.CancelledError:
        metric_info("telegram.inline_query_superseded", user_id=user_id)
        try:
            await inline_query.answer([], cache_time=0, is_personal=True)
        except TelegramBadRequest:
            pass
    finally:
        if _ACTIVE_INLINE_QUERIES.get(user_id) is current_task:
            _ACTIVE_INLINE_QUERIES.pop(user_id, None)


async def _handle_inline_query(
    inline_query: InlineQuery,
    bot: Bot,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    query_raw = clean_profile_input(inline_query.query)
    query_text = query_raw.lower()
    mark_latest_inline_query(inline_query.from_user.id, inline_query.id)
    if query_raw and can_generate_from_inline_query(query_raw):
        await asyncio.sleep(1.2)
        if not is_latest_inline_query(inline_query.from_user.id, inline_query.id):
            await inline_query.answer([], cache_time=0, is_personal=True)
            return

    rows = await steam_user_repository.fetch_telegram_recent_profiles(
        inline_query.from_user.id, limit=5
    )
    metric_info(
        "telegram.inline_query",
        user_id=inline_query.from_user.id,
        query=query_text,
        recent_count=len(rows),
    )
    if query_text:
        rows = [
            row
            for row in rows
            if query_text in (row.get("display_name") or "").lower()
            or query_text in (row.get("profile_input") or "").lower()
            or query_text in (row.get("steam_id") or "").lower()
        ]

    results = []
    if query_raw and can_generate_from_inline_query(query_raw):
        results.append(
            await _build_ready_inline_result(
                inline_query=inline_query,
                bot=bot,
                profile_input=query_raw,
                profile_service=profile_service,
                steam_api_key=steam_api_key,
            )
        )

    for row in rows[:5]:
        steam_id = row.get("steam_id", "")
        display_name = row.get("display_name") or row.get("profile_input") or steam_id
        caption = (
            f"<b>{html.escape(display_name)}</b>\nSteamID: <code>{steam_id}</code>"
        )
        result_id = f"recent:{steam_id}"

        if row.get("photo_file_id"):
            results.append(
                InlineQueryResultCachedPhoto(
                    id=result_id,
                    photo_file_id=row["photo_file_id"],
                    title=display_name,
                    description=f"Последний вызов: {row.get('last_requested_at')}",
                    caption=caption,
                    reply_markup=profile_keyboard(steam_id),
                )
            )
        else:
            results.append(
                InlineQueryResultArticle(
                    id=result_id,
                    title=display_name,
                    description=f"SteamID: {steam_id}",
                    input_message_content=InputTextMessageContent(message_text=caption),
                    reply_markup=profile_keyboard(steam_id),
                )
            )

    if not results:
        results.append(
            InlineQueryResultArticle(
                id="empty-history",
                title="История пока пустая",
                description="Начни вводить Steam ник, SteamID или ссылку",
                input_message_content=InputTextMessageContent(
                    message_text="Введи после имени бота Steam ник, SteamID или ссылку на профиль."
                ),
            )
        )

    try:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True,
            switch_pm_text="Собрать профиль",
            switch_pm_parameter="profile",
        )
    except TelegramBadRequest as error:
        metric_warning(
            "telegram.inline_query_answer_failed", error=type(error).__name__
        )


async def _build_ready_inline_result(
    inline_query: InlineQuery,
    bot: Bot,
    profile_input: str,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
):
    started_at = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            profile_service.generate_png_bytes(
                profile_input,
                steam_api_key,
                requester_key=f"user:{inline_query.from_user.id}",
                context_key=f"inline-user:{inline_query.from_user.id}",
            ),
            timeout=8,
        )
        upload_message = await bot.send_photo(
            chat_id=inline_query.from_user.id,
            photo=BufferedInputFile(
                result.png_bytes, filename=f"{result.steam_id}.png"
            ),
            caption="Готовлю inline-карточку...",
            disable_notification=True,
        )
        photo_file_id = (
            upload_message.photo[-1].file_id
            if upload_message and upload_message.photo
            else ""
        )
        if upload_message:
            try:
                await bot.delete_message(
                    inline_query.from_user.id, upload_message.message_id
                )
            except TelegramBadRequest:
                pass
        if not photo_file_id:
            raise RuntimeError("Telegram did not return photo_file_id")

        elapsed = time.perf_counter() - started_at
        await steam_user_repository.upsert_telegram_profile_history(
            telegram_user_id=inline_query.from_user.id,
            steam_id=result.steam_id,
            profile_input=profile_input,
            display_name=result.steam_api.get_personaname(),
            photo_file_id=photo_file_id,
            source="inline_prerender",
        )
        return InlineQueryResultCachedPhoto(
            id=f"ready:{result.steam_id}",
            photo_file_id=photo_file_id,
            title=result.steam_api.get_personaname() or profile_input,
            description="Готовая Steam-карточка",
            caption=profile_caption(result.steam_api, elapsed),
            reply_markup=profile_keyboard(result.steam_id),
        )
    except ProfileAdmissionError as error:
        message = admission_error_text(error)
    except asyncio.TimeoutError:
        message = "Steam долго отвечает. Открой бота и повтори запрос."
    except TelegramForbiddenError:
        message = "Сначала открой личный чат с ботом и отправь /start."
    except Exception as error:
        metric_warning(
            "telegram.inline_prerender_failed",
            input=profile_input,
            error=type(error).__name__,
        )
        await notify_profile_generation_failed(
            bot,
            inline_query.from_user.id,
            profile_input,
            "inline_prerender",
            error,
        )
        message = "Не смог собрать карточку. Открой бота и повтори запрос."

    return InlineQueryResultArticle(
        id="inline-error",
        title="Не удалось собрать карточку",
        description=message,
        input_message_content=InputTextMessageContent(message_text=message),
        reply_markup=await _open_bot_error_keyboard(bot),
    )


@router.chosen_inline_result()
async def handle_chosen_inline_result(
    chosen_result: ChosenInlineResult,
    bot: Bot,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    metric_info(
        "telegram.chosen_inline_result",
        user_id=chosen_result.from_user.id,
        result_id=chosen_result.result_id,
        query=chosen_result.query,
        has_inline_message_id=bool(chosen_result.inline_message_id),
    )
    if chosen_result.result_id.startswith("generate:"):
        if not chosen_result.inline_message_id:
            metric_warning("telegram.chosen_inline_missing_message_id")
            return
        token = chosen_result.result_id.split(":", 1)[1]
        profile_input = get_inline_input(token)
        if not profile_input:
            metric_warning("telegram.chosen_inline_input_expired")
            await bot.edit_message_text(
                inline_message_id=chosen_result.inline_message_id,
                text="Запрос устарел. Введи профиль заново.",
                reply_markup=await _open_bot_error_keyboard(bot),
            )
            return
        if not claim_inline_generation(token):
            return
        await _handle_inline_generate_choice(
            bot=bot,
            telegram_user_id=chosen_result.from_user.id,
            profile_input=profile_input,
            inline_message_id=chosen_result.inline_message_id,
            profile_service=profile_service,
            steam_api_key=steam_api_key,
        )
        return

    if not chosen_result.result_id.startswith("recent:"):
        return

    steam_id = chosen_result.result_id.split(":", 1)[1]
    await steam_user_repository.upsert_telegram_profile_history(
        telegram_user_id=chosen_result.from_user.id,
        steam_id=steam_id,
        profile_input=chosen_result.query,
        source="inline_query",
    )


async def _handle_inline_generate_choice(
    bot: Bot,
    telegram_user_id: int,
    profile_input: str,
    inline_message_id: str,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    try:
        await generate_inline_profile(
            bot=bot,
            telegram_user_id=telegram_user_id,
            profile_input=profile_input,
            inline_message_id=inline_message_id,
            profile_service=profile_service,
            steam_api_key=steam_api_key,
        )
    except Exception as error:
        metric_warning(
            "telegram.inline_generate_task_failed",
            input=profile_input,
            error=type(error).__name__,
        )


async def generate_inline_profile(
    bot: Bot,
    telegram_user_id: int,
    profile_input: str,
    inline_message_id: str | None,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
    chat_instance: str = "",
    force_refresh: bool = False,
) -> None:
    if not inline_message_id:
        metric_warning(
            "telegram.inline_generate_missing_message_id", input=profile_input
        )
        return

    try:
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=f"Собираю Steam-карточку: <code>{html.escape(profile_input)}</code>",
            reply_markup=inline_generating_keyboard(),
        )
    except TelegramBadRequest as error:
        metric_warning(
            "telegram.inline_initial_edit_failed",
            input=profile_input,
            error=type(error).__name__,
        )

    started_at = time.perf_counter()
    try:
        result = await profile_service.generate_png_bytes(
            profile_input,
            steam_api_key,
            force_refresh=force_refresh,
            requester_key=f"user:{telegram_user_id}",
            context_key=(
                f"inline:{chat_instance}"
                if chat_instance
                else f"inline-user:{telegram_user_id}"
            ),
        )
    except ProfileAdmissionError as error:
        metric_warning("telegram.inline_generate_rejected", input=profile_input)
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=admission_error_text(error),
            reply_markup=await _open_bot_error_keyboard(bot),
        )
        return
    except Exception as error:
        metric_warning(
            "telegram.inline_generate_failed",
            input=profile_input,
            error=type(error).__name__,
        )
        await notify_profile_generation_failed(
            bot, telegram_user_id, profile_input, "inline_generate", error
        )
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=f"Не смог собрать профиль: <code>{html.escape(profile_input)}</code>",
            reply_markup=await _open_bot_error_keyboard(bot),
        )
        return

    elapsed = time.perf_counter() - started_at
    upload_message = None
    try:
        upload_message = await bot.send_photo(
            chat_id=telegram_user_id,
            photo=BufferedInputFile(
                result.png_bytes, filename=f"{result.steam_id}.png"
            ),
            caption="Готовлю inline-карточку...",
            disable_notification=True,
        )
    except TelegramForbiddenError:
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=(
                "Telegram не дает загрузить картинку, пока ты не открыл личный чат с ботом.\n"
                "Открой бота и отправь /start, после этого inline будет генерировать карточки на ходу."
            ),
            reply_markup=await _open_bot_error_keyboard(bot),
        )
        return

    photo_file_id = (
        upload_message.photo[-1].file_id
        if upload_message and upload_message.photo
        else ""
    )
    if not photo_file_id:
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text="Telegram не вернул photo_file_id.",
            reply_markup=await _open_bot_error_keyboard(bot),
        )
        return

    try:
        await bot.edit_message_media(
            inline_message_id=inline_message_id,
            media=InputMediaPhoto(
                media=photo_file_id,
                caption=profile_caption(result.steam_api, elapsed),
            ),
            reply_markup=profile_keyboard(result.steam_id),
        )
    except TelegramBadRequest as error:
        metric_warning(
            "telegram.inline_edit_media_failed",
            input=profile_input,
            error=type(error).__name__,
        )
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=f"Карточка готова, но Telegram не дал заменить inline-сообщение: {html.escape(str(error))}",
            reply_markup=await _open_bot_error_keyboard(bot),
        )

    if upload_message:
        try:
            await bot.delete_message(telegram_user_id, upload_message.message_id)
        except TelegramBadRequest:
            pass

    await steam_user_repository.upsert_telegram_profile_history(
        telegram_user_id=telegram_user_id,
        steam_id=result.steam_id,
        profile_input=profile_input,
        display_name=result.steam_api.get_personaname(),
        photo_file_id=photo_file_id,
        source="inline_generate",
    )
    await steam_user_repository.upsert_telegram_context_profile_history(
        telegram_user_id=telegram_user_id,
        chat_instance=chat_instance,
        steam_id=result.steam_id,
        profile_input=profile_input,
        display_name=result.steam_api.get_personaname(),
        photo_file_id=photo_file_id,
        source="inline_generate",
    )
    await notify_profile_generated(
        bot,
        telegram_user_id=telegram_user_id,
        profile_input=profile_input,
        steam_id=result.steam_id,
        display_name=result.steam_api.get_personaname(),
        elapsed_seconds=elapsed,
        source="inline_generate",
        is_new_profile=bool(
            getattr(result.steam_api, "_is_new_database_profile", False)
        ),
    )


async def _open_bot_error_keyboard(bot: Bot):
    try:
        bot_user = await bot.get_me()
    except Exception as error:
        metric_warning(
            "telegram.bot_identity_lookup_failed", error=type(error).__name__
        )
        return None

    if not bot_user.username:
        return None
    return open_bot_keyboard(bot_user.username)

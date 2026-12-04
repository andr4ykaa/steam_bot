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
from src.telegram_logics.background_tasks import inline_background_tasks
from src.telegram_logics.inline_state import remember_inline_input
from src.telegram_logics.keyboards import (
    inline_generate_keyboard,
    inline_generating_keyboard,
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
    clean_inline_profile_input,
    clean_profile_input,
)

router = Router()


@router.inline_query()
async def handle_inline_query(inline_query: InlineQuery) -> None:
    query_raw = clean_profile_input(inline_query.query)
    query_text = query_raw.lower()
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
        token = remember_inline_input(query_raw)
        result_id = f"generate:{token}"
        results.append(
            InlineQueryResultArticle(
                id=result_id,
                title=f"Собрать новую Steam-карточку: {query_raw}",
                description="Всегда запускает новую генерацию",
                input_message_content=InputTextMessageContent(
                    message_text=f"Steam-карточка: <code>{html.escape(query_raw)}</code>",
                ),
                reply_markup=inline_generate_keyboard(token),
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
            cache_time=1,
            is_personal=True,
            switch_pm_text="Собрать профиль",
            switch_pm_parameter="profile",
        )
    except TelegramBadRequest as error:
        metric_warning(
            "telegram.inline_query_answer_failed", error=type(error).__name__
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
        task = inline_background_tasks.create(
            _handle_inline_generate_choice(
                chosen_result, bot, profile_service, steam_api_key
            ),
            name="inline-profile",
            admission_key=str(chosen_result.from_user.id),
        )
        if task is None and chosen_result.inline_message_id:
            await bot.edit_message_text(
                inline_message_id=chosen_result.inline_message_id,
                text="Слишком много одновременных запросов. Попробуй чуть позже.",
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
    chosen_result: ChosenInlineResult,
    bot: Bot,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
) -> None:
    profile_input = clean_inline_profile_input(chosen_result.query)
    if not profile_input:
        return

    try:
        await generate_inline_profile(
            bot=bot,
            telegram_user_id=chosen_result.from_user.id,
            profile_input=profile_input,
            inline_message_id=chosen_result.inline_message_id,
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
        if inline_message_id:
            await bot.edit_message_text(
                inline_message_id=inline_message_id,
                text=f"Не смог собрать профиль: <code>{html.escape(profile_input)}</code>",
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
        if inline_message_id:
            await bot.edit_message_text(
                inline_message_id=inline_message_id,
                text=(
                    "Telegram не дает загрузить картинку, пока ты не открыл личный чат с ботом.\n"
                    "Открой бота и отправь /start, после этого inline будет генерировать карточки на ходу."
                ),
            )
        return

    photo_file_id = (
        upload_message.photo[-1].file_id
        if upload_message and upload_message.photo
        else ""
    )
    if not photo_file_id:
        if inline_message_id:
            await bot.edit_message_text(
                inline_message_id=inline_message_id,
                text="Telegram не вернул photo_file_id.",
            )
        return

    if inline_message_id:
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

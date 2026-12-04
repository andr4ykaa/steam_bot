import asyncio
import html
import time

from aiogram import Bot
from aiogram.types import BufferedInputFile, Message

from src.database_logics.database import steam_user_repository
from src.steam_logics.async_profile_service import (
    ProfileAdmissionError,
    ProfileGenerationService,
)
from src.steam_logics.metrics import metric_warning
from src.telegram_logics.keyboards import profile_keyboard, recent_profiles_keyboard
from src.telegram_logics.messages import profile_caption
from src.telegram_logics.service_notifications import (
    notify_profile_generated,
    notify_profile_generation_failed,
)
from src.telegram_logics.utils import clean_profile_input


async def send_recent_profiles(message: Message) -> None:
    rows = await steam_user_repository.fetch_telegram_recent_profiles(
        message.from_user.id, limit=5
    )
    if not rows:
        await message.answer(
            "Пока нет последних профилей. Пришли ник или SteamID, и я запомню его здесь."
        )
        return

    await message.answer(
        "Последние 5 профилей:", reply_markup=recent_profiles_keyboard(rows)
    )


def admission_error_text(error: ProfileAdmissionError) -> str:
    if error.reason.startswith("rate_limit_"):
        return (
            "Слишком много запросов. "
            f"Повтори примерно через {error.retry_after_seconds} сек."
        )
    return "Слишком много одновременных запросов. Дождись завершения текущих карточек."


async def render_and_send(
    bot: Bot,
    chat_id: int,
    telegram_user_id: int,
    user_input: str,
    source: str,
    profile_service: ProfileGenerationService,
    steam_api_key: str,
    status_message: Message | None = None,
    force_refresh: bool = False,
) -> None:
    profile_input = clean_profile_input(user_input)
    if not profile_input:
        if status_message:
            await status_message.edit_text("Пришли ник, SteamID или ссылку на профиль.")
        else:
            await bot.send_message(
                chat_id, "Пришли ник, SteamID или ссылку на профиль."
            )
        return

    started_at = time.perf_counter()
    try:
        result = await profile_service.generate_png_bytes(
            profile_input,
            steam_api_key,
            force_refresh=force_refresh,
            requester_key=f"user:{telegram_user_id}",
            context_key=f"chat:{chat_id}",
        )
    except ProfileAdmissionError as error:
        text = admission_error_text(error)
        if status_message:
            await status_message.edit_text(text)
        else:
            await bot.send_message(chat_id, text)
        return
    except asyncio.TimeoutError:
        await notify_profile_generation_failed(
            bot, telegram_user_id, profile_input, source, asyncio.TimeoutError()
        )
        text = "Steam долго отвечает. Попробуй еще раз чуть позже."
        if status_message:
            await status_message.edit_text(text)
        else:
            await bot.send_message(chat_id, text)
        return
    except ValueError as error:
        await notify_profile_generation_failed(
            bot, telegram_user_id, profile_input, source, error
        )
        text = f"Не нашел профиль: <code>{html.escape(profile_input)}</code>\n{html.escape(str(error))}"
        if status_message:
            await status_message.edit_text(text)
        else:
            await bot.send_message(chat_id, text)
        return
    except Exception as error:
        metric_warning(
            "telegram.render_failed", input=profile_input, error=type(error).__name__
        )
        await notify_profile_generation_failed(
            bot, telegram_user_id, profile_input, source, error
        )
        text = "Не смог собрать профиль. Ошибку залогировал, будем чинить."
        if status_message:
            await status_message.edit_text(text)
        else:
            await bot.send_message(chat_id, text)
        return

    elapsed = time.perf_counter() - started_at
    photo = BufferedInputFile(result.png_bytes, filename=f"{result.steam_id}.png")
    sent_message = await bot.send_photo(
        chat_id=chat_id,
        photo=photo,
        caption=profile_caption(result.steam_api, elapsed),
        reply_markup=profile_keyboard(result.steam_id),
    )

    photo_file_id = sent_message.photo[-1].file_id if sent_message.photo else ""
    await steam_user_repository.upsert_telegram_profile_history(
        telegram_user_id=telegram_user_id,
        steam_id=result.steam_id,
        profile_input=profile_input,
        display_name=result.steam_api.get_personaname(),
        photo_file_id=photo_file_id,
        source=source,
    )
    await notify_profile_generated(
        bot,
        telegram_user_id=telegram_user_id,
        profile_input=profile_input,
        steam_id=result.steam_id,
        display_name=result.steam_api.get_personaname(),
        elapsed_seconds=elapsed,
        source=source,
        is_new_profile=bool(
            getattr(result.steam_api, "_is_new_database_profile", False)
        ),
    )

    if status_message:
        try:
            await status_message.delete()
        except Exception:
            pass

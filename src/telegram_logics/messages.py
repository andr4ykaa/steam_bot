import html

from src.config import (
    get_privacy_contact,
    get_service_notifications_include_personal_data,
    get_steam_profile_retention_days,
    get_telegram_history_retention_days,
    get_telegram_identity_retention_days,
)
from src.steam_logics.formatters import sanitize_display_text
from src.steam_logics.models import SteamProfileData

START_TEXT = (
    "Пришли Steam ник, SteamID или ссылку на профиль.\n\n"
    "Например:\n"
    "<code>andr4yka1</code>\n"
    "<code>/profile andr4yka1</code>\n\n"
    "<code>/recent</code> - последние 5 профилей\n"
    "<code>/clear</code> - очистить историю\n"
    "<code>/privacy</code> - какие данные хранит бот\n"
    "<code>/delete_me</code> - удалить данные аккаунта"
)


def privacy_text() -> str:
    service_metadata = (
        "может включать идентификатор и запрос"
        if get_service_notifications_include_personal_data()
        else "не включает идентификаторы, имена и текст запросов"
    )
    return (
        "<b>Конфиденциальность</b>\n\n"
        "Бот хранит Telegram ID, публичные имя/username и язык, метаданные "
        "групп, запросы Steam-профилей, Telegram file_id карточек, счётчики и "
        "публичный снимок данных Steam. Это нужно для истории, inline-режима, "
        "защиты от злоупотреблений и диагностики.\n\n"
        f"История удаляется через {get_telegram_history_retention_days()} дн.; "
        "неактивные Telegram-пользователи и чаты — через "
        f"{get_telegram_identity_retention_days()} дн.; неиспользуемые снимки "
        f"Steam — через {get_steam_profile_retention_days()} дн.\n\n"
        f"Служебная Telegram-телеметрия {service_metadata}. "
        "Срок хранения инфраструктурных логов и резервных копий определяет "
        "оператор экземпляра.\n\n"
        "Команды: /clear удаляет историю; /delete_me удаляет историю и запись "
        "Telegram-аккаунта. Новое обращение к боту создаст минимальную запись снова.\n\n"
        f"Контакт оператора: {html.escape(get_privacy_contact())}"
    )


def profile_caption(steam_api: SteamProfileData, elapsed_seconds: float) -> str:
    ban_status = steam_api.get_ban_status()
    if ban_status is None:
        bans_text = "неизвестно"
    else:
        has_bans = (
            ban_status.vac_bans
            or ban_status.game_bans
            or ban_status.community_banned
            or ban_status.economy_ban != "none"
        )
        bans_text = "есть" if has_bans else "нет"

    return (
        f"<b>{html.escape(sanitize_display_text(steam_api.get_personaname()))}</b>\n"
        f"Уровень: {steam_api.get_level()} | Игры: {steam_api.get_games_count()} | Баны: {bans_text}\n"
        f"Сборка: {elapsed_seconds:.2f} сек."
    )

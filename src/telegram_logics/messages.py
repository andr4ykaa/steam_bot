import html

from src.steam_logics.formatters import sanitize_display_text
from src.steam_logics.models import SteamProfileData


START_TEXT = (
    "Пришли Steam ник, SteamID или ссылку на профиль.\n\n"
    "Например:\n"
    "<code>andr4yka1</code>\n"
    "<code>/profile andr4yka1</code>\n\n"
    "<code>/recent</code> - последние 5 профилей\n"
    "<code>/clear</code> - очистить историю"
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

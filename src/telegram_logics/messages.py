import html

from src.steam_logics.api import SteamAPI


START_TEXT = (
    "Пришли Steam ник, SteamID или ссылку на профиль.\n\n"
    "Например:\n"
    "<code>andr4yka1</code>\n"
    "<code>/profile andr4yka1</code>\n\n"
    "<code>/recent</code> - последние 5 профилей\n"
    "<code>/clear</code> - очистить историю"
)


def profile_caption(steam_api: SteamAPI, elapsed_seconds: float) -> str:
    ban_status = steam_api.get_ban_status()
    vac_bans = int(ban_status.get("vac_bans", 0) or 0)
    game_bans = int(ban_status.get("game_bans", 0) or 0)
    community_banned = bool(ban_status.get("community_banned", False))
    economy_ban = ban_status.get("economy_ban", "none")
    has_bans = vac_bans or game_bans or community_banned or economy_ban != "none"
    bans_text = "есть" if has_bans else "нет"

    return (
        f"<b>{html.escape(steam_api.get_personaname())}</b>\n"
        f"Уровень: {steam_api.get_level()} | Игры: {steam_api.get_games_count()} | Баны: {bans_text}\n"
        f"Сборка: {elapsed_seconds:.2f} сек."
    )

import logging

from src.steam_logics.api import API_KEY, STEAM_ID, SteamAPI, resolve_steam_id
from src.steam_logics.models import RecentGame, format_hours
from src.steam_logics.profile_service import create_steam_api, generate_profile_image
from src.steam_logics.renderer import ProfileRenderer


logging.basicConfig(level=logging.INFO)

__all__ = [
    "API_KEY",
    "STEAM_ID",
    "RecentGame",
    "SteamAPI",
    "ProfileRenderer",
    "create_steam_api",
    "format_hours",
    "generate_profile_image",
    "resolve_steam_id",
]


if __name__ == "__main__":
    try:
        _, _, profile_image = generate_profile_image(STEAM_ID, API_KEY)
        profile_image.show()
    except Exception as e:
        logging.error(f"Critical error: {e}")

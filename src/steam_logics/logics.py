import logging

from src.steam_logics.api import API_KEY, STEAM_ID, SteamAPI, resolve_steam_id
from src.steam_logics.async_profile_service import (
    AsyncProfileRenderer,
    AsyncProfileResult,
    generate_profile_png_bytes_async,
    get_default_async_renderer,
)
from src.steam_logics.models import RecentGame, format_hours
from src.steam_logics.profile_service import (
    cleanup_generated_images,
    create_steam_api,
    generate_profile_image,
    generate_profile_png_bytes,
    image_to_png_bytes,
    save_profile_image,
)
from src.steam_logics.renderer import ProfileRenderer


logging.basicConfig(level=logging.INFO)

__all__ = [
    "API_KEY",
    "AsyncProfileRenderer",
    "AsyncProfileResult",
    "STEAM_ID",
    "RecentGame",
    "SteamAPI",
    "ProfileRenderer",
    "create_steam_api",
    "cleanup_generated_images",
    "format_hours",
    "generate_profile_image",
    "generate_profile_png_bytes_async",
    "generate_profile_png_bytes",
    "get_default_async_renderer",
    "image_to_png_bytes",
    "resolve_steam_id",
    "save_profile_image",
]


if __name__ == "__main__":
    try:
        _, _, profile_image = generate_profile_image(STEAM_ID, API_KEY)
        profile_image.show()
    except Exception as e:
        logging.error(f"Critical error: {e}")

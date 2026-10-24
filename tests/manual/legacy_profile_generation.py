import logging

from src.config import get_default_steam_profile, get_steam_api_key
from src.steam_logics.api import SteamAPI, resolve_steam_id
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


logger = logging.getLogger(__name__)


def __getattr__(name: str):
    if name == "API_KEY":
        return get_steam_api_key()
    if name == "STEAM_ID":
        return get_default_steam_profile()
    raise AttributeError(name)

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
        _, _, profile_image = generate_profile_image()
        profile_image.show()
    except Exception as e:
        logger.error("Critical error: %s", e)

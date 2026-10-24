import time
from io import BytesIO
from pathlib import Path

from PIL import Image

from src.config import get_default_steam_profile, get_steam_api_key
from src.steam_logics.api import SteamAPI, resolve_steam_id
from src.steam_logics.metrics import timer
from src.steam_logics.models import SteamProfileData
from src.steam_logics.renderer import ProfileRenderer

DEFAULT_GENERATED_DIR = Path("src/generated")


def _resolve_default_inputs(user_input: str | None, api_key: str | None) -> tuple[str, str]:
    return user_input or get_default_steam_profile(), api_key or get_steam_api_key()


def create_steam_api(user_input: str | None = None, api_key: str | None = None) -> SteamAPI:
    user_input, api_key = _resolve_default_inputs(user_input, api_key)
    with timer("resolve.sync", input=user_input):
        steam_id = resolve_steam_id(api_key, user_input)
    return SteamAPI(api_key, steam_id)


def generate_profile_image(user_input: str | None = None, api_key: str | None = None) -> tuple[str, SteamAPI, Image.Image]:
    steam_api = create_steam_api(user_input, api_key)
    if not steam_api.has_profile_identity():
        raise ValueError(f"Steam profile '{steam_api.steam_id}' was not found or returned no public identity")
    profile = SteamProfileData.from_source(steam_api)
    with timer("render.sync", steam_id=steam_api.steam_id):
        image = ProfileRenderer(profile).generate_profile()
    return steam_api.steam_id, steam_api, image


def image_to_png_bytes(image: Image.Image) -> bytes:
    output = BytesIO()
    with timer("render.png_encode"):
        image.save(output, format="PNG", optimize=True, compress_level=6)
    return output.getvalue()


def generate_profile_png_bytes(user_input: str | None = None, api_key: str | None = None) -> tuple[str, SteamAPI, bytes]:
    steam_id, steam_api, image = generate_profile_image(user_input, api_key)
    return steam_id, steam_api, image_to_png_bytes(image)


def save_profile_image(image: Image.Image, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with timer("save.image", path=output_path):
        image.save(output_path, format="PNG", optimize=True, compress_level=6)
    return output_path


def cleanup_generated_images(
    directory: Path = DEFAULT_GENERATED_DIR,
    max_age_hours: int = 24,
    max_total_mb: int = 500,
) -> int:
    if not directory.exists():
        return 0

    now = time.time()
    max_age_seconds = max_age_hours * 60 * 60
    png_files = sorted(
        (path for path in directory.glob("*.png") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
    )

    removed = 0
    for path in list(png_files):
        try:
            if now - path.stat().st_mtime > max_age_seconds:
                path.unlink()
                png_files.remove(path)
                removed += 1
        except OSError:
            continue

    max_total_bytes = max_total_mb * 1024 * 1024
    total_size = sum(path.stat().st_size for path in png_files if path.exists())
    for path in png_files:
        if total_size <= max_total_bytes:
            break
        try:
            file_size = path.stat().st_size
            path.unlink()
            total_size -= file_size
            removed += 1
        except OSError:
            continue

    return removed

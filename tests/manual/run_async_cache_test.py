import asyncio
from pathlib import Path
import sys
import time


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_default_steam_profile, get_steam_api_key
from src.database_logics.database import steam_user_repository
from src.steam_logics.async_profile_service import AsyncProfileRenderer
from src.steam_logics.asset_cache import asset_cache
from src.steam_logics.cache import steam_data_cache
from src.steam_logics.http_client import async_close_http_client
from src.steam_logics.metrics import timer
from src.steam_logics.renderer import get_renderer_cache_snapshot


USER_INPUT = sys.argv[1] if len(sys.argv) > 1 else get_default_steam_profile()
OUTPUT_DIR = PROJECT_ROOT / "src" / "generated"


def make_output_path(user_input: str) -> Path:
    safe_name = "".join(char if char.isalnum() else "_" for char in user_input.strip())
    safe_name = safe_name.strip("_") or "steam_profile"
    return OUTPUT_DIR / f"{safe_name}_async_cache.png"


async def render_once(renderer: AsyncProfileRenderer, api_key: str):
    started_at = time.perf_counter()
    result = await renderer.generate_png_bytes(USER_INPUT, api_key)
    elapsed = time.perf_counter() - started_at
    return result, elapsed


async def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    await steam_data_cache.clear()
    await asset_cache.clear_memory()
    asset_cache.reset_stats()

    api_key = get_steam_api_key()
    renderer = AsyncProfileRenderer(concurrency=2, timeout_seconds=60)

    first_result, first_elapsed = await render_once(renderer, api_key)
    first_stats = await steam_data_cache.snapshot()
    first_asset_stats = await asset_cache.snapshot()
    first_png_stats = await renderer.png_cache_snapshot()
    first_renderer_stats = get_renderer_cache_snapshot()

    second_result, second_elapsed = await render_once(renderer, api_key)
    second_stats = await steam_data_cache.snapshot()
    second_asset_stats = await asset_cache.snapshot()
    second_png_stats = await renderer.png_cache_snapshot()
    second_renderer_stats = get_renderer_cache_snapshot()
    queue_stats = await renderer.queue_snapshot()

    output_path = make_output_path(USER_INPUT)
    with timer("save.bytes", path=output_path):
        output_path.write_bytes(second_result.png_bytes)

    print(f"input: {USER_INPUT}")
    print(f"steam_id: {second_result.steam_id}")
    print(f"profile: {second_result.steam_api.get_personaname()}")
    print(f"first_elapsed: {first_elapsed:.2f} sec")
    print(f"second_elapsed: {second_elapsed:.2f} sec")
    print(f"first_cache: {first_stats}")
    print(f"second_cache: {second_stats}")
    print(f"first_assets: {first_asset_stats}")
    print(f"second_assets: {second_asset_stats}")
    print(f"first_png_cache: {first_png_stats}")
    print(f"second_png_cache: {second_png_stats}")
    print(f"first_renderer_cache: {first_renderer_stats}")
    print(f"second_renderer_cache: {second_renderer_stats}")
    print(f"queue: {queue_stats}")
    print(f"png_bytes: {len(second_result.png_bytes)}")
    print(f"saved: {output_path.resolve()}")

    await renderer.close()
    await steam_user_repository.close()
    await async_close_http_client()


if __name__ == "__main__":
    asyncio.run(main())

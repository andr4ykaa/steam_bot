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


USER_INPUT = sys.argv[1] if len(sys.argv) > 1 else get_default_steam_profile()
REQUESTS = int(sys.argv[2]) if len(sys.argv) > 2 else 10
OUTPUT_DIR = PROJECT_ROOT / "src" / "generated"


def make_output_path(user_input: str) -> Path:
    safe_name = "".join(char if char.isalnum() else "_" for char in user_input.strip())
    safe_name = safe_name.strip("_") or "steam_profile"
    return OUTPUT_DIR / f"{safe_name}_single_flight.png"


async def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    await steam_data_cache.clear()
    await asset_cache.clear_memory()
    asset_cache.reset_stats()

    api_key = get_steam_api_key()
    renderer = AsyncProfileRenderer(concurrency=REQUESTS, timeout_seconds=90)

    started_at = time.perf_counter()
    results = await asyncio.gather(*(renderer.generate_png_bytes(USER_INPUT, api_key) for _ in range(REQUESTS)))
    elapsed = time.perf_counter() - started_at

    output_path = make_output_path(USER_INPUT)
    with timer("save.bytes", path=output_path):
        output_path.write_bytes(results[0].png_bytes)

    singleflight_stats = await renderer.singleflight_snapshot()
    data_cache_stats = await steam_data_cache.snapshot()
    asset_stats = await asset_cache.snapshot()
    png_stats = await renderer.png_cache_snapshot()
    queue_stats = await renderer.queue_snapshot()

    result_ids = {id(result) for result in results}
    png_sizes = {len(result.png_bytes) for result in results}

    print(f"input: {USER_INPUT}")
    print(f"requests: {REQUESTS}")
    print(f"steam_id: {results[0].steam_id}")
    print(f"profile: {results[0].steam_api.get_personaname()}")
    print(f"elapsed: {elapsed:.2f} sec")
    print(f"singleflight: {singleflight_stats}")
    print(f"unique_result_objects: {len(result_ids)}")
    print(f"png_sizes: {sorted(png_sizes)}")
    print(f"data_cache: {data_cache_stats}")
    print(f"asset_cache: {asset_stats}")
    print(f"png_cache: {png_stats}")
    print(f"queue: {queue_stats}")
    print(f"saved: {output_path.resolve()}")

    await renderer.close()
    await steam_user_repository.close()
    await async_close_http_client()


if __name__ == "__main__":
    asyncio.run(main())

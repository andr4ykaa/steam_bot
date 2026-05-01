import asyncio
from dataclasses import dataclass

from src.config import get_profile_png_cache_ttl, get_profile_render_concurrency, get_profile_render_timeout_seconds
from src.steam_logics.api import API_KEY, STEAM_ID, SteamAPI
from src.steam_logics.async_api import create_async_steam_api, extract_asset_urls
from src.steam_logics.asset_cache import asset_cache
from src.steam_logics.cache import AsyncTTLCache
from src.steam_logics.profile_service import image_to_png_bytes
from src.steam_logics.renderer import ProfileRenderer


@dataclass
class AsyncProfileResult:
    steam_id: str
    steam_api: SteamAPI
    png_bytes: bytes


class AsyncProfileRenderer:
    def __init__(self, concurrency: int | None = None, timeout_seconds: int | None = None):
        self.concurrency = concurrency or get_profile_render_concurrency()
        self.timeout_seconds = timeout_seconds or get_profile_render_timeout_seconds()
        self.png_cache_ttl = get_profile_png_cache_ttl()
        self._semaphore = asyncio.Semaphore(self.concurrency)
        self._png_cache = AsyncTTLCache()

    async def generate_png_bytes(self, user_input: str = STEAM_ID, api_key: str = API_KEY) -> AsyncProfileResult:
        async with self._semaphore:
            result = await asyncio.wait_for(
                self._generate_png_bytes(user_input, api_key),
                timeout=self.timeout_seconds,
            )
            return result

    async def _generate_png_bytes(self, user_input: str, api_key: str) -> AsyncProfileResult:
        steam_api = await create_async_steam_api(api_key, user_input)
        cache_key = f"profile_png:{steam_api.steam_id}"

        async def render() -> AsyncProfileResult:
            png_bytes = await self._render_png_bytes(steam_api)
            return AsyncProfileResult(steam_id=steam_api.steam_id, steam_api=steam_api, png_bytes=png_bytes)

        return await self._png_cache.get_or_set(cache_key, self.png_cache_ttl, render)

    async def _render_png_bytes(self, steam_api: SteamAPI) -> bytes:
        asset_bytes = await self._prefetch_assets(steam_api)

        def bytes_loader(url: str) -> bytes:
            return asset_bytes.get(url, b"")

        image = await asyncio.to_thread(ProfileRenderer(steam_api, bytes_loader=bytes_loader).generate_profile)
        return await asyncio.to_thread(image_to_png_bytes, image)

    async def _prefetch_assets(self, steam_api: SteamAPI) -> dict[str, bytes]:
        urls = extract_asset_urls(steam_api)
        if not urls:
            return {}

        return await asset_cache.get_many(urls)

    async def png_cache_snapshot(self) -> dict:
        return await self._png_cache.snapshot()

    async def clear_png_cache(self) -> None:
        await self._png_cache.clear()


_default_renderer: AsyncProfileRenderer | None = None


def get_default_async_renderer() -> AsyncProfileRenderer:
    global _default_renderer
    if _default_renderer is None:
        _default_renderer = AsyncProfileRenderer()
    return _default_renderer


async def generate_profile_png_bytes_async(
    user_input: str = STEAM_ID,
    api_key: str = API_KEY,
) -> tuple[str, SteamAPI, bytes]:
    result = await get_default_async_renderer().generate_png_bytes(user_input, api_key)
    return result.steam_id, result.steam_api, result.png_bytes

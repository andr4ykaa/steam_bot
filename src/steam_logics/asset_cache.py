import asyncio
import hashlib
import re
import time
import urllib.parse
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from src.config import (
    PROJECT_ROOT,
    get_asset_disk_cache_max_mb,
    get_asset_disk_cache_ttl_seconds,
    get_asset_fetch_concurrency,
    get_asset_max_urls_per_profile,
    get_asset_memory_cache_items,
    get_asset_memory_cache_max_mb,
)
from src.steam_logics.http_client import async_get_bytes
from src.steam_logics.url_safety import is_allowed_asset_url


ASSET_CACHE_DIR = PROJECT_ROOT / ".cache" / "assets"


@dataclass
class AssetCacheStats:
    memory_hits: int = 0
    disk_hits: int = 0
    network_fetches: int = 0
    misses: int = 0
    writes: int = 0
    negative_hits: int = 0


class AsyncAssetCache:
    NEGATIVE_TTL_SECONDS = 10 * 60
    NEGATIVE_MAX_ITEMS = 4096

    def __init__(self):
        self._memory: OrderedDict[str, bytes] = OrderedDict()
        self._memory_bytes = 0
        self._negative: OrderedDict[str, float] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}
        self._lock = asyncio.Lock()
        self._fetch_semaphore = asyncio.Semaphore(get_asset_fetch_concurrency())
        self.stats = AssetCacheStats()

    async def get_many(self, urls: list[str]) -> dict[str, bytes]:
        unique_urls = list(dict.fromkeys(url for url in urls if url))[
            : get_asset_max_urls_per_profile()
        ]
        if not unique_urls:
            return {}

        contents = await asyncio.gather(*(self.get(url) for url in unique_urls))
        return {url: content for url, content in zip(unique_urls, contents) if content}

    async def get(self, url: str) -> bytes:
        if not url:
            return b""
        if not self._is_allowed_asset_url(url):
            return b""

        cached = await self._get_memory(url)
        if cached is not None:
            self.stats.memory_hits += 1
            return cached
        if await self._is_negative(url):
            self.stats.negative_hits += 1
            return b""

        lock = await self._get_key_lock(url)
        try:
            async with lock:
                cached = await self._get_memory(url)
                if cached is not None:
                    self.stats.memory_hits += 1
                    return cached
                if await self._is_negative(url):
                    self.stats.negative_hits += 1
                    return b""

                disk_bytes = await asyncio.to_thread(self._read_disk, url)
                if disk_bytes:
                    self.stats.disk_hits += 1
                    await self._set_memory(url, disk_bytes)
                    return disk_bytes

                self.stats.misses += 1
                async with self._fetch_semaphore:
                    content = await self._fetch_with_fallbacks(url)

                if not content:
                    await self._set_negative(url)
                    return b""

                self.stats.network_fetches += 1
                await self._set_memory(url, content)
                if await asyncio.to_thread(self._write_disk, url, content):
                    self.stats.writes += 1
                return content
        finally:
            await self._forget_key_lock(url, lock)

    async def _fetch_with_fallbacks(self, url: str) -> bytes:
        for candidate_url in self._asset_url_candidates(url):
            content = await async_get_bytes(
                candidate_url,
                url_validator=is_allowed_asset_url,
                log_errors=False,
            )
            if content:
                return content
        return b""

    @staticmethod
    def _asset_url_candidates(url: str) -> list[str]:
        candidates = [url]
        appid_match = re.search(r"/steam/apps/(\d+)/header\.jpg", url)
        if appid_match:
            appid = appid_match.group(1)
            candidates.extend(
                [
                    f"https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/{appid}/header.jpg",
                    f"https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/{appid}/capsule_231x87.jpg",
                    f"https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/{appid}/capsule_184x69.jpg",
                ]
            )

        return list(dict.fromkeys(candidates))

    async def _get_memory(self, url: str) -> bytes | None:
        async with self._lock:
            content = self._memory.get(url)
            if content is None:
                return None

            self._memory.move_to_end(url)
            return content

    async def _set_memory(self, url: str, content: bytes) -> None:
        max_items = get_asset_memory_cache_items()
        max_bytes = get_asset_memory_cache_max_mb() * 1024 * 1024
        if max_items <= 0 or max_bytes <= 0 or len(content) > max_bytes:
            return

        async with self._lock:
            previous = self._memory.get(url)
            if previous is not None:
                self._memory_bytes -= len(previous)
            self._memory[url] = content
            self._memory_bytes += len(content)
            self._memory.move_to_end(url)
            while len(self._memory) > max_items or self._memory_bytes > max_bytes:
                _, evicted = self._memory.popitem(last=False)
                self._memory_bytes -= len(evicted)

    async def _is_negative(self, url: str) -> bool:
        now = time.monotonic()
        async with self._lock:
            expires_at = self._negative.get(url)
            if expires_at is None:
                return False
            if expires_at <= now:
                self._negative.pop(url, None)
                return False
            self._negative.move_to_end(url)
            return True

    async def _set_negative(self, url: str) -> None:
        async with self._lock:
            self._negative[url] = time.monotonic() + self.NEGATIVE_TTL_SECONDS
            self._negative.move_to_end(url)
            while len(self._negative) > self.NEGATIVE_MAX_ITEMS:
                self._negative.popitem(last=False)

    async def _get_key_lock(self, url: str) -> asyncio.Lock:
        async with self._lock:
            lock = self._locks.get(url)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[url] = lock
            return lock

    async def _forget_key_lock(self, url: str, lock: asyncio.Lock) -> None:
        async with self._lock:
            waiters = getattr(lock, "_waiters", None)
            if self._locks.get(url) is lock and not lock.locked() and not waiters:
                self._locks.pop(url, None)

    @staticmethod
    def _is_allowed_asset_url(url: str) -> bool:
        return is_allowed_asset_url(url)

    def _read_disk(self, url: str) -> bytes:
        ttl_seconds = get_asset_disk_cache_ttl_seconds()
        if ttl_seconds <= 0:
            return b""

        path = self._cache_path(url)
        if not path.exists():
            return b""

        try:
            if time.time() - path.stat().st_mtime > ttl_seconds:
                path.unlink()
                return b""
            return path.read_bytes()
        except OSError:
            return b""

    def _write_disk(self, url: str, content: bytes) -> bool:
        if get_asset_disk_cache_ttl_seconds() <= 0:
            return False

        try:
            ASSET_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            self._cache_path(url).write_bytes(content)
            self._cleanup_disk()
            return True
        except OSError:
            return False

    def _cleanup_disk(self) -> None:
        max_mb = get_asset_disk_cache_max_mb()
        if max_mb <= 0 or not ASSET_CACHE_DIR.exists():
            return

        files = sorted(
            (path for path in ASSET_CACHE_DIR.iterdir() if path.is_file()),
            key=lambda path: path.stat().st_mtime,
        )
        max_bytes = max_mb * 1024 * 1024
        total_size = sum(path.stat().st_size for path in files)

        for path in files:
            if total_size <= max_bytes:
                break
            try:
                file_size = path.stat().st_size
                path.unlink()
                total_size -= file_size
            except OSError:
                continue

    def _cache_path(self, url: str) -> Path:
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
        extension = self._extension_from_url(url)
        return ASSET_CACHE_DIR / f"{digest}{extension}"

    @staticmethod
    def _extension_from_url(url: str) -> str:
        path = urllib.parse.urlparse(url).path
        suffix = Path(path).suffix.lower()
        if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
            return suffix
        return ".bin"

    async def clear_memory(self) -> None:
        async with self._lock:
            self._memory.clear()
            self._memory_bytes = 0
            self._negative.clear()
            self._locks.clear()

    def reset_stats(self) -> None:
        self.stats = AssetCacheStats()

    async def snapshot(self) -> dict:
        async with self._lock:
            memory_items = len(self._memory)
            memory_bytes = self._memory_bytes
            negative_items = len(self._negative)

        disk_items = 0
        disk_bytes = 0
        if ASSET_CACHE_DIR.exists():
            for path in ASSET_CACHE_DIR.iterdir():
                if path.is_file():
                    disk_items += 1
                    disk_bytes += path.stat().st_size

        return {
            "memory_items": memory_items,
            "memory_bytes": memory_bytes,
            "negative_items": negative_items,
            "disk_items": disk_items,
            "disk_bytes": disk_bytes,
            "memory_hits": self.stats.memory_hits,
            "disk_hits": self.stats.disk_hits,
            "network_fetches": self.stats.network_fetches,
            "misses": self.stats.misses,
            "writes": self.stats.writes,
            "negative_hits": self.stats.negative_hits,
        }


asset_cache = AsyncAssetCache()

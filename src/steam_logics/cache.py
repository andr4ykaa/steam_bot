import asyncio
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Generic, TypeVar


T = TypeVar("T")


@dataclass
class _CacheEntry(Generic[T]):
    value: T
    expires_at: float


class AsyncTTLCache:
    def __init__(self):
        self._entries: dict[str, _CacheEntry] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._lock = asyncio.Lock()
        self.hits = 0
        self.misses = 0

    async def get(self, key: str):
        async with self._lock:
            value, found = self._get_unlocked(key)
            if found:
                self.hits += 1
                return value

            self.misses += 1
            return None

    async def set(self, key: str, value, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return

        async with self._lock:
            self._entries[key] = _CacheEntry(value=value, expires_at=time.monotonic() + ttl_seconds)

    async def get_or_set(self, key: str, ttl_seconds: int, factory: Callable[[], Awaitable[T]]) -> T:
        if ttl_seconds <= 0:
            return await factory()

        cached = await self.get(key)
        if cached is not None:
            return cached

        lock = await self._get_key_lock(key)
        async with lock:
            async with self._lock:
                cached, found = self._get_unlocked(key)
                if found:
                    self.hits += 1
                    return cached

            value = await factory()
            await self.set(key, value, ttl_seconds)
            return value

    def _get_unlocked(self, key: str) -> tuple[object, bool]:
        entry = self._entries.get(key)
        if entry and entry.expires_at > time.monotonic():
            return entry.value, True

        if entry:
            self._entries.pop(key, None)

        return None, False

    async def _get_key_lock(self, key: str) -> asyncio.Lock:
        async with self._lock:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            return lock

    async def clear(self) -> None:
        async with self._lock:
            self._entries.clear()
            self._locks.clear()
            self.hits = 0
            self.misses = 0

    async def snapshot(self) -> dict:
        async with self._lock:
            now = time.monotonic()
            expired = [key for key, entry in self._entries.items() if entry.expires_at <= now]
            for key in expired:
                self._entries.pop(key, None)

            return {
                "size": len(self._entries),
                "hits": self.hits,
                "misses": self.misses,
            }


steam_data_cache = AsyncTTLCache()


class AsyncSingleFlight:
    def __init__(self):
        self._tasks: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()
        self.starts = 0
        self.joins = 0

    async def do(self, key: str, factory: Callable[[], Awaitable[T]]) -> T:
        async with self._lock:
            task = self._tasks.get(key)
            if task is not None:
                self.joins += 1
            else:
                task = asyncio.create_task(factory())
                self._tasks[key] = task
                self.starts += 1
                task.add_done_callback(lambda completed_task: self._schedule_forget(key, completed_task))

        return await asyncio.shield(task)

    def _schedule_forget(self, key: str, task: asyncio.Task) -> None:
        try:
            asyncio.create_task(self._forget(key, task))
        except RuntimeError:
            pass

    async def _forget(self, key: str, task: asyncio.Task) -> None:
        async with self._lock:
            if self._tasks.get(key) is task:
                self._tasks.pop(key, None)

    async def snapshot(self) -> dict:
        async with self._lock:
            return {
                "active": len(self._tasks),
                "starts": self.starts,
                "joins": self.joins,
            }

    async def clear(self) -> None:
        async with self._lock:
            self._tasks.clear()
            self.starts = 0
            self.joins = 0

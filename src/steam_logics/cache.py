import asyncio
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Awaitable, Callable, Generic, TypeVar

from src.config import get_steam_cache_max_items


T = TypeVar("T")
_MISSING = object()
logger = logging.getLogger(__name__)


@dataclass
class _CacheEntry(Generic[T]):
    value: T
    expires_at: float
    weight: int = 0


class AsyncTTLCache:
    def __init__(
        self,
        max_entries: int = 1024,
        max_weight: int | None = None,
        weight_func: Callable[[T], int] | None = None,
    ):
        self.max_entries = max_entries
        self.max_weight = max_weight
        self._weight_func = weight_func
        self._weight = 0
        self._entries: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}
        self._lock = asyncio.Lock()
        self.hits = 0
        self.misses = 0

    async def get(self, key: str):
        async with self._lock:
            self._prune_expired_unlocked()
            value, found = self._get_unlocked(key)
            if found:
                self._entries.move_to_end(key)
                self.hits += 1
                return value

            self.misses += 1
            return _MISSING

    async def set(self, key: str, value, ttl_seconds: int) -> None:
        if ttl_seconds <= 0 or self.max_entries <= 0:
            return

        weight = self._entry_weight(value)
        if self.max_weight is not None and weight > self.max_weight:
            return

        async with self._lock:
            self._prune_expired_unlocked()
            previous = self._entries.pop(key, None)
            if previous is not None:
                self._weight -= previous.weight
            self._entries[key] = _CacheEntry(
                value=value,
                expires_at=time.monotonic() + ttl_seconds,
                weight=weight,
            )
            self._weight += weight
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries or (
                self.max_weight is not None and self._weight > self.max_weight
            ):
                _, evicted = self._entries.popitem(last=False)
                self._weight -= evicted.weight

    def _entry_weight(self, value: T) -> int:
        if self.max_weight is None:
            return 0
        if self._weight_func is None:
            raise RuntimeError("weight_func is required when max_weight is configured")
        return max(0, int(self._weight_func(value)))

    async def get_or_set(self, key: str, ttl_seconds: int, factory: Callable[[], Awaitable[T]]) -> T:
        if ttl_seconds <= 0:
            return await factory()

        cached = await self.get(key)
        if cached is not _MISSING:
            return cached

        lock = await self._get_key_lock(key)
        try:
            async with lock:
                async with self._lock:
                    self._prune_expired_unlocked()
                    cached, found = self._get_unlocked(key)
                    if found:
                        self._entries.move_to_end(key)
                        self.hits += 1
                        return cached

                value = await factory()
                await self.set(key, value, ttl_seconds)
                return value
        finally:
            await self._forget_key_lock(key, lock)

    def _get_unlocked(self, key: str) -> tuple[object, bool]:
        entry = self._entries.get(key)
        if entry and entry.expires_at > time.monotonic():
            return entry.value, True

        if entry:
            self._entries.pop(key, None)
            self._weight -= entry.weight

        return None, False

    def _prune_expired_unlocked(self) -> None:
        now = time.monotonic()
        expired = [key for key, entry in self._entries.items() if entry.expires_at <= now]
        for key in expired:
            entry = self._entries.pop(key, None)
            if entry is not None:
                self._weight -= entry.weight

    async def _get_key_lock(self, key: str) -> asyncio.Lock:
        async with self._lock:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            return lock

    async def _forget_key_lock(self, key: str, lock: asyncio.Lock) -> None:
        async with self._lock:
            waiters = getattr(lock, "_waiters", None)
            has_waiters = bool(waiters)
            if self._locks.get(key) is lock and not lock.locked() and not has_waiters:
                self._locks.pop(key, None)

    async def clear(self) -> None:
        async with self._lock:
            self._entries.clear()
            self._weight = 0
            self._locks.clear()
            self.hits = 0
            self.misses = 0

    async def invalidate(self, key: str) -> None:
        async with self._lock:
            entry = self._entries.pop(key, None)
            if entry is not None:
                self._weight -= entry.weight

    async def snapshot(self) -> dict:
        async with self._lock:
            self._prune_expired_unlocked()

            return {
                "size": len(self._entries),
                "weight": self._weight,
                "max_weight": self.max_weight,
                "locks": len(self._locks),
                "hits": self.hits,
                "misses": self.misses,
            }


steam_data_cache = AsyncTTLCache(max_entries=get_steam_cache_max_items())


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
            logger.debug("Could not schedule singleflight cleanup", exc_info=True)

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

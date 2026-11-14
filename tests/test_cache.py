import unittest

from src.steam_logics.cache import AsyncTTLCache


class AsyncTTLCacheTest(unittest.IsolatedAsyncioTestCase):
    async def test_weight_budget_evicts_oldest_entry(self) -> None:
        cache = AsyncTTLCache(max_entries=10, max_weight=10, weight_func=len)
        await cache.set("first", b"123456", 60)
        await cache.set("second", b"abcdef", 60)

        snapshot = await cache.snapshot()
        self.assertEqual(snapshot["size"], 1)
        self.assertEqual(snapshot["weight"], 6)

    async def test_get_or_set_can_cache_none(self):
        cache = AsyncTTLCache()
        calls = 0

        async def factory():
            nonlocal calls
            calls += 1
            return None

        self.assertIsNone(await cache.get_or_set("none-value", 60, factory))
        self.assertIsNone(await cache.get_or_set("none-value", 60, factory))

        self.assertEqual(calls, 1)
        snapshot = await cache.snapshot()
        self.assertEqual(snapshot["hits"], 1)
        self.assertEqual(snapshot["misses"], 1)

    async def test_key_locks_are_released_after_factory_finishes(self):
        cache = AsyncTTLCache()

        async def factory():
            return "value"

        self.assertEqual(await cache.get_or_set("key", 60, factory), "value")
        snapshot = await cache.snapshot()

        self.assertEqual(snapshot["locks"], 0)


if __name__ == "__main__":
    unittest.main()

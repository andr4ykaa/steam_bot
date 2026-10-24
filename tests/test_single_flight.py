import asyncio
import unittest

from src.steam_logics.cache import AsyncSingleFlight


class AsyncSingleFlightTest(unittest.IsolatedAsyncioTestCase):
    async def test_collapses_concurrent_calls_for_same_key(self):
        singleflight = AsyncSingleFlight()
        calls = 0
        value = object()

        async def factory():
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.05)
            return value

        results = await asyncio.gather(*(singleflight.do("same", factory) for _ in range(10)))
        snapshot = await singleflight.snapshot()

        self.assertEqual(calls, 1)
        self.assertTrue(all(result is value for result in results))
        self.assertEqual(snapshot["active"], 0)
        self.assertEqual(snapshot["starts"], 1)
        self.assertEqual(snapshot["joins"], 9)

    async def test_runs_again_after_failed_call_finishes(self):
        singleflight = AsyncSingleFlight()
        calls = 0

        async def failing_factory():
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.01)
            raise ValueError("boom")

        with self.assertRaises(ValueError):
            await asyncio.gather(*(singleflight.do("same", failing_factory) for _ in range(3)))

        await asyncio.sleep(0)
        result = await singleflight.do("same", lambda: asyncio.sleep(0, result="ok"))
        snapshot = await singleflight.snapshot()

        self.assertEqual(result, "ok")
        self.assertEqual(calls, 1)
        self.assertEqual(snapshot["active"], 0)
        self.assertEqual(snapshot["starts"], 2)
        self.assertEqual(snapshot["joins"], 2)


if __name__ == "__main__":
    unittest.main()

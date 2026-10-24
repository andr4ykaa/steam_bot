import asyncio
import unittest

from src.steam_logics.async_profile_service import AsyncProfileResult, ProfileGenerationService


class AsyncRenderQueueTest(unittest.IsolatedAsyncioTestCase):
    async def test_queue_limits_concurrent_profile_generation(self):
        renderer = ProfileGenerationService(concurrency=2, timeout_seconds=2, queue_max_size=10)
        active = 0
        max_active = 0
        calls = 0

        async def fake_generate(user_input: str, api_key: str, force_refresh: bool = False):
            nonlocal active, max_active, calls
            calls += 1
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.05)
            active -= 1
            return AsyncProfileResult(steam_id=user_input, steam_api=None, png_bytes=user_input.encode())

        renderer._generate_png_bytes = fake_generate

        try:
            results = await asyncio.gather(
                *(renderer.generate_png_bytes(f"user-{index}", "api-key") for index in range(5))
            )
            queue_stats = await renderer.queue_snapshot()
        finally:
            await renderer.close()

        self.assertEqual(calls, 5)
        self.assertLessEqual(max_active, 2)
        self.assertEqual([result.steam_id for result in results], [f"user-{index}" for index in range(5)])
        self.assertEqual(queue_stats["enqueued"], 5)
        self.assertEqual(queue_stats["completed"], 5)
        self.assertEqual(queue_stats["failed"], 0)

    async def test_singleflight_collapses_duplicate_queue_jobs(self):
        renderer = ProfileGenerationService(concurrency=5, timeout_seconds=2, queue_max_size=10)
        calls = 0

        async def fake_generate(user_input: str, api_key: str, force_refresh: bool = False):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.05)
            return AsyncProfileResult(steam_id="same-id", steam_api=None, png_bytes=b"png")

        renderer._generate_png_bytes = fake_generate

        try:
            results = await asyncio.gather(*(renderer.generate_png_bytes("same-user", "api-key") for _ in range(10)))
            queue_stats = await renderer.queue_snapshot()
            singleflight_stats = await renderer.singleflight_snapshot()
        finally:
            await renderer.close()

        self.assertEqual(calls, 1)
        self.assertTrue(all(result is results[0] for result in results))
        self.assertEqual(queue_stats["enqueued"], 1)
        self.assertEqual(queue_stats["completed"], 1)
        self.assertEqual(singleflight_stats["starts"], 1)
        self.assertEqual(singleflight_stats["joins"], 9)

    async def test_force_refresh_uses_separate_singleflight_key(self):
        renderer = ProfileGenerationService(concurrency=2, timeout_seconds=2, queue_max_size=10)
        calls = []

        async def fake_generate(user_input: str, api_key: str, force_refresh: bool = False):
            calls.append(force_refresh)
            await asyncio.sleep(0.05)
            suffix = b"force" if force_refresh else b"cached"
            return AsyncProfileResult(steam_id="same-id", steam_api=None, png_bytes=suffix)

        renderer._generate_png_bytes = fake_generate

        try:
            cached_result, force_result = await asyncio.gather(
                renderer.generate_png_bytes("same-user", "api-key"),
                renderer.generate_png_bytes("same-user", "api-key", force_refresh=True),
            )
            queue_stats = await renderer.queue_snapshot()
            singleflight_stats = await renderer.singleflight_snapshot()
        finally:
            await renderer.close()

        self.assertEqual(sorted(calls), [False, True])
        self.assertEqual(cached_result.png_bytes, b"cached")
        self.assertEqual(force_result.png_bytes, b"force")
        self.assertEqual(queue_stats["enqueued"], 2)
        self.assertEqual(queue_stats["completed"], 2)
        self.assertEqual(singleflight_stats["starts"], 2)

    async def test_queue_and_render_timeouts_are_separate_settings(self):
        renderer = ProfileGenerationService(
            concurrency=1,
            queue_timeout_seconds=1,
            render_timeout_seconds=3,
            queue_max_size=10,
        )

        try:
            queue_stats = await renderer.queue_snapshot()
        finally:
            await renderer.close()

        self.assertEqual(queue_stats["queue_timeout_seconds"], 1)
        self.assertEqual(queue_stats["render_timeout_seconds"], 3)

    async def test_timed_out_render_keeps_worker_slot_until_actual_completion(self):
        renderer = ProfileGenerationService(
            concurrency=1,
            queue_timeout_seconds=1,
            render_timeout_seconds=0.01,
            queue_max_size=10,
        )
        active = 0
        max_active = 0
        first_finished = asyncio.Event()

        async def fake_generate(user_input: str, api_key: str, force_refresh: bool = False):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.05)
            active -= 1
            if user_input == "first":
                first_finished.set()
            return AsyncProfileResult(steam_id=user_input, steam_api=None, png_bytes=b"png")

        renderer._generate_png_bytes = fake_generate

        try:
            first = asyncio.create_task(renderer.generate_png_bytes("first", "api-key"))
            await asyncio.sleep(0)
            second = asyncio.create_task(renderer.generate_png_bytes("second", "api-key"))

            with self.assertRaises(TimeoutError):
                await first
            self.assertFalse(first_finished.is_set())

            await first_finished.wait()
            with self.assertRaises(TimeoutError):
                await second
        finally:
            # Fail fast on a stuck worker rather than hanging CI indefinitely.
            await asyncio.wait_for(renderer.close(), timeout=1.0)

        self.assertEqual(max_active, 1)


if __name__ == "__main__":
    unittest.main()

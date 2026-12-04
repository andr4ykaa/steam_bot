import unittest

from src.steam_logics.async_profile_service import (
    AsyncProfileResult,
    ProfileAdmissionError,
    ProfileGenerationService,
)


class ProfileRateLimitTest(unittest.IsolatedAsyncioTestCase):
    def make_service(self, **overrides) -> ProfileGenerationService:
        settings = {
            "concurrency": 1,
            "queue_timeout_seconds": 1,
            "render_timeout_seconds": 1,
            "queue_max_size": 10,
            "requests_per_user": 2,
            "rate_limit_window_seconds": 60,
            "rate_limit_user_requests": 100,
            "rate_limit_context_requests": 100,
            "rate_limit_global_requests": 100,
        }
        settings.update(overrides)
        service = ProfileGenerationService(**settings)

        async def fake_generate(user_input, _api_key, force_refresh=False):
            return AsyncProfileResult(
                steam_id=user_input,
                steam_api=None,
                png_bytes=b"png",
            )

        service._generate_png_bytes = fake_generate
        return service

    async def test_sequential_user_requests_are_rate_limited(self):
        service = self.make_service(rate_limit_user_requests=2)
        try:
            await service.generate_png_bytes("one", "key", requester_key="user:1")
            await service.generate_png_bytes("two", "key", requester_key="user:1")
            with self.assertRaises(ProfileAdmissionError) as raised:
                await service.generate_png_bytes(
                    "three", "key", requester_key="user:1"
                )

            self.assertEqual(raised.exception.reason, "rate_limit_user")
            self.assertGreaterEqual(raised.exception.retry_after_seconds, 1)
            snapshot = await service.queue_snapshot()
            self.assertEqual(snapshot["rate_limit"]["rejected_user"], 1)
        finally:
            await service.close()

    async def test_context_limit_applies_across_different_users(self):
        service = self.make_service(rate_limit_context_requests=1)
        try:
            await service.generate_png_bytes(
                "one",
                "key",
                requester_key="user:1",
                context_key="chat:1",
            )
            with self.assertRaises(ProfileAdmissionError) as raised:
                await service.generate_png_bytes(
                    "two",
                    "key",
                    requester_key="user:2",
                    context_key="chat:1",
                )

            self.assertEqual(raised.exception.reason, "rate_limit_context")
        finally:
            await service.close()

    async def test_global_limit_applies_across_users_and_contexts(self):
        service = self.make_service(rate_limit_global_requests=1)
        try:
            await service.generate_png_bytes(
                "one",
                "key",
                requester_key="user:1",
                context_key="chat:1",
            )
            with self.assertRaises(ProfileAdmissionError) as raised:
                await service.generate_png_bytes(
                    "two",
                    "key",
                    requester_key="user:2",
                    context_key="chat:2",
                )

            self.assertEqual(raised.exception.reason, "rate_limit_global")
        finally:
            await service.close()


if __name__ == "__main__":
    unittest.main()

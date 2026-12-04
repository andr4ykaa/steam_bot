"""Focused second-stage security checks.

The suite is entirely local. HTTP cases use ``MockTransport`` and database
authorization cases use fake asyncpg-like connections; no external service or
real database is contacted.
"""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from src.database_logics.database import SteamUserRepository
from src.steam_logics import http_client, renderer
from src.steam_logics.asset_cache import AsyncAssetCache
from src.steam_logics.async_profile_service import (
    AsyncProfileResult,
    ProfileAdmissionError,
    ProfileGenerationService,
)
from src.steam_logics.cache import AsyncSingleFlight
from src.telegram_logics import callbacks
from src.telegram_logics.background_tasks import BackgroundTaskRegistry


class _AsyncContext:
    def __init__(self, value) -> None:
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None


class HttpDefenseDepthTest(unittest.IsolatedAsyncioTestCase):
    async def asyncTearDown(self) -> None:
        await http_client.async_close_http_client()

    async def test_multihop_redirect_revalidates_every_location(self) -> None:
        first = "https://cdn.steamstatic.com/start.png"
        second = "https://shared.cloudflare.steamstatic.com/next.png"
        forbidden = "http://127.0.0.1:8080/admin"
        requested: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            if str(request.url) == first:
                return httpx.Response(
                    302, headers={"Location": second}, request=request
                )
            if str(request.url) == second:
                return httpx.Response(
                    307, headers={"Location": forbidden}, request=request
                )
            if str(request.url) == forbidden:
                return httpx.Response(
                    200, content=b"mock-local-response", request=request
                )
            return httpx.Response(404, request=request)

        http_client._async_client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            follow_redirects=True,
            trust_env=False,
        )
        cache = AsyncAssetCache()
        with (
            patch.object(cache, "_read_disk", return_value=b""),
            patch.object(cache, "_write_disk", return_value=False),
        ):
            content = await cache.get(first)

        self.assertNotIn(forbidden, requested)
        self.assertEqual(content, b"")

    async def test_asset_limit_ignores_spoofed_small_content_length(self) -> None:
        body = b"X" * 2048

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Length": "1"},
                content=body,
                request=request,
            )

        http_client._async_client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            follow_redirects=False,
            trust_env=False,
        )
        with self.assertLogs(level="ERROR"):
            content = await http_client.async_get_bytes(
                "https://cdn.steamstatic.com/large.png",
                max_bytes=1024,
            )

        self.assertEqual(content, b"")

    async def test_invalid_json_fails_closed(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"{not-json", request=request)

        http_client._async_client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            follow_redirects=False,
            trust_env=False,
        )
        with self.assertLogs(level="ERROR"):
            content = await http_client.async_get_json(
                "https://api.steampowered.com/mock"
            )

        self.assertEqual(content, {})

    async def test_same_origin_steam_profile_redirect_is_allowed(self) -> None:
        numeric = "https://steamcommunity.com/profiles/76561198000000000/?l=russian"
        vanity = "https://steamcommunity.com/id/example/?l=russian"
        requested: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            if str(request.url) == numeric:
                return httpx.Response(
                    302,
                    headers={"Location": "/id/example/?l=russian"},
                    request=request,
                )
            if str(request.url) == vanity:
                return httpx.Response(200, text="<html>profile</html>", request=request)
            return httpx.Response(404, request=request)

        http_client._async_client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            follow_redirects=False,
            trust_env=False,
        )

        content = await http_client.async_get_text(numeric, raise_errors=True)

        self.assertEqual(content, "<html>profile</html>")
        self.assertEqual(requested, [numeric, vanity])

    async def test_text_redirect_to_another_origin_is_rejected(self) -> None:
        initial = "https://steamcommunity.com/profiles/76561198000000000/"
        forbidden = "https://example.com/redirected"
        requested: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            return httpx.Response(
                302,
                headers={"Location": forbidden},
                request=request,
            )

        http_client._async_client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            follow_redirects=False,
            trust_env=False,
        )

        with self.assertLogs(level="ERROR"):
            content = await http_client.async_get_text(initial)

        self.assertEqual(content, "")
        self.assertEqual(requested, [initial])

    def test_default_http_client_does_not_inherit_proxy_environment(self) -> None:
        client = http_client._create_client()
        try:
            self.assertFalse(client._trust_env)
        finally:
            client.close()


class SyncHttpRedirectTest(unittest.TestCase):
    def tearDown(self) -> None:
        http_client.close_http_client()

    def test_same_origin_json_redirect_is_allowed(self) -> None:
        initial = "https://api.steampowered.com/start?key=secret"
        redirected = "https://api.steampowered.com/final"
        requested: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            if str(request.url) == initial:
                return httpx.Response(
                    307, headers={"Location": "/final"}, request=request
                )
            if str(request.url) == redirected:
                return httpx.Response(200, json={"ok": True}, request=request)
            return httpx.Response(404, request=request)

        http_client._client = httpx.Client(
            transport=httpx.MockTransport(handler),
            follow_redirects=False,
            trust_env=False,
        )

        content = http_client.get_json(
            "https://api.steampowered.com/start",
            params={"key": "secret"},
            raise_errors=True,
        )

        self.assertEqual(content, {"ok": True})
        self.assertEqual(requested, [initial, redirected])


class ImageDefenseTest(unittest.TestCase):
    def test_runtime_asset_reuses_remote_dimension_policy(self) -> None:
        class ExtremeImage:
            width = 24_000_000
            height = 1

            def convert(self, _mode: str):
                return self

            def resize(self, _size, _resample):
                return self

        profile_renderer = object.__new__(renderer.ProfileRenderer)
        profile_renderer._get_bytes = lambda _url: b"mock"
        with (
            patch.object(renderer.Image, "open", return_value=ExtremeImage()),
            self.assertRaises(ValueError),
        ):
            profile_renderer._load_resized_url_image(
                "flag",
                "https://community.akamai.steamstatic.com/flag.gif",
                (18, 12),
            )


class AuthorizationBoundaryTest(unittest.IsolatedAsyncioTestCase):
    async def test_inline_history_callback_uses_actor_and_chat_instance(self) -> None:
        fetch = AsyncMock(return_value=[])
        callback = SimpleNamespace(
            message=None,
            inline_message_id="inline-message",
            from_user=SimpleNamespace(id=123456),
            chat_instance="chat-instance-a",
            answer=AsyncMock(),
            bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        )

        with patch.object(
            callbacks.steam_user_repository,
            "fetch_telegram_context_recent_profiles",
            fetch,
        ):
            await callbacks.handle_recent_callback(
                callback, SimpleNamespace(action="recent_open")
            )

        fetch.assert_awaited_once_with(123456, "chat-instance-a", limit=5)

    async def test_context_history_query_binds_actor_and_context(self) -> None:
        connection = SimpleNamespace(fetch=AsyncMock(return_value=[]))
        pool = SimpleNamespace(acquire=lambda: _AsyncContext(connection))
        repository = SteamUserRepository()
        repository._get_pool = AsyncMock(return_value=pool)

        rows = await repository.fetch_telegram_context_recent_profiles(
            123456,
            "chat-instance-a",
            limit=5,
        )

        self.assertEqual(rows, [])
        query_args = connection.fetch.await_args.args
        self.assertIn("telegram_user_id = $1 AND chat_instance = $2", query_args[0])
        self.assertEqual(query_args[1:], (123456, "chat-instance-a", 5))

    async def test_clear_history_binds_actor_to_both_deletes(self) -> None:
        connection = SimpleNamespace(
            execute=AsyncMock(side_effect=["DELETE 2", "DELETE 3"]),
            transaction=lambda: _AsyncContext(None),
        )
        pool = SimpleNamespace(acquire=lambda: _AsyncContext(connection))
        repository = SteamUserRepository()
        repository._get_pool = AsyncMock(return_value=pool)

        deleted = await repository.clear_telegram_profile_history(123456)

        self.assertEqual(deleted, 5)
        self.assertEqual(connection.execute.await_count, 2)
        for call in connection.execute.await_args_list:
            self.assertEqual(call.args[1:], (123456,))

    async def test_delete_account_data_binds_actor_to_every_delete(self) -> None:
        connection = SimpleNamespace(
            execute=AsyncMock(
                side_effect=["DELETE 2", "DELETE 3", "DELETE 1", "DELETE 0"]
            ),
            transaction=lambda: _AsyncContext(None),
        )
        pool = SimpleNamespace(acquire=lambda: _AsyncContext(connection))
        repository = SteamUserRepository()
        repository._get_pool = AsyncMock(return_value=pool)

        deleted = await repository.delete_telegram_account_data(123456)

        self.assertEqual(deleted, 6)
        self.assertEqual(connection.execute.await_count, 4)
        for call in connection.execute.await_args_list:
            self.assertEqual(call.args[1:], (123456,))


class ConcurrencyDefenseTest(unittest.IsolatedAsyncioTestCase):
    async def test_asset_prefetch_caps_urls_per_profile(self) -> None:
        cache = AsyncAssetCache()
        cache.get = AsyncMock(return_value=b"asset")
        urls = [f"https://cdn.steamstatic.com/{index}.png" for index in range(10)]

        with patch(
            "src.steam_logics.asset_cache.get_asset_max_urls_per_profile",
            return_value=3,
        ):
            contents = await cache.get_many(urls)

        self.assertEqual(list(contents), urls[:3])
        self.assertEqual(cache.get.await_count, 3)

    async def test_requester_cannot_fill_the_global_queue(self) -> None:
        service = ProfileGenerationService(
            concurrency=1,
            queue_timeout_seconds=1,
            render_timeout_seconds=1,
            queue_max_size=10,
            requests_per_user=1,
        )
        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_generate(
            user_input: str, _api_key: str, force_refresh: bool = False
        ):
            started.set()
            await release.wait()
            return AsyncProfileResult(
                steam_id=user_input, steam_api=None, png_bytes=b"png"
            )

        service._generate_png_bytes = fake_generate
        first = asyncio.create_task(
            service.generate_png_bytes("first", "key", requester_key="telegram-user-1")
        )
        try:
            await started.wait()
            with self.assertRaises(ProfileAdmissionError):
                await service.generate_png_bytes(
                    "second", "key", requester_key="telegram-user-1"
                )
            snapshot = await service.queue_snapshot()
            self.assertEqual(snapshot["admitted_requests"], 1)
        finally:
            release.set()
            await first
            await service.close()

    async def test_asset_memory_cache_enforces_byte_budget(self) -> None:
        cache = AsyncAssetCache()
        with (
            patch(
                "src.steam_logics.asset_cache.get_asset_memory_cache_items",
                return_value=10,
            ),
            patch(
                "src.steam_logics.asset_cache.get_asset_memory_cache_max_mb",
                return_value=1,
            ),
        ):
            await cache._set_memory("https://cdn.steamstatic.com/one", b"A" * 700_000)
            await cache._set_memory("https://cdn.steamstatic.com/two", b"B" * 700_000)

        snapshot = await cache.snapshot()
        self.assertEqual(snapshot["memory_items"], 1)
        self.assertLessEqual(snapshot["memory_bytes"], 1024 * 1024)

    async def test_global_render_queue_rejects_work_when_full(self) -> None:
        service = ProfileGenerationService(
            concurrency=1,
            queue_timeout_seconds=0.02,
            render_timeout_seconds=1,
            queue_max_size=1,
        )
        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_generate(
            user_input: str, _api_key: str, force_refresh: bool = False
        ):
            started.set()
            await release.wait()
            return AsyncProfileResult(
                steam_id=user_input,
                steam_api=None,
                png_bytes=b"png",
            )

        service._generate_png_bytes = fake_generate
        first = asyncio.create_task(service.generate_png_bytes("first", "key"))
        second = None
        try:
            await started.wait()
            second = asyncio.create_task(service.generate_png_bytes("second", "key"))
            for _ in range(20):
                if service._queue.qsize() == 1:
                    break
                await asyncio.sleep(0)
            self.assertEqual(service._queue.qsize(), 1)

            with self.assertRaises(asyncio.TimeoutError):
                await service.generate_png_bytes("third", "key")

            release.set()
            self.assertEqual((await first).steam_id, "first")
            self.assertEqual((await second).steam_id, "second")
        finally:
            release.set()
            for task in (first, second):
                if task is not None and not task.done():
                    task.cancel()
            await asyncio.gather(
                *(task for task in (first, second) if task is not None),
                return_exceptions=True,
            )
            await service.close()

    async def test_cancelled_singleflight_waiter_does_not_cancel_shared_work(
        self,
    ) -> None:
        singleflight = AsyncSingleFlight()
        started = asyncio.Event()
        release = asyncio.Event()
        calls = 0

        async def factory() -> str:
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return "result"

        first = asyncio.create_task(singleflight.do("same", factory))
        await started.wait()
        second = asyncio.create_task(singleflight.do("same", factory))
        await asyncio.sleep(0)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        release.set()

        self.assertEqual(await second, "result")
        self.assertEqual(calls, 1)

    async def test_registry_close_cancels_and_forgets_pending_tasks(self) -> None:
        registry = BackgroundTaskRegistry()
        release = asyncio.Event()

        async def wait_forever() -> None:
            await release.wait()

        for index in range(50):
            registry.create(wait_forever(), name=f"stage2-close-{index}")
        await asyncio.sleep(0)
        await registry.close(timeout_seconds=0.01)

        self.assertEqual(registry.active_count, 0)


if __name__ == "__main__":
    unittest.main()

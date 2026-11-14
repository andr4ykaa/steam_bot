"""Security regression tests for confirmed or high-confidence audit findings.

Known-unfixed invariants are marked ``expectedFailure`` so the normal suite stays
usable while still proving the vulnerable behavior.  Remove that decorator when
the corresponding remediation is implemented; the test must then pass.
"""

import asyncio
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image

from src.steam_logics import http_client, renderer
from src.steam_logics.asset_cache import AsyncAssetCache
from src.steam_logics.metrics import _format_fields
from src.telegram_logics.background_tasks import BackgroundTaskRegistry

try:
    from hypothesis import given, settings
    from hypothesis import strategies as st
except ImportError:  # Optional audit-only dependency; production has no need for it.
    given = settings = st = None


class HttpSecurityRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncTearDown(self) -> None:
        await http_client.async_close_http_client()

    async def test_asset_redirect_target_is_revalidated_before_following(self) -> None:
        """An allowlisted URL must not redirect to a link-local metadata host."""
        allowed = "https://cdn.steamstatic.com/avatar.png"
        forbidden = "http://169.254.169.254/latest/meta-data/iam/security-credentials/"
        requested: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            if str(request.url) == allowed:
                return httpx.Response(
                    302, headers={"Location": forbidden}, request=request
                )
            if str(request.url) == forbidden:
                return httpx.Response(200, content=b"mock-metadata", request=request)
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
            content = await cache.get(allowed)

        self.assertNotIn(forbidden, requested)
        self.assertEqual(content, b"")

    async def test_html_response_has_a_decompressed_size_limit(self) -> None:
        """HTML/JSON helpers need the same streamed post-decompression cap as assets."""
        body = b"A" * (2 * 1024 * 1024)

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=body, request=request)

        http_client._async_client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            follow_redirects=True,
            trust_env=False,
        )
        text = await http_client.async_get_text("https://steamcommunity.com/profiles/1")

        self.assertLessEqual(len(text.encode("utf-8")), 1024 * 1024)


class ImageSecurityRegressionTest(unittest.TestCase):
    def test_real_png_with_extreme_width_is_rejected(self) -> None:
        payload = BytesIO()
        Image.new("RGB", (9000, 1), "black").save(payload, format="PNG")

        with self.assertRaises(ValueError):
            renderer.ProfileRenderer._open_remote_image(payload.getvalue())

    def test_remote_image_rejects_extreme_dimensions_even_below_pixel_cap(self) -> None:
        """A 24M x 1 image passes the area cap but creates unsafe resize geometry."""

        class ExtremeImage:
            width = 24_000_000
            height = 1

            def convert(self, _mode: str):
                return self

        with (
            patch.object(renderer.Image, "open", return_value=ExtremeImage()),
            self.assertRaises(ValueError),
        ):
            renderer.ProfileRenderer._open_remote_image(b"mock-image")

    def test_country_code_cannot_escape_flags_directory(self) -> None:
        """Untrusted country codes must never be used as path components verbatim."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            flags = root / "flags"
            flags.mkdir()
            escaped = root / "escaped.gif"
            Image.new("RGBA", (1, 1), (0, 0, 0, 0)).save(escaped, format="GIF")

            profile_renderer = object.__new__(renderer.ProfileRenderer)
            profile_renderer._get_bytes = lambda _url: b""
            with patch.object(renderer, "FLAGS_DIR", flags):
                image = profile_renderer._load_flag("../escaped", "")

            self.assertIsNone(image)


class LoggingSecurityRegressionTest(unittest.TestCase):
    def test_metric_fields_cannot_inject_new_log_lines(self) -> None:
        rendered = _format_fields({"input": "profile\n25.10.2026 [FATAL] forged"})
        self.assertNotIn("\n", rendered)
        self.assertNotIn("\r", rendered)


class AbuseResistanceRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def test_inline_background_registry_has_a_hard_admission_limit(self) -> None:
        """Inline updates must not create an unbounded number of waiting tasks."""
        registry = BackgroundTaskRegistry()
        release = asyncio.Event()

        async def wait_until_released() -> None:
            await release.wait()

        try:
            for index in range(250):
                registry.create(wait_until_released(), name=f"security-load-{index}")
            self.assertLessEqual(registry.active_count, 100)
        finally:
            release.set()
            await registry.close(timeout_seconds=1.0)


if given is not None:

    class AssetAllowlistPropertyTest(unittest.TestCase):
        @settings(max_examples=100, deadline=500)
        @given(
            st.text(
                alphabet="abcdefghijklmnopqrstuvwxyz0123456789-",
                min_size=1,
                max_size=40,
            )
        )
        def test_suffix_confusion_never_enters_asset_allowlist(
            self, label: str
        ) -> None:
            url = f"https://steamstatic.com.{label}.invalid/image.png"
            self.assertFalse(AsyncAssetCache._is_allowed_asset_url(url))


if __name__ == "__main__":
    unittest.main()

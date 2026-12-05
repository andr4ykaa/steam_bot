import unittest
import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image, ImageDraw

from src.steam_logics.api import SteamAPI
from src.steam_logics.asset_cache import AsyncAssetCache
from src.steam_logics.level_badges import level_badge_bucket, level_badge_url
from src.steam_logics.renderer import (
    LEVEL_BADGE_SIZE,
    ProfileRenderer,
    _get_steam_app_media,
)
from src.telegram_logics import inline
from src.telegram_logics.filters import InlineStubFilter
from src.telegram_logics.inline_state import (
    claim_inline_generation,
    remember_inline_input,
)
from src.telegram_logics.keyboards import inline_generate_keyboard, open_bot_keyboard


class AssetFallbackTest(unittest.IsolatedAsyncioTestCase):
    def test_steam_header_candidates_include_current_and_legacy_cdn(self):
        candidates = AsyncAssetCache._asset_url_candidates(
            "https://cdn.akamai.steamstatic.com/steam/apps/3450310/header.jpg"
        )

        self.assertEqual(candidates[0], "https://cdn.akamai.steamstatic.com/steam/apps/3450310/header.jpg")
        self.assertIn(
            "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/3450310/header.jpg",
            candidates,
        )
        self.assertLessEqual(len(candidates), 4)
        self.assertFalse(any("shared.fastly" in url for url in candidates))
        self.assertFalse(any("shared.akamai" in url for url in candidates))

    async def test_missing_asset_is_negatively_cached(self):
        cache = AsyncAssetCache()
        url = "https://cdn.akamai.steamstatic.com/steam/apps/3917850/header.jpg"

        with (
            patch.object(cache, "_read_disk", return_value=b""),
            patch.object(cache, "_fetch_with_fallbacks", new=AsyncMock(return_value=b"")) as fetch,
        ):
            self.assertEqual(await cache.get(url), b"")
            self.assertEqual(await cache.get(url), b"")

        fetch.assert_awaited_once_with(url)
        snapshot = await cache.snapshot()
        self.assertEqual(snapshot["negative_items"], 1)
        self.assertEqual(snapshot["negative_hits"], 1)

    def test_level_badge_urls_follow_steam_sprite_buckets(self):
        self.assertEqual(level_badge_bucket(99), 0)
        self.assertEqual(level_badge_url(99), "")
        self.assertTrue(level_badge_url(101).endswith("/levels_hexagons.png"))
        self.assertTrue(level_badge_url(2876).endswith("/levels_mandala_7-8.png?v=2"))
        self.assertTrue(level_badge_url(9999).endswith("/levels_halftone_3.png?v=2"))

    def test_renderer_uses_steam_sprite_for_level_over_100(self):
        sprite = Image.new("RGBA", (32, 320), (0, 0, 0, 0))
        draw = ImageDraw.Draw(sprite)
        draw.rectangle((0, 0, 31, 31), fill=(12, 34, 56, 255))
        payload = BytesIO()
        sprite.save(payload, format="PNG")

        profile_renderer = object.__new__(ProfileRenderer)
        requested_urls = []

        def load(url: str) -> bytes:
            requested_urls.append(url)
            return payload.getvalue()

        profile_renderer._get_bytes = load
        badge = profile_renderer._get_level_badge(101)

        self.assertEqual(badge.size, (LEVEL_BADGE_SIZE, LEVEL_BADGE_SIZE))
        self.assertEqual(badge.getpixel((25, 25)), (12, 34, 56, 255))
        self.assertEqual(requested_urls, [level_badge_url(101)])

    def test_game_header_retries_canonical_app_url(self):
        profile_renderer = object.__new__(ProfileRenderer)
        canonical_image = object()
        profile_renderer._load_resized_url_image = Mock(
            side_effect=[None, canonical_image]
        )

        image = profile_renderer._load_game_header(
            "https://community.akamai.steamstatic.com/broken.jpg",
            2786680,
        )

        self.assertIs(image, canonical_image)
        self.assertEqual(profile_renderer._load_resized_url_image.call_count, 2)
        self.assertIn(
            "/steam/apps/2786680/header.jpg",
            profile_renderer._load_resized_url_image.call_args_list[1].args[1],
        )

    def test_store_metadata_supplies_header_and_mature_content_flag(self):
        _get_steam_app_media.cache_clear()
        with patch(
            "src.steam_logics.renderer.get_json",
            return_value={
                "999": {
                    "success": True,
                    "data": {
                        "required_age": 0,
                        "header_image": "https://cdn.example/999.jpg",
                        "content_descriptors": {"ids": [1, 5]},
                    },
                }
            },
        ):
            self.assertEqual(
                _get_steam_app_media(999),
                ("https://cdn.example/999.jpg", True),
            )
        _get_steam_app_media.cache_clear()

    @patch(
        "src.steam_logics.renderer._get_steam_app_media",
        return_value=("", True),
    )
    def test_age_restricted_game_gets_18_plus_placeholder(self, app_media):
        profile_renderer = object.__new__(ProfileRenderer)
        profile_renderer._draw_centered_text = Mock()
        image = Image.new("RGBA", (240, 100), (0, 0, 0, 0))

        profile_renderer._draw_game_header_placeholder(
            ImageDraw.Draw(image),
            (10, 10),
            "Any mature game",
            999,
        )

        self.assertEqual(
            profile_renderer._draw_centered_text.call_args.args[2], "18+"
        )
        app_media.assert_called_once_with(999)

    def test_inline_result_starts_automatically_and_error_button_opens_private_chat(self):
        generate_button = inline_generate_keyboard("token").inline_keyboard[0][0]
        self.assertEqual(generate_button.text, "Собираю…")

        error_button = open_bot_keyboard("@SteamPicBot").inline_keyboard[0][0]
        self.assertEqual(error_button.text, "Открыть ЛС с ботом")
        self.assertEqual(
            error_button.url,
            "https://t.me/SteamPicBot?start=inline_error",
        )


class InlineStubFilterTest(unittest.IsolatedAsyncioTestCase):
    async def test_new_inline_query_cancels_the_previous_handler(self):
        first_started = asyncio.Event()
        never_finish = asyncio.Event()
        first_query = SimpleNamespace(
            id="first",
            from_user=SimpleNamespace(id=123),
            answer=AsyncMock(),
        )
        second_query = SimpleNamespace(
            id="second",
            from_user=SimpleNamespace(id=123),
            answer=AsyncMock(),
        )

        async def fake_handle(*, inline_query, **_kwargs):
            if inline_query.id == "first":
                first_started.set()
                await never_finish.wait()

        with patch.object(inline, "_handle_inline_query", side_effect=fake_handle):
            first_task = asyncio.create_task(
                inline.handle_inline_query(first_query, object(), object(), "key")
            )
            await first_started.wait()
            await inline.handle_inline_query(second_query, object(), object(), "key")
            await first_task

        first_query.answer.assert_awaited_once_with(
            [], cache_time=0, is_personal=True
        )

    async def test_inline_query_returns_a_ready_photo_without_click(self):
        inline_query = SimpleNamespace(
            id="inline-query-1",
            query="andr4yka1",
            from_user=SimpleNamespace(id=123),
            answer=AsyncMock(),
        )
        steam_api = SimpleNamespace(get_personaname=lambda: "Andr4yka")
        profile_service = SimpleNamespace(
            generate_png_bytes=AsyncMock(
                return_value=SimpleNamespace(
                    steam_id="76561190000000000",
                    steam_api=steam_api,
                    png_bytes=b"png",
                )
            )
        )
        bot = SimpleNamespace(
            send_photo=AsyncMock(
                return_value=SimpleNamespace(
                    message_id=55,
                    photo=[SimpleNamespace(file_id="cached-photo-id")],
                )
            ),
            delete_message=AsyncMock(),
        )

        with (
            patch.object(
                inline.steam_user_repository,
                "fetch_telegram_recent_profiles",
                new=AsyncMock(return_value=[]),
            ),
            patch.object(
                inline.steam_user_repository,
                "upsert_telegram_profile_history",
                new=AsyncMock(),
            ),
            patch.object(inline.asyncio, "sleep", new=AsyncMock()),
            patch.object(inline, "profile_caption", return_value="caption"),
        ):
            await inline.handle_inline_query(
                inline_query,
                bot=bot,
                profile_service=profile_service,
                steam_api_key="key",
            )

        self.assertEqual(inline_query.answer.await_args.kwargs["cache_time"], 0)
        result = inline_query.answer.await_args.args[0][0]
        self.assertEqual(result.id, "ready:76561190000000000")
        self.assertEqual(result.photo_file_id, "cached-photo-id")
        self.assertEqual(result.caption, "caption")
        profile_service.generate_png_bytes.assert_awaited_once()
        bot.send_photo.assert_awaited_once()

    async def test_inline_message_with_keyboard_uses_chosen_inline_only(self):
        message = SimpleNamespace(
            via_bot=SimpleNamespace(id=123),
            bot=SimpleNamespace(id=123),
            reply_markup=inline_generate_keyboard("fallback-token"),
            text="Собираю Steam-карточку: andr4yka1",
        )

        self.assertFalse(await InlineStubFilter()(message))

    async def test_inline_message_without_keyboard_still_can_fallback(self):
        message = SimpleNamespace(
            via_bot=SimpleNamespace(id=123),
            bot=SimpleNamespace(id=123),
            reply_markup=None,
            text="Steam-карточка: andr4yka1",
        )

        self.assertEqual(
            await InlineStubFilter()(message),
            {"profile_input": "andr4yka1"},
        )

    async def test_inline_generation_token_is_claimed_only_once(self):
        self.assertTrue(claim_inline_generation("dedupe-test-token"))
        self.assertFalse(claim_inline_generation("dedupe-test-token"))

    async def test_chosen_inline_uses_saved_input_instead_of_query_text(self):
        token = remember_inline_input("andr4yka1")
        chosen = SimpleNamespace(
            from_user=SimpleNamespace(id=123),
            result_id=f"generate:{token}",
            query="",
            inline_message_id="inline-789",
        )
        generate_choice = AsyncMock()
        with patch.object(
            inline, "_handle_inline_generate_choice", generate_choice
        ):
            await inline.handle_chosen_inline_result(
                chosen_result=chosen,
                bot=object(),
                profile_service=object(),
                steam_api_key="key",
            )

        generate_choice.assert_awaited_once_with(
            bot=unittest.mock.ANY,
            telegram_user_id=123,
            profile_input="andr4yka1",
            inline_message_id="inline-789",
            profile_service=unittest.mock.ANY,
            steam_api_key="key",
        )

    async def test_inline_generation_errors_edit_by_inline_message_id(self):
        bot = SimpleNamespace(
            edit_message_text=AsyncMock(),
            get_me=AsyncMock(return_value=SimpleNamespace(username="SteamPicBot")),
        )
        service = SimpleNamespace(
            generate_png_bytes=AsyncMock(side_effect=RuntimeError("failure"))
        )

        with patch.object(
            inline, "notify_profile_generation_failed", new=AsyncMock()
        ):
            await inline.generate_inline_profile(
                bot=bot,
                telegram_user_id=123,
                profile_input="andr4yka1",
                inline_message_id="inline-789",
                profile_service=service,
                steam_api_key="key",
            )

        self.assertEqual(bot.edit_message_text.await_count, 2)
        for call in bot.edit_message_text.await_args_list:
            self.assertEqual(call.kwargs["inline_message_id"], "inline-789")
            self.assertNotIn("chat_id", call.kwargs)
            self.assertNotIn("message_id", call.kwargs)
        self.assertEqual(
            bot.edit_message_text.await_args.kwargs["reply_markup"]
            .inline_keyboard[0][0]
            .text,
            "Открыть ЛС с ботом",
        )


class RecentGameHeaderMergeTest(unittest.TestCase):
    def test_recent_games_use_html_header_when_api_url_is_generic(self):
        steam_api = SteamAPI("api-key", "76561190000000000")
        steam_api.apply_prefetched_profile_page(
            """
            <div class="recent_game">
                <div class="game_info">
                    <span class="game_name"><a href="https://steamcommunity.com/app/3450310">Europa Universalis V</a></span>
                    <div class="game_info_details">всего: 151,6 ч.|за 2 недели: 9,2 ч.</div>
                </div>
                <img class="game_capsule" src="https://steamcdn.example/euv_capsule.jpg">
            </div>
            """
        )
        steam_api.apply_prefetched_recent_games(
            {
                "response": {
                    "games": [
                        {
                            "appid": 3450310,
                            "name": "Europa Universalis V",
                            "playtime_2weeks": 552,
                            "playtime_forever": 9096,
                        }
                    ]
                }
            }
        )

        self.assertEqual(steam_api.get_recent_games()[0].header_url, "https://steamcdn.example/euv_capsule.jpg")

    def test_profile_page_controls_recent_order_and_localized_game_name(self):
        steam_api = SteamAPI("api-key", "76561190000000000")
        steam_api.apply_prefetched_summary(
            {
                "response": {
                    "players": [
                        {
                            "gameid": "2786680",
                            "gameextrainfo": "美女，请别影响我学习",
                        }
                    ]
                }
            }
        )
        steam_api.apply_prefetched_profile_page(
            """
            <div class="recent_game">
                <span class="game_name"><a href="https://steamcommunity.com/app/3450310">Coloring Game 4</a></span>
                <div class="game_info_details">1 051 ч. всего|последний запуск 5 дек</div>
            </div>
            <div class="recent_game">
                <span class="game_name"><a href="https://steamcommunity.com/app/894060">Watch</a></span>
                <div class="game_info_details">398 ч. всего|последний запуск 5 дек</div>
            </div>
            """
        )
        steam_api.apply_prefetched_recent_games(
            {
                "response": {
                    "games": [
                        {
                            "appid": 999,
                            "name": "Bongo Waifu",
                            "playtime_2weeks": 19992,
                            "playtime_forever": 64554,
                        }
                    ]
                }
            }
        )

        games = steam_api.get_recent_games()
        self.assertEqual([game.appid for game in games], [2786680, 3450310])
        self.assertEqual(games[0].name, "美女，请别影响我学习")
        self.assertEqual(games[0].recent_text, "В игре")


class SteamGamesCountTest(unittest.TestCase):
    def test_games_count_excludes_unowned_played_free_games(self):
        steam_api = SteamAPI("api-key", "76561190000000000")
        steam_api.apply_prefetched_profile_page("")
        steam_api._get_json = Mock(
            return_value={"response": {"game_count": 10391}}
        )

        self.assertEqual(steam_api.get_games_count(), 10391)
        params = steam_api._get_json.call_args.args[1]
        self.assertEqual(params["include_played_free_games"], 0)


if __name__ == "__main__":
    unittest.main()

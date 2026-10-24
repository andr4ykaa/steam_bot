import unittest
from types import SimpleNamespace

from src.steam_logics.api import SteamAPI
from src.steam_logics.asset_cache import AsyncAssetCache
from src.telegram_logics.filters import InlineStubFilter


class AssetFallbackTest(unittest.TestCase):
    def test_steam_header_candidates_include_current_and_legacy_cdn(self):
        candidates = AsyncAssetCache._asset_url_candidates(
            "https://cdn.akamai.steamstatic.com/steam/apps/3450310/header.jpg"
        )

        self.assertEqual(candidates[0], "https://cdn.akamai.steamstatic.com/steam/apps/3450310/header.jpg")
        self.assertIn(
            "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/3450310/header.jpg",
            candidates,
        )


class InlineStubFilterTest(unittest.IsolatedAsyncioTestCase):
    async def test_inline_message_with_keyboard_does_not_autogenerate(self):
        message = SimpleNamespace(
            via_bot=SimpleNamespace(id=123),
            bot=SimpleNamespace(id=123),
            reply_markup=object(),
            text="Steam-карточка: andr4yka1",
        )

        self.assertFalse(await InlineStubFilter()(message))

    async def test_inline_message_without_keyboard_still_can_fallback(self):
        message = SimpleNamespace(
            via_bot=SimpleNamespace(id=123),
            bot=SimpleNamespace(id=123),
            reply_markup=None,
            text="Steam-карточка: andr4yka1",
        )

        self.assertEqual(await InlineStubFilter()(message), {"profile_input": "andr4yka1"})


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


if __name__ == "__main__":
    unittest.main()

import unittest

from src.steam_logics.models import BanStatus, FeaturedBadge, RecentGame, SteamProfileData


class SteamProfileDataTest(unittest.TestCase):
    def test_asset_urls_are_deduplicated_and_skip_empty_values(self):
        profile = SteamProfileData(
            steam_id="1",
            personaname="name",
            realname="",
            location="",
            location_country_code="",
            location_flag_url="https://flag",
            profile_summary_segments=[
                {"type": "text", "text": "hello"},
                {"type": "emoticon", "url": "https://emoji"},
                {"type": "emoticon", "url": "https://emoji"},
            ],
            online_status=0,
            timecreated_timestamp=None,
            avatar_url="https://avatar",
            profile_background_url="",
            featured_badge=FeaturedBadge(name="badge", xp="1", icon_url="https://badge"),
            ban_status=BanStatus(),
            games_count=0,
            last_logoff_timestamp=None,
            level=0,
            recent_games=[
                RecentGame(appid=10, name="game", header_url="https://header"),
                RecentGame(appid=11, name="same", header_url="https://header"),
            ],
            recent_total_text="",
        )

        self.assertEqual(
            profile.asset_urls(),
            [
                "https://avatar",
                "https://flag",
                "https://badge",
                "https://header",
                "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/10/header.jpg",
                "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/11/header.jpg",
                "https://emoji",
            ],
        )

        profile.online_status = 7
        profile.recent_games = [
            RecentGame(
                appid=2786680,
                name="美女，请别影响我学习",
                recent_text="В игре",
            )
        ]
        self.assertEqual(
            profile.get_current_game_name(), "美女，请别影响我学习"
        )


if __name__ == "__main__":
    unittest.main()

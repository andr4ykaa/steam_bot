import unittest

from src.steam_logics.asset_cache import AsyncAssetCache


class AssetUrlSafetyTest(unittest.TestCase):
    def test_allows_expected_steam_cdn_hosts(self):
        self.assertTrue(AsyncAssetCache._is_allowed_asset_url("https://shared.cloudflare.steamstatic.com/a.png"))
        self.assertTrue(AsyncAssetCache._is_allowed_asset_url("https://avatars.akamai.steamstatic.com/a.jpg"))

    def test_rejects_non_https_and_suffix_confusion(self):
        self.assertFalse(AsyncAssetCache._is_allowed_asset_url("http://steamstatic.com/a.png"))
        self.assertFalse(AsyncAssetCache._is_allowed_asset_url("https://steamstatic.com.evil.example/a.png"))
        self.assertFalse(AsyncAssetCache._is_allowed_asset_url("https://127.0.0.1/a.png"))


if __name__ == "__main__":
    unittest.main()

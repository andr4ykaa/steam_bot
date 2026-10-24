import unittest

from src.steam_logics.steam_input import parse_steam_input


class SteamInputTest(unittest.TestCase):
    def test_extracts_steam_id_from_profile_url_with_extra_path(self):
        parsed = parse_steam_input("https://steamcommunity.com/profiles/76561199107312070/friends")
        self.assertEqual(parsed.kind, "steam_id")
        self.assertEqual(parsed.value, "76561199107312070")

    def test_extracts_vanity_after_id_marker(self):
        parsed = parse_steam_input("https://steamcommunity.com/id/andr4yka1/friends")
        self.assertEqual(parsed.kind, "vanity")
        self.assertEqual(parsed.value, "andr4yka1")

    def test_extracts_plain_vanity(self):
        parsed = parse_steam_input("andr4yka1")
        self.assertEqual(parsed.kind, "vanity")
        self.assertEqual(parsed.value, "andr4yka1")

    def test_extracts_steam_id_from_text(self):
        parsed = parse_steam_input("profile 76561199107312070 ok")
        self.assertEqual(parsed.kind, "steam_id")
        self.assertEqual(parsed.value, "76561199107312070")


if __name__ == "__main__":
    unittest.main()

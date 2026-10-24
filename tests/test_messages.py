import unittest
from unittest.mock import Mock

from src.steam_logics.models import BanStatus
from src.telegram_logics.messages import profile_caption


class ProfileCaptionTest(unittest.TestCase):
    @staticmethod
    def _profile(ban_status: BanStatus | None) -> Mock:
        profile = Mock()
        profile.get_personaname.return_value = "<Steam user>"
        profile.get_level.return_value = 10
        profile.get_games_count.return_value = 20
        profile.get_ban_status.return_value = ban_status
        return profile

    def test_reports_unknown_when_ban_api_data_is_missing(self):
        caption = profile_caption(self._profile(None), 1.25)

        self.assertIn("Баны: неизвестно", caption)
        self.assertIn("&lt;Steam user&gt;", caption)

    def test_reports_present_and_absent_bans(self):
        self.assertIn("Баны: нет", profile_caption(self._profile(BanStatus()), 1.0))
        self.assertIn("Баны: есть", profile_caption(self._profile(BanStatus(vac_bans=1)), 1.0))


if __name__ == "__main__":
    unittest.main()

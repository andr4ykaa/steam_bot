import unittest

from src.steam_logics.models import BanStatus
from src.steam_logics.renderer import ProfileRenderer


class RendererBanStatusTest(unittest.TestCase):
    def test_html_ban_text_is_not_duplicated_when_structured_ban_exists(self):
        renderer = ProfileRenderer.__new__(ProfileRenderer)
        lines = renderer._build_ban_lines(
            BanStatus(
                game_bans=1,
                days_since_last_ban=212,
                profile_ban_text="1 игровая блокировка",
            )
        )

        rendered_text = "".join(text for line in lines for text, _color in line)
        self.assertIn("Game: 1 (212 дн.)", rendered_text)
        self.assertNotIn("игровая блокировка", rendered_text)


if __name__ == "__main__":
    unittest.main()

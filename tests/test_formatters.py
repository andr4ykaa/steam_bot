import unittest

from src.steam_logics.formatters import (
    format_hours,
    format_last_online_text,
    format_profile_created_at,
    sanitize_display_text,
)


class FormattersTest(unittest.TestCase):
    def test_format_hours_keeps_whole_hours_clean(self):
        self.assertEqual(format_hours(0), "0 мин.")
        self.assertEqual(format_hours(59), "59 мин.")
        self.assertEqual(format_hours(60), "1 ч.")
        self.assertEqual(format_hours(120), "2 ч.")
        self.assertEqual(format_hours(90), "1,5 ч.")
        self.assertEqual(format_hours(61), "1 ч.")

    def test_profile_created_uses_utc_date(self):
        self.assertEqual(
            format_profile_created_at(1605484800),
            "Профиль был создан\n16.11.2020",
        )

    def test_last_online_text_is_empty_for_online_statuses(self):
        self.assertEqual(format_last_online_text(1, 1000, now_timestamp=2000), "")
        self.assertEqual(format_last_online_text(2, 1000, now_timestamp=2000), "")
        self.assertEqual(format_last_online_text(6, 1000, now_timestamp=2000), "")
        self.assertEqual(format_last_online_text(7, 1000, now_timestamp=2000), "")
        self.assertEqual(format_last_online_text(-1, 1000, now_timestamp=2000), "")
        self.assertEqual(
            format_last_online_text(0, 1000, now_timestamp=4600),
            "Был в сети: 1 ч. назад",
        )

    def test_display_text_removes_tags_and_controls_but_keeps_emoji_joiners(self):
        value = "\U000e0021\U000e0021Dom\x00Dyy 👩\u200d💻"

        self.assertEqual(sanitize_display_text(value), "DomDyy 👩\u200d💻")

    def test_display_text_removes_variation_selectors_that_render_as_boxes(self):
        self.assertEqual(sanitize_display_text("༒\ufe0e𝖐𝖎𝖓𝖌༒"), "༒𝖐𝖎𝖓𝖌༒")


if __name__ == "__main__":
    unittest.main()

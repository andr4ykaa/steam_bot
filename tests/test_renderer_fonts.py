import unittest
from unittest.mock import Mock, patch

from src.steam_logics import renderer


class RendererFontFallbackTest(unittest.TestCase):
    def test_render_sanitizer_preserves_line_breaks(self):
        self.assertEqual(
            renderer._sanitize_render_text("Первая\nВторая\ufe0e"),
            "Первая\nВторая",
        )

    def test_keeps_primary_font_for_supported_character(self):
        primary = Mock(size=34)

        with patch.object(renderer, "_font_supports_character", return_value=True):
            selected = renderer._font_for_character(primary, "A")

        self.assertIs(selected, primary)

    def test_selects_fallback_font_for_missing_character(self):
        primary = Mock(size=34)
        fallback = Mock(size=34)

        def supports(font, _character):
            return font is fallback

        with (
            patch.object(renderer, "_font_supports_character", side_effect=supports),
            patch.object(renderer, "_fallback_fonts", return_value=(fallback,)),
        ):
            selected = renderer._font_for_character(primary, "中")

        self.assertIs(selected, fallback)

    def test_groups_adjacent_characters_by_selected_font(self):
        primary = Mock(size=34)
        fallback = Mock(size=34)

        def select(_primary, character):
            return fallback if character == "中" else primary

        with patch.object(renderer, "_font_for_character", side_effect=select):
            runs = renderer._font_runs("AB中C", primary)

        self.assertEqual(runs, [("AB", primary), ("中", fallback), ("C", primary)])


if __name__ == "__main__":
    unittest.main()

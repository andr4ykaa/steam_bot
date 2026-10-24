import unittest
from unittest.mock import patch

from src.telegram_logics import inline_state


class InlineStateTest(unittest.TestCase):
    def setUp(self):
        inline_state._INLINE_INPUTS.clear()

    def tearDown(self):
        inline_state._INLINE_INPUTS.clear()

    def test_oldest_entries_are_evicted_at_capacity(self):
        with (
            patch.object(inline_state, "_INLINE_INPUT_MAX_ITEMS", 2),
            patch.object(inline_state.secrets, "token_urlsafe", side_effect=["one", "two", "three"]),
            patch.object(inline_state.time, "monotonic", return_value=100.0),
        ):
            inline_state.remember_inline_input("first")
            inline_state.remember_inline_input("second")
            inline_state.remember_inline_input("third")
            self.assertEqual(inline_state.pop_inline_input("one"), "")
            self.assertEqual(inline_state.pop_inline_input("two"), "second")
            self.assertEqual(inline_state.pop_inline_input("three"), "third")

    def test_expired_token_is_rejected(self):
        with (
            patch.object(inline_state.secrets, "token_urlsafe", return_value="token"),
            patch.object(inline_state.time, "monotonic", side_effect=[100.0, 1000.0]),
        ):
            inline_state.remember_inline_input("profile")
            self.assertEqual(inline_state.pop_inline_input("token"), "")


if __name__ == "__main__":
    unittest.main()

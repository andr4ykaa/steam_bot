import unittest

from scripts.build_release import forbidden_reason, validate_tracked_tree


class ReleaseSafetyTest(unittest.TestCase):
    def test_rejects_runtime_data_and_executables(self) -> None:
        forbidden = (
            ".env",
            "src/database_logics/steam_bot.sqlite3",
            "src/generated/profile.png",
            "tools/cloc.exe",
            ".cache/assets/avatar.jpg",
        )
        for path in forbidden:
            with self.subTest(path=path):
                self.assertIsNotNone(forbidden_reason(path))

    def test_accepts_expected_source_paths(self) -> None:
        for path in (
            "src/main.py",
            ".env.example",
            "tests/test_security_regressions.py",
        ):
            with self.subTest(path=path):
                self.assertIsNone(forbidden_reason(path))

    def test_validation_fails_closed(self) -> None:
        with self.assertRaises(SystemExit):
            validate_tracked_tree(["src/main.py", "runtime/users.db"])


if __name__ == "__main__":
    unittest.main()

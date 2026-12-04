import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.config import get_bool_env, get_optional_int_env
from src.database_logics.retention import run_retention_once
from src.telegram_logics import commands, service_notifications
from src.telegram_logics.messages import privacy_text


class ConfigParsingTest(unittest.TestCase):
    def test_optional_integer_is_preserved(self):
        with patch("src.config.get_env", return_value="-100123"):
            self.assertEqual(get_optional_int_env("CHAT_ID"), -100123)

    def test_boolean_values_are_parsed(self):
        with patch("src.config.get_env", return_value="yes"):
            self.assertTrue(get_bool_env("FEATURE"))
        with patch("src.config.get_env", return_value="false"):
            self.assertFalse(get_bool_env("FEATURE", default=True))


class PrivacyMessageTest(unittest.TestCase):
    def test_privacy_text_discloses_data_retention_and_deletion(self):
        with (
            patch(
                "src.telegram_logics.messages.get_telegram_history_retention_days",
                return_value=30,
            ),
            patch(
                "src.telegram_logics.messages.get_telegram_identity_retention_days",
                return_value=90,
            ),
            patch(
                "src.telegram_logics.messages.get_steam_profile_retention_days",
                return_value=90,
            ),
            patch(
                "src.telegram_logics.messages.get_privacy_contact",
                return_value="@operator",
            ),
            patch(
                "src.telegram_logics.messages.get_service_notifications_include_personal_data",
                return_value=False,
            ),
        ):
            text = privacy_text()

        self.assertIn("Telegram ID", text)
        self.assertIn("30 дн.", text)
        self.assertIn("/delete_me", text)
        self.assertIn("@operator", text)


class PrivacyCommandTest(unittest.IsolatedAsyncioTestCase):
    async def test_delete_me_removes_account_data(self):
        message = SimpleNamespace(
            from_user=SimpleNamespace(id=123456),
            answer=AsyncMock(),
        )
        with patch.object(
            commands.steam_user_repository,
            "delete_telegram_account_data",
            AsyncMock(return_value=4),
        ) as delete:
            await commands.handle_delete_me_command(message)

        delete.assert_awaited_once_with(123456)
        self.assertIn("Удалённых строк: 4", message.answer.await_args.args[0])

    async def test_service_notification_is_redacted_by_default(self):
        user = SimpleNamespace(
            id=123456,
            username="private-user",
            full_name="Private User",
            language_code="ru",
        )
        with (
            patch.object(
                service_notifications,
                "get_service_notifications_include_personal_data",
                return_value=False,
            ),
            patch.object(
                service_notifications,
                "send_service_log",
                AsyncMock(return_value=True),
            ) as send,
        ):
            await service_notifications.notify_new_user(SimpleNamespace(), user)

        text = send.await_args.args[1]
        self.assertNotIn("123456", text)
        self.assertNotIn("private-user", text)


class RetentionTest(unittest.IsolatedAsyncioTestCase):
    async def test_retention_uses_configured_windows(self):
        repository = SimpleNamespace(cleanup_expired_data=AsyncMock(return_value={}))
        with (
            patch(
                "src.database_logics.retention.get_telegram_history_retention_days",
                return_value=30,
            ),
            patch(
                "src.database_logics.retention.get_telegram_identity_retention_days",
                return_value=90,
            ),
            patch(
                "src.database_logics.retention.get_steam_profile_retention_days",
                return_value=120,
            ),
        ):
            await run_retention_once(repository)

        repository.cleanup_expired_data.assert_awaited_once_with(
            history_retention_days=30,
            identity_retention_days=90,
            steam_profile_retention_days=120,
        )


if __name__ == "__main__":
    unittest.main()

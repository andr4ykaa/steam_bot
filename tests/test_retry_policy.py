import unittest

from src.telegram_logics.retry_policy import is_ambiguous_failure_retry_safe


class RetryPolicyTest(unittest.TestCase):
    def test_read_edit_and_delete_methods_are_retry_safe(self):
        for method_name in (
            "GetMe",
            "GetFile",
            "EditMessageText",
            "EditMessageMedia",
            "EditMessageReplyMarkup",
            "DeleteMessage",
            "DeleteMessages",
        ):
            with self.subTest(method_name=method_name):
                self.assertTrue(is_ambiguous_failure_retry_safe(method_name))

    def test_send_and_answer_methods_are_not_retried_after_ambiguous_failure(self):
        for method_name in (
            "SendMessage",
            "SendPhoto",
            "AnswerInlineQuery",
            "AnswerCallbackQuery",
            "ForwardMessage",
            "CopyMessage",
        ):
            with self.subTest(method_name=method_name):
                self.assertFalse(is_ambiguous_failure_retry_safe(method_name))


if __name__ == "__main__":
    unittest.main()

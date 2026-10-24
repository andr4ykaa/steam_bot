import asyncio
import logging
from typing import Final

from aiogram import Bot
from aiogram.client.session.middlewares.base import (
    BaseRequestMiddleware,
    NextRequestMiddlewareType,
)
from aiogram.dispatcher.dispatcher import DEFAULT_BACKOFF_CONFIG
from aiogram.exceptions import (
    RestartingTelegram,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.methods import AnswerCallbackQuery, Response, TelegramMethod
from aiogram.methods.base import TelegramType
from aiogram.utils.backoff import Backoff, BackoffConfig

from src.telegram_logics.retry_policy import is_ambiguous_failure_retry_safe


logger = logging.getLogger(__name__)
DEFAULT_MAX_RETRIES: Final[int] = 5


class RetryRequestMiddleware(BaseRequestMiddleware):
    def __init__(
        self,
        backoff_config: BackoffConfig = DEFAULT_BACKOFF_CONFIG,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        self.backoff_config = backoff_config
        self.max_retries = max_retries

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: TelegramMethod[TelegramType],
    ) -> Response[TelegramType]:
        backoff = Backoff(config=self.backoff_config)
        retries = 0

        while True:
            retries += 1
            try:
                return await make_request(bot, method)
            except TelegramRetryAfter as error:
                if isinstance(method, AnswerCallbackQuery) or retries >= self.max_retries:
                    raise
                logger.warning(
                    "Telegram request %s rate-limited, retrying in %s sec",
                    type(method).__name__,
                    error.retry_after,
                )
                backoff.reset()
                await asyncio.sleep(error.retry_after)
            except (RestartingTelegram, TelegramNetworkError, TelegramServerError) as error:
                method_name = type(method).__name__
                if not is_ambiguous_failure_retry_safe(method_name):
                    logger.warning(
                        "Telegram request %s failed with %s; not retrying because its outcome is unknown",
                        method_name,
                        type(error).__name__,
                    )
                    raise
                if retries >= self.max_retries:
                    raise
                delay = backoff.next_delay
                logger.warning(
                    "Telegram request %s failed with %s, retrying in %.2f sec",
                    method_name,
                    type(error).__name__,
                    delay,
                )
                await asyncio.sleep(delay)

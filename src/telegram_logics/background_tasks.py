import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

from src.config import (
    get_inline_background_task_max,
    get_inline_background_tasks_per_user,
)


logger = logging.getLogger(__name__)


class BackgroundTaskRegistry:
    def __init__(
        self, max_tasks: int | None = None, max_tasks_per_key: int | None = None
    ) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._task_keys: dict[asyncio.Task[Any], str | None] = {}
        self._key_counts: dict[str, int] = {}
        self._max_tasks = (
            max_tasks if max_tasks is not None else get_inline_background_task_max()
        )
        self._max_tasks_per_key = (
            max_tasks_per_key
            if max_tasks_per_key is not None
            else get_inline_background_tasks_per_user()
        )
        self._rejected_count = 0
        self._closed = False

    def create(
        self,
        coroutine: Coroutine[Any, Any, Any],
        *,
        name: str,
        admission_key: str | None = None,
    ) -> asyncio.Task[Any] | None:
        if self._closed:
            coroutine.close()
            logger.warning(
                "Rejected background task %s because the registry is closed", name
            )
            return None
        if len(self._tasks) >= self._max_tasks:
            coroutine.close()
            self._log_rejection(name, "global limit")
            return None
        if (
            admission_key is not None
            and self._key_counts.get(admission_key, 0) >= self._max_tasks_per_key
        ):
            coroutine.close()
            self._log_rejection(name, "per-key limit")
            return None

        task = asyncio.create_task(coroutine, name=name)
        self._tasks.add(task)
        self._task_keys[task] = admission_key
        if admission_key is not None:
            self._key_counts[admission_key] = self._key_counts.get(admission_key, 0) + 1
        task.add_done_callback(self._task_done)
        return task

    def _log_rejection(self, name: str, reason: str) -> None:
        self._rejected_count += 1
        if self._rejected_count == 1 or self._rejected_count % 100 == 0:
            logger.warning(
                "Rejected background task %s because the %s was reached (rejected=%s)",
                name,
                reason,
                self._rejected_count,
            )

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        admission_key = self._task_keys.pop(task, None)
        if admission_key is not None:
            remaining = self._key_counts.get(admission_key, 1) - 1
            if remaining > 0:
                self._key_counts[admission_key] = remaining
            else:
                self._key_counts.pop(admission_key, None)
        if task.cancelled():
            return
        try:
            error = task.exception()
        except asyncio.CancelledError:
            return
        if error is not None:
            logger.exception(
                "Background task %s failed",
                task.get_name(),
                exc_info=(type(error), error, error.__traceback__),
            )

    async def close(self, timeout_seconds: float = 30.0) -> None:
        self._closed = True
        tasks = tuple(self._tasks)
        if not tasks:
            return

        _, pending = await asyncio.wait(tasks, timeout=timeout_seconds)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    @property
    def active_count(self) -> int:
        return len(self._tasks)

    def active_count_for(self, admission_key: str) -> int:
        return self._key_counts.get(admission_key, 0)


inline_background_tasks = BackgroundTaskRegistry()

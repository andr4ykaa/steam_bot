import asyncio
import hashlib
import logging
import time
import urllib.parse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from src.config import (
    get_profile_png_cache_max_items,
    get_profile_png_cache_max_mb,
    get_profile_png_cache_ttl,
    get_profile_queue_timeout_seconds,
    get_profile_rate_limit_chat_requests,
    get_profile_rate_limit_global_requests,
    get_profile_rate_limit_user_requests,
    get_profile_rate_limit_window_seconds,
    get_profile_render_concurrency,
    get_profile_render_queue_max_size,
    get_profile_render_timeout_seconds,
    get_profile_requests_per_user,
)
from src.database_logics.database import steam_user_repository
from src.steam_logics.asset_cache import asset_cache
from src.steam_logics.async_api import (
    ProfileLoadOptions,
    extract_asset_urls,
    load_steam_profile_data,
)
from src.steam_logics.cache import AsyncSingleFlight, AsyncTTLCache
from src.steam_logics.metrics import (
    async_timer,
    metric_fatal,
    metric_info,
    metric_warning,
)
from src.steam_logics.models import SteamProfileData
from src.steam_logics.profile_service import image_to_png_bytes
from src.steam_logics.renderer import ProfileRenderer

logger = logging.getLogger(__name__)


class ProfileAdmissionError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        reason: str = "concurrency",
        retry_after_seconds: int = 0,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.retry_after_seconds = max(0, retry_after_seconds)


@dataclass
class AsyncProfileResult:
    steam_id: str
    steam_api: SteamProfileData
    png_bytes: bytes


@dataclass
class _QueuedProfileJob:
    key: str
    user_input: str
    api_key: str
    force_refresh: bool
    future: asyncio.Future
    enqueued_at: float


@dataclass
class _QueueStats:
    enqueued: int = 0
    started: int = 0
    completed: int = 0
    cancelled: int = 0
    failed: int = 0
    timed_out: int = 0
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    async def increment(self, name: str) -> None:
        async with self._lock:
            setattr(self, name, getattr(self, name) + 1)

    async def snapshot(self) -> dict:
        async with self._lock:
            return {
                "enqueued": self.enqueued,
                "started": self.started,
                "completed": self.completed,
                "cancelled": self.cancelled,
                "failed": self.failed,
                "timed_out": self.timed_out,
            }


class ProfileGenerationService:
    def __init__(
        self,
        concurrency: int | None = None,
        timeout_seconds: int | None = None,
        queue_timeout_seconds: int | None = None,
        render_timeout_seconds: int | None = None,
        queue_max_size: int | None = None,
        requests_per_user: int | None = None,
        rate_limit_window_seconds: int | None = None,
        rate_limit_user_requests: int | None = None,
        rate_limit_context_requests: int | None = None,
        rate_limit_global_requests: int | None = None,
    ):
        self.concurrency = concurrency or get_profile_render_concurrency()
        self.queue_timeout_seconds = (
            queue_timeout_seconds
            if queue_timeout_seconds is not None
            else timeout_seconds
            if timeout_seconds is not None
            else get_profile_queue_timeout_seconds()
        )
        self.render_timeout_seconds = (
            render_timeout_seconds
            or timeout_seconds
            or get_profile_render_timeout_seconds()
        )
        self.timeout_seconds = self.render_timeout_seconds
        self.queue_max_size = queue_max_size or get_profile_render_queue_max_size()
        self.requests_per_user = requests_per_user or get_profile_requests_per_user()
        self.rate_limit_window_seconds = (
            rate_limit_window_seconds
            if rate_limit_window_seconds is not None
            else get_profile_rate_limit_window_seconds()
        )
        self.rate_limit_user_requests = (
            rate_limit_user_requests
            if rate_limit_user_requests is not None
            else get_profile_rate_limit_user_requests()
        )
        self.rate_limit_context_requests = (
            rate_limit_context_requests
            if rate_limit_context_requests is not None
            else get_profile_rate_limit_chat_requests()
        )
        self.rate_limit_global_requests = (
            rate_limit_global_requests
            if rate_limit_global_requests is not None
            else get_profile_rate_limit_global_requests()
        )
        self.png_cache_ttl = get_profile_png_cache_ttl()
        self._queue: asyncio.Queue[_QueuedProfileJob] = asyncio.Queue(
            maxsize=self.queue_max_size
        )
        self._workers: list[asyncio.Task] = []
        self._worker_lock = asyncio.Lock()
        self._png_cache = AsyncTTLCache(
            max_entries=get_profile_png_cache_max_items(),
            max_weight=get_profile_png_cache_max_mb() * 1024 * 1024,
            weight_func=lambda result: len(result.png_bytes),
        )
        self._singleflight = AsyncSingleFlight()
        self._queue_stats = _QueueStats()
        self._admission_lock = asyncio.Lock()
        self._requester_counts: dict[str, int] = {}
        self._rate_limit_lock = asyncio.Lock()
        self._global_request_times: deque[float] = deque()
        self._user_request_times: dict[str, deque[float]] = {}
        self._context_request_times: dict[str, deque[float]] = {}
        self._rate_limit_accepted = 0
        self._rate_limit_rejected = {
            "user": 0,
            "context": 0,
            "global": 0,
        }
        self._next_rate_limit_sweep = 0.0
        self._render_executor = ThreadPoolExecutor(
            max_workers=self.concurrency,
            thread_name_prefix="profile-render",
        )
        self._closed = False

    async def generate_png_bytes(
        self,
        user_input: str,
        api_key: str,
        force_refresh: bool = False,
        requester_key: str | None = None,
        context_key: str | None = None,
    ) -> AsyncProfileResult:
        if self._closed:
            raise RuntimeError("Profile generation service is closed")
        await self._admit_requester(requester_key)
        try:
            await self._admit_rate_limit(requester_key, context_key)
            singleflight_key = self._make_singleflight_key(
                user_input, api_key, force_refresh
            )
            return await self._singleflight.do(
                singleflight_key,
                lambda: self._enqueue_generation(
                    singleflight_key, user_input, api_key, force_refresh
                ),
            )
        finally:
            await self._release_requester(requester_key)

    async def _admit_requester(self, requester_key: str | None) -> None:
        if requester_key is None:
            return
        async with self._admission_lock:
            active = self._requester_counts.get(requester_key, 0)
            if active >= self.requests_per_user:
                raise ProfileAdmissionError(
                    "Too many concurrent profile requests",
                    reason="concurrency",
                )
            self._requester_counts[requester_key] = active + 1

    @staticmethod
    def _prune_window(
        timestamps: deque[float], now: float, window_seconds: int
    ) -> None:
        cutoff = now - window_seconds
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

    def _sweep_rate_limit_keys(self, now: float) -> None:
        if now < self._next_rate_limit_sweep:
            return
        self._next_rate_limit_sweep = now + self.rate_limit_window_seconds
        for windows in (self._user_request_times, self._context_request_times):
            for key, timestamps in tuple(windows.items()):
                self._prune_window(
                    timestamps, now, self.rate_limit_window_seconds
                )
                if not timestamps:
                    windows.pop(key, None)

    async def _admit_rate_limit(
        self, requester_key: str | None, context_key: str | None
    ) -> None:
        if self.rate_limit_window_seconds <= 0:
            return

        now = time.monotonic()
        async with self._rate_limit_lock:
            self._sweep_rate_limit_keys(now)
            self._prune_window(
                self._global_request_times,
                now,
                self.rate_limit_window_seconds,
            )
            user_times = None
            if requester_key is not None:
                user_times = self._user_request_times.setdefault(
                    requester_key, deque()
                )
                self._prune_window(
                    user_times, now, self.rate_limit_window_seconds
                )
            context_times = None
            if context_key is not None:
                context_times = self._context_request_times.setdefault(
                    context_key, deque()
                )
                self._prune_window(
                    context_times, now, self.rate_limit_window_seconds
                )

            checks = (
                ("global", self._global_request_times, self.rate_limit_global_requests),
                ("user", user_times, self.rate_limit_user_requests),
                ("context", context_times, self.rate_limit_context_requests),
            )
            for scope, timestamps, limit in checks:
                if timestamps is None or limit <= 0 or len(timestamps) < limit:
                    continue
                retry_after = max(
                    1,
                    int(
                        self.rate_limit_window_seconds
                        - (now - timestamps[0])
                    )
                    + 1,
                )
                self._rate_limit_rejected[scope] += 1
                metric_warning(
                    "queue.rate_limited",
                    scope=scope,
                    retry_after_seconds=retry_after,
                )
                raise ProfileAdmissionError(
                    f"Profile request rate limit exceeded ({scope})",
                    reason=f"rate_limit_{scope}",
                    retry_after_seconds=retry_after,
                )

            self._global_request_times.append(now)
            if user_times is not None:
                user_times.append(now)
            if context_times is not None:
                context_times.append(now)
            self._rate_limit_accepted += 1

    async def _release_requester(self, requester_key: str | None) -> None:
        if requester_key is None:
            return
        async with self._admission_lock:
            remaining = self._requester_counts.get(requester_key, 1) - 1
            if remaining > 0:
                self._requester_counts[requester_key] = remaining
            else:
                self._requester_counts.pop(requester_key, None)

    async def _enqueue_generation(
        self,
        key: str,
        user_input: str,
        api_key: str,
        force_refresh: bool,
    ) -> AsyncProfileResult:
        await self._ensure_workers()
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        job = _QueuedProfileJob(
            key=key,
            user_input=user_input,
            api_key=api_key,
            force_refresh=force_refresh,
            future=future,
            enqueued_at=time.perf_counter(),
        )

        try:
            await asyncio.wait_for(
                self._queue.put(job), timeout=self.queue_timeout_seconds
            )
        except asyncio.TimeoutError:
            await self._queue_stats.increment("timed_out")
            metric_warning(
                "queue.enqueue_timeout",
                input=user_input,
                queue_size=self._queue.qsize(),
            )
            raise

        await self._queue_stats.increment("enqueued")
        metric_info("queue.enqueued", input=user_input, queue_size=self._queue.qsize())

        try:
            return await future
        except asyncio.CancelledError:
            future.cancel()
            await self._queue_stats.increment("cancelled")
            metric_warning(
                "queue.job_cancelled", input=user_input, queue_size=self._queue.qsize()
            )
            raise

    async def _ensure_workers(self) -> None:
        async with self._worker_lock:
            self._workers = [worker for worker in self._workers if not worker.done()]
            while len(self._workers) < self.concurrency:
                worker_id = len(self._workers) + 1
                worker = asyncio.create_task(
                    self._worker(worker_id), name=f"profile-worker-{worker_id}"
                )
                worker.add_done_callback(
                    lambda completed_worker, wid=worker_id: self._log_worker_done(
                        wid, completed_worker
                    )
                )
                self._workers.append(worker)

    def _log_worker_done(self, worker_id: int, worker: asyncio.Task) -> None:
        if worker.cancelled():
            return

        error = worker.exception()
        if not error:
            return

        metric_fatal(
            "queue.worker_crashed", worker=worker_id, error=type(error).__name__
        )
        logger.error(
            "Profile generation worker %s crashed",
            worker_id,
            exc_info=(type(error), error, error.__traceback__),
        )

    async def _worker(self, worker_id: int) -> None:
        while True:
            job = None
            try:
                job = await self._queue.get()
                if job.future.cancelled():
                    await self._queue_stats.increment("cancelled")
                    continue

                await self._queue_stats.increment("started")
                wait_ms = int((time.perf_counter() - job.enqueued_at) * 1000)
                metric_info(
                    "queue.started",
                    input=job.user_input,
                    worker=worker_id,
                    wait_ms=wait_ms,
                )
                await self._run_queue_job(job, worker_id)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                await self._queue_stats.increment("failed")
                metric_fatal(
                    "queue.worker_loop_failed",
                    worker=worker_id,
                    error=type(error).__name__,
                )
                logger.exception("Profile generation worker loop failed")
                if job and not job.future.done():
                    job.future.set_exception(error)
            finally:
                if job is not None:
                    self._queue.task_done()

    async def _run_queue_job(self, job: _QueuedProfileJob, worker_id: int) -> None:
        render_task = asyncio.create_task(self._run_profile_generation(job))

        try:
            done, _ = await asyncio.wait(
                {render_task}, timeout=self.render_timeout_seconds
            )
            if not done:
                await self._queue_stats.increment("timed_out")
                if not job.future.done():
                    job.future.set_exception(TimeoutError())
                metric_warning(
                    "queue.job_timeout", input=job.user_input, worker=worker_id
                )

                # A running ThreadPoolExecutor callable cannot be cancelled. Keep this
                # worker occupied until it really finishes so timed-out renders cannot
                # pile up behind the executor's bounded set of threads.
                try:
                    await render_task
                except asyncio.CancelledError:
                    if not render_task.done():
                        render_task.cancel()
                    raise
                except Exception as error:
                    metric_warning(
                        "queue.timed_out_render_failed",
                        input=job.user_input,
                        worker=worker_id,
                        error=type(error).__name__,
                    )
                return

            result = render_task.result()
        except asyncio.CancelledError:
            await self._queue_stats.increment("cancelled")
            if not render_task.done():
                render_task.cancel()
            if not job.future.done():
                job.future.cancel()
                metric_warning(
                    "queue.worker_cancelled", input=job.user_input, worker=worker_id
                )
            else:
                metric_warning(
                    "queue.render_cancelled", input=job.user_input, worker=worker_id
                )
            # Cancellation must propagate so close() can join the worker.
            # Suppressing it when job.future is already done deadlocks shutdown.
            raise
        except Exception as error:
            await self._queue_stats.increment("failed")
            if not job.future.done():
                job.future.set_exception(error)
            metric_warning(
                "queue.render_failed",
                input=job.user_input,
                worker=worker_id,
                error=type(error).__name__,
            )
            return

        await self._queue_stats.increment("completed")
        if not job.future.done():
            job.future.set_result(result)

    async def _run_profile_generation(
        self, job: _QueuedProfileJob
    ) -> AsyncProfileResult:
        async with async_timer("profile.generate", input=job.user_input):
            return await self._generate_png_bytes(
                job.user_input, job.api_key, job.force_refresh
            )

    @staticmethod
    def _make_singleflight_key(
        user_input: str, api_key: str, force_refresh: bool = False
    ) -> str:
        normalized_input = ProfileGenerationService._normalize_user_input(user_input)
        api_key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]
        mode = "force" if force_refresh else "cached"
        return f"profile_render:{mode}:{api_key_hash}:{normalized_input}"

    @staticmethod
    def _normalize_user_input(user_input: str) -> str:
        value = (user_input or "").strip().rstrip("/")
        parsed = urllib.parse.urlparse(value)
        if parsed.netloc:
            path_parts = [part for part in parsed.path.split("/") if part]
            if len(path_parts) >= 2 and path_parts[-2].lower() in {"id", "profiles"}:
                return f"{path_parts[-2].lower()}/{path_parts[-1].lower()}"
            if path_parts:
                return path_parts[-1].lower()
        return value.lower()

    async def _generate_png_bytes(
        self,
        user_input: str,
        api_key: str,
        force_refresh: bool = False,
    ) -> AsyncProfileResult:
        async with async_timer("profile.api_html", input=user_input):
            profile = await load_steam_profile_data(
                api_key,
                user_input,
                options=ProfileLoadOptions(force_refresh=force_refresh),
            )
            cache_key = f"profile_png:{profile.steam_id}"

        async def render() -> AsyncProfileResult:
            png_bytes = await self._render_png_bytes(profile)
            return AsyncProfileResult(
                steam_id=profile.steam_id, steam_api=profile, png_bytes=png_bytes
            )

        if force_refresh:
            async with async_timer(
                "render.png_cache_bypass", steam_id=profile.steam_id
            ):
                return await render()

        async with async_timer("render.png_cache", steam_id=profile.steam_id):
            return await self._png_cache.get_or_set(
                cache_key, self.png_cache_ttl, render
            )

    async def _render_png_bytes(self, profile: SteamProfileData) -> bytes:
        started_at = time.perf_counter()
        async with async_timer("render.total", steam_id=profile.steam_id):
            asset_bytes = await self._prefetch_assets(profile)

            def bytes_loader(url: str) -> bytes:
                return asset_bytes.get(url, b"")

            def render_and_encode() -> bytes:
                image = ProfileRenderer(
                    profile, bytes_loader=bytes_loader
                ).generate_profile()
                return image_to_png_bytes(image)

            async with async_timer("render.pil", steam_id=profile.steam_id):
                loop = asyncio.get_running_loop()
                png_bytes = await loop.run_in_executor(
                    self._render_executor, render_and_encode
                )

        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        await steam_user_repository.mark_successful_render(profile.steam_id, elapsed_ms)
        return png_bytes

    async def _prefetch_assets(self, profile: SteamProfileData) -> dict[str, bytes]:
        async with async_timer("assets.prefetch", steam_id=profile.steam_id):
            urls = extract_asset_urls(profile)
            if not urls:
                return {}

            return await asset_cache.get_many(urls)

    async def png_cache_snapshot(self) -> dict:
        return await self._png_cache.snapshot()

    async def singleflight_snapshot(self) -> dict:
        return await self._singleflight.snapshot()

    async def queue_snapshot(self) -> dict:
        stats = await self._queue_stats.snapshot()
        async with self._admission_lock:
            admitted_requesters = len(self._requester_counts)
            admitted_requests = sum(self._requester_counts.values())
        async with self._rate_limit_lock:
            rate_limit = {
                "window_seconds": self.rate_limit_window_seconds,
                "user_limit": self.rate_limit_user_requests,
                "context_limit": self.rate_limit_context_requests,
                "global_limit": self.rate_limit_global_requests,
                "accepted": self._rate_limit_accepted,
                "rejected_user": self._rate_limit_rejected["user"],
                "rejected_context": self._rate_limit_rejected["context"],
                "rejected_global": self._rate_limit_rejected["global"],
                "active_user_windows": len(self._user_request_times),
                "active_context_windows": len(self._context_request_times),
            }
        return {
            "size": self._queue.qsize(),
            "max_size": self.queue_max_size,
            "workers": len([worker for worker in self._workers if not worker.done()]),
            "queue_timeout_seconds": self.queue_timeout_seconds,
            "render_timeout_seconds": self.render_timeout_seconds,
            "requests_per_user": self.requests_per_user,
            "admitted_requesters": admitted_requesters,
            "admitted_requests": admitted_requests,
            "rate_limit": rate_limit,
            **stats,
        }

    async def clear_png_cache(self) -> None:
        await self._png_cache.clear()

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for worker in self._workers:
            worker.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        while True:
            try:
                job = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if not job.future.done():
                job.future.cancel()
            self._queue.task_done()
        await asyncio.to_thread(
            self._render_executor.shutdown, wait=True, cancel_futures=True
        )


AsyncProfileRenderer = ProfileGenerationService


_default_renderer: ProfileGenerationService | None = None


def get_default_async_renderer() -> ProfileGenerationService:
    global _default_renderer
    if _default_renderer is None:
        _default_renderer = ProfileGenerationService()
    return _default_renderer


async def generate_profile_png_bytes_async(
    user_input: str,
    api_key: str,
) -> tuple[str, SteamProfileData, bytes]:
    result = await get_default_async_renderer().generate_png_bytes(user_input, api_key)
    return result.steam_id, result.steam_api, result.png_bytes

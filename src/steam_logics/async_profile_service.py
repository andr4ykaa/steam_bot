import asyncio
import hashlib
import time
import urllib.parse
from dataclasses import dataclass

from src.config import (
    get_profile_png_cache_ttl,
    get_profile_render_concurrency,
    get_profile_render_queue_max_size,
    get_profile_render_timeout_seconds,
)
from src.steam_logics.api import API_KEY, STEAM_ID, SteamAPI
from src.steam_logics.async_api import create_async_steam_api, extract_asset_urls
from src.steam_logics.asset_cache import asset_cache
from src.steam_logics.cache import AsyncSingleFlight, AsyncTTLCache
from src.steam_logics.metrics import async_timer, metric_info, metric_warning
from src.steam_logics.profile_service import image_to_png_bytes
from src.steam_logics.renderer import ProfileRenderer
from src.database_logics.database import steam_user_repository


@dataclass
class AsyncProfileResult:
    steam_id: str
    steam_api: SteamAPI
    png_bytes: bytes


@dataclass
class _QueuedProfileJob:
    key: str
    user_input: str
    api_key: str
    force_refresh: bool
    future: asyncio.Future
    enqueued_at: float


class AsyncProfileRenderer:
    def __init__(
        self,
        concurrency: int | None = None,
        timeout_seconds: int | None = None,
        queue_max_size: int | None = None,
    ):
        self.concurrency = concurrency or get_profile_render_concurrency()
        self.timeout_seconds = timeout_seconds or get_profile_render_timeout_seconds()
        self.queue_max_size = queue_max_size or get_profile_render_queue_max_size()
        self.png_cache_ttl = get_profile_png_cache_ttl()
        self._queue: asyncio.Queue[_QueuedProfileJob] = asyncio.Queue(maxsize=self.queue_max_size)
        self._workers: list[asyncio.Task] = []
        self._worker_lock = asyncio.Lock()
        self._png_cache = AsyncTTLCache()
        self._singleflight = AsyncSingleFlight()
        self._queue_stats = {
            "enqueued": 0,
            "started": 0,
            "completed": 0,
            "cancelled": 0,
            "failed": 0,
            "timed_out": 0,
        }

    async def generate_png_bytes(
        self,
        user_input: str = STEAM_ID,
        api_key: str = API_KEY,
        force_refresh: bool = False,
    ) -> AsyncProfileResult:
        singleflight_key = self._make_singleflight_key(user_input, api_key, force_refresh)
        return await self._singleflight.do(
            singleflight_key,
            lambda: self._enqueue_generation(singleflight_key, user_input, api_key, force_refresh),
        )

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
        deadline = loop.time() + self.timeout_seconds

        try:
            await asyncio.wait_for(self._queue.put(job), timeout=self.timeout_seconds)
        except asyncio.TimeoutError:
            self._queue_stats["timed_out"] += 1
            metric_warning("queue.enqueue_timeout", input=user_input, queue_size=self._queue.qsize())
            raise

        self._queue_stats["enqueued"] += 1
        metric_info("queue.enqueued", input=user_input, queue_size=self._queue.qsize())

        timeout_left = max(0.001, deadline - loop.time())
        try:
            return await asyncio.wait_for(future, timeout=timeout_left)
        except asyncio.TimeoutError:
            self._queue_stats["timed_out"] += 1
            future.cancel()
            metric_warning("queue.job_timeout", input=user_input, queue_size=self._queue.qsize())
            raise
        except asyncio.CancelledError:
            future.cancel()
            self._queue_stats["cancelled"] += 1
            metric_warning("queue.job_cancelled", input=user_input, queue_size=self._queue.qsize())
            raise

    async def _ensure_workers(self) -> None:
        async with self._worker_lock:
            self._workers = [worker for worker in self._workers if not worker.done()]
            while len(self._workers) < self.concurrency:
                worker_id = len(self._workers) + 1
                self._workers.append(asyncio.create_task(self._worker(worker_id)))

    async def _worker(self, worker_id: int) -> None:
        while True:
            job = await self._queue.get()
            try:
                if job.future.cancelled():
                    self._queue_stats["cancelled"] += 1
                    continue

                self._queue_stats["started"] += 1
                wait_ms = int((time.perf_counter() - job.enqueued_at) * 1000)
                metric_info("queue.started", input=job.user_input, worker=worker_id, wait_ms=wait_ms)
                await self._run_queue_job(job, worker_id)
            finally:
                self._queue.task_done()

    async def _run_queue_job(self, job: _QueuedProfileJob, worker_id: int) -> None:
        render_task = asyncio.create_task(self._run_profile_generation(job))

        def cancel_render_when_waiter_is_done(waiter: asyncio.Future) -> None:
            if waiter.cancelled() and not render_task.done():
                render_task.cancel()

        job.future.add_done_callback(cancel_render_when_waiter_is_done)

        try:
            result = await render_task
        except asyncio.CancelledError:
            self._queue_stats["cancelled"] += 1
            if not job.future.done():
                job.future.cancel()
                render_task.cancel()
                metric_warning("queue.worker_cancelled", input=job.user_input, worker=worker_id)
                raise
            metric_warning("queue.render_cancelled", input=job.user_input, worker=worker_id)
            return
        except Exception as error:
            self._queue_stats["failed"] += 1
            if not job.future.done():
                job.future.set_exception(error)
            metric_warning("queue.render_failed", input=job.user_input, worker=worker_id, error=type(error).__name__)
            return

        self._queue_stats["completed"] += 1
        if not job.future.done():
            job.future.set_result(result)

    async def _run_profile_generation(self, job: _QueuedProfileJob) -> AsyncProfileResult:
        async with async_timer("profile.generate", input=job.user_input):
            return await self._generate_png_bytes(job.user_input, job.api_key, job.force_refresh)

    @staticmethod
    def _make_singleflight_key(user_input: str, api_key: str, force_refresh: bool = False) -> str:
        normalized_input = AsyncProfileRenderer._normalize_user_input(user_input)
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
            steam_api = await create_async_steam_api(api_key, user_input)
            cache_key = f"profile_png:{steam_api.steam_id}"

        async def render() -> AsyncProfileResult:
            png_bytes = await self._render_png_bytes(steam_api)
            return AsyncProfileResult(steam_id=steam_api.steam_id, steam_api=steam_api, png_bytes=png_bytes)

        if force_refresh:
            async with async_timer("render.png_cache_bypass", steam_id=steam_api.steam_id):
                return await render()

        async with async_timer("render.png_cache", steam_id=steam_api.steam_id):
            return await self._png_cache.get_or_set(cache_key, self.png_cache_ttl, render)

    async def _render_png_bytes(self, steam_api: SteamAPI) -> bytes:
        started_at = time.perf_counter()
        async with async_timer("render.total", steam_id=steam_api.steam_id):
            asset_bytes = await self._prefetch_assets(steam_api)

            def bytes_loader(url: str) -> bytes:
                return asset_bytes.get(url, b"")

            async with async_timer("render.pil", steam_id=steam_api.steam_id):
                image = await asyncio.to_thread(ProfileRenderer(steam_api, bytes_loader=bytes_loader).generate_profile)

            png_bytes = await asyncio.to_thread(image_to_png_bytes, image)

        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        await steam_user_repository.mark_successful_render(steam_api.steam_id, elapsed_ms)
        return png_bytes

    async def _prefetch_assets(self, steam_api: SteamAPI) -> dict[str, bytes]:
        async with async_timer("assets.prefetch", steam_id=steam_api.steam_id):
            urls = extract_asset_urls(steam_api)
            if not urls:
                return {}

            return await asset_cache.get_many(urls)

    async def png_cache_snapshot(self) -> dict:
        return await self._png_cache.snapshot()

    async def singleflight_snapshot(self) -> dict:
        return await self._singleflight.snapshot()

    async def queue_snapshot(self) -> dict:
        return {
            "size": self._queue.qsize(),
            "max_size": self.queue_max_size,
            "workers": len([worker for worker in self._workers if not worker.done()]),
            **self._queue_stats,
        }

    async def clear_png_cache(self) -> None:
        await self._png_cache.clear()

    async def close(self) -> None:
        for worker in self._workers:
            worker.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()


_default_renderer: AsyncProfileRenderer | None = None


def get_default_async_renderer() -> AsyncProfileRenderer:
    global _default_renderer
    if _default_renderer is None:
        _default_renderer = AsyncProfileRenderer()
    return _default_renderer


async def generate_profile_png_bytes_async(
    user_input: str = STEAM_ID,
    api_key: str = API_KEY,
) -> tuple[str, SteamAPI, bytes]:
    result = await get_default_async_renderer().generate_png_bytes(user_input, api_key)
    return result.steam_id, result.steam_api, result.png_bytes

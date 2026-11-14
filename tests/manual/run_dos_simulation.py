"""Controlled local DoS/backpressure simulation for SteamPicBot.

This script never contacts Steam, Telegram, Daybreak, PostgreSQL, or any other
network service.  It replaces profile generation with a bounded async mock and
measures queue/task behavior for unique versus duplicate synthetic Steam IDs.
"""

# The path bootstrap intentionally splits imports when this file is run directly.
# ruff: noqa: I001

from __future__ import annotations

import argparse
import asyncio
import gc
import json
import logging
import statistics
import sys
import time
import tracemalloc
from dataclasses import asdict, dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.steam_logics.async_profile_service import (
    AsyncProfileResult,
    ProfileAdmissionError,
    ProfileGenerationService,
)
from src.telegram_logics.background_tasks import BackgroundTaskRegistry


MAX_REQUESTS = 5_000
MAX_RENDER_DELAY_MS = 2_000
MAX_PNG_KB = 64


try:
    import psutil
except ImportError:  # Optional: tracemalloc remains available.
    psutil = None


@dataclass
class ScenarioResult:
    scenario: str
    requests: int
    unique_inputs: int
    elapsed_seconds: float
    completed: int
    admission_rejected: int
    queue_timeouts: int
    unexpected_errors: int
    peak_background_tasks: int
    peak_queue_size: int
    max_active_renders: int
    render_calls: int
    latency_p50_ms: float
    latency_p95_ms: float
    latency_p99_ms: float
    tracemalloc_peak_mb: float
    rss_start_mb: float | None
    rss_peak_mb: float | None
    rss_end_mb: float | None
    lingering_background_tasks: int
    queue_snapshot: dict
    singleflight_snapshot: dict


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * percentile)))
    return ordered[index]


def _rss_mb() -> float | None:
    if psutil is None:
        return None
    return psutil.Process().memory_info().rss / (1024 * 1024)


def _synthetic_ids(count: int) -> list[str]:
    base = 76_561_198_000_000_000
    return [str(base + index) for index in range(count)]


async def _run_scenario(
    *,
    scenario: str,
    request_count: int,
    unique_count: int,
    render_concurrency: int,
    queue_size: int,
    queue_timeout_ms: int,
    render_delay_ms: int,
    png_kb: int,
    user_count: int,
    requests_per_user: int,
    max_seconds: float,
) -> ScenarioResult:
    service = ProfileGenerationService(
        concurrency=render_concurrency,
        queue_timeout_seconds=queue_timeout_ms / 1000,
        render_timeout_seconds=max(1.0, render_delay_ms / 1000 * 5),
        queue_max_size=queue_size,
        requests_per_user=requests_per_user,
    )
    registry = BackgroundTaskRegistry(
        max_tasks=100, max_tasks_per_key=requests_per_user
    )
    ids = _synthetic_ids(max(1, unique_count))
    payload = b"P" * (png_kb * 1024)

    active_renders = 0
    max_active_renders = 0
    render_calls = 0
    completed = 0
    admission_rejected = 0
    queue_timeouts = 0
    unexpected_errors = 0
    latencies_ms: list[float] = []
    finished = asyncio.Event()

    async def fake_generate(
        user_input: str,
        _api_key: str,
        force_refresh: bool = False,
    ) -> AsyncProfileResult:
        nonlocal active_renders, max_active_renders, render_calls
        render_calls += 1
        active_renders += 1
        max_active_renders = max(max_active_renders, active_renders)
        try:
            await asyncio.sleep(render_delay_ms / 1000)
            return AsyncProfileResult(
                steam_id=user_input,
                steam_api=None,
                png_bytes=payload,
            )
        finally:
            active_renders -= 1

    service._generate_png_bytes = fake_generate

    async def request(index: int) -> None:
        nonlocal completed, admission_rejected, queue_timeouts, unexpected_errors
        if scenario == "duplicate":
            profile_input = ids[0]
        else:
            profile_input = ids[index % len(ids)]
        started = time.perf_counter()
        try:
            await service.generate_png_bytes(
                profile_input,
                "mock-api-key",
                requester_key=f"telegram-user-{index % user_count}",
            )
            completed += 1
        except ProfileAdmissionError:
            admission_rejected += 1
        except TimeoutError:
            queue_timeouts += 1
        except Exception:  # noqa: BLE001 - the harness counts all unexpected failures.
            unexpected_errors += 1
        finally:
            latencies_ms.append((time.perf_counter() - started) * 1000)
            if (
                completed + admission_rejected + queue_timeouts + unexpected_errors
                == request_count
            ):
                finished.set()

    rss_start = _rss_mb()
    rss_peak = rss_start
    peak_background_tasks = 0
    peak_queue_size = 0
    started_at = time.perf_counter()
    tracemalloc.start()

    for index in range(request_count):
        admission_key = f"telegram-user-{index % user_count}"
        task = registry.create(
            request(index),
            name=f"dos-sim-{scenario}-{index}",
            admission_key=admission_key,
        )
        if task is None:
            admission_rejected += 1
    if (
        completed + admission_rejected + queue_timeouts + unexpected_errors
        == request_count
    ):
        finished.set()
    peak_background_tasks = registry.active_count

    async def sample() -> None:
        nonlocal peak_background_tasks, peak_queue_size, rss_peak
        while not finished.is_set():
            peak_background_tasks = max(peak_background_tasks, registry.active_count)
            snapshot = await service.queue_snapshot()
            peak_queue_size = max(peak_queue_size, snapshot["size"])
            current_rss = _rss_mb()
            if current_rss is not None:
                rss_peak = max(rss_peak or current_rss, current_rss)
            await asyncio.sleep(0.005)

    sampler = asyncio.create_task(sample(), name=f"dos-sim-sampler-{scenario}")
    try:
        await asyncio.wait_for(finished.wait(), timeout=max_seconds)
    finally:
        sampler.cancel()
        await asyncio.gather(sampler, return_exceptions=True)
        await registry.close(timeout_seconds=1.0)
        queue_snapshot = await service.queue_snapshot()
        singleflight_snapshot = await service.singleflight_snapshot()
        await service.close()

    elapsed = time.perf_counter() - started_at
    _, traced_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_end = _rss_mb()

    return ScenarioResult(
        scenario=scenario,
        requests=request_count,
        unique_inputs=len(set(ids[: min(unique_count, request_count)]))
        if scenario == "unique"
        else 1,
        elapsed_seconds=round(elapsed, 3),
        completed=completed,
        admission_rejected=admission_rejected,
        queue_timeouts=queue_timeouts,
        unexpected_errors=unexpected_errors,
        peak_background_tasks=peak_background_tasks,
        peak_queue_size=peak_queue_size,
        max_active_renders=max_active_renders,
        render_calls=render_calls,
        latency_p50_ms=round(statistics.median(latencies_ms), 2)
        if latencies_ms
        else 0.0,
        latency_p95_ms=round(_percentile(latencies_ms, 0.95), 2),
        latency_p99_ms=round(_percentile(latencies_ms, 0.99), 2),
        tracemalloc_peak_mb=round(traced_peak / (1024 * 1024), 2),
        rss_start_mb=round(rss_start, 2) if rss_start is not None else None,
        rss_peak_mb=round(rss_peak, 2) if rss_peak is not None else None,
        rss_end_mb=round(rss_end, 2) if rss_end is not None else None,
        lingering_background_tasks=registry.active_count,
        queue_snapshot=queue_snapshot,
        singleflight_snapshot=singleflight_snapshot,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=500)
    parser.add_argument("--unique-ids", type=int, default=500)
    parser.add_argument("--render-concurrency", type=int, default=3)
    parser.add_argument("--queue-size", type=int, default=100)
    parser.add_argument("--queue-timeout-ms", type=int, default=50)
    parser.add_argument("--render-delay-ms", type=int, default=25)
    parser.add_argument("--png-kb", type=int, default=16)
    parser.add_argument("--users", type=int, default=1)
    parser.add_argument("--requests-per-user", type=int, default=3)
    parser.add_argument("--max-seconds", type=float, default=30.0)
    parser.add_argument(
        "--scenario",
        choices=("unique", "duplicate", "both"),
        default="both",
    )
    return parser.parse_args()


def _validate_args(args: argparse.Namespace) -> None:
    if not 1 <= args.requests <= MAX_REQUESTS:
        raise SystemExit(f"--requests must be between 1 and {MAX_REQUESTS}")
    if not 1 <= args.unique_ids <= args.requests:
        raise SystemExit("--unique-ids must be between 1 and --requests")
    if not 1 <= args.render_concurrency <= 64:
        raise SystemExit("--render-concurrency must be between 1 and 64")
    if not 1 <= args.queue_size <= MAX_REQUESTS:
        raise SystemExit(f"--queue-size must be between 1 and {MAX_REQUESTS}")
    if not 1 <= args.queue_timeout_ms <= 10_000:
        raise SystemExit("--queue-timeout-ms must be between 1 and 10000")
    if not 0 <= args.render_delay_ms <= MAX_RENDER_DELAY_MS:
        raise SystemExit(
            f"--render-delay-ms must be between 0 and {MAX_RENDER_DELAY_MS}"
        )
    if not 0 <= args.png_kb <= MAX_PNG_KB:
        raise SystemExit(f"--png-kb must be between 0 and {MAX_PNG_KB}")
    if not 1 <= args.users <= args.requests:
        raise SystemExit("--users must be between 1 and --requests")
    if not 1 <= args.requests_per_user <= 100:
        raise SystemExit("--requests-per-user must be between 1 and 100")
    if not 1 <= args.max_seconds <= 120:
        raise SystemExit("--max-seconds must be between 1 and 120")


async def _main() -> None:
    args = _parse_args()
    _validate_args(args)
    logging.getLogger("steam_bot").setLevel(logging.CRITICAL)
    scenarios = ("unique", "duplicate") if args.scenario == "both" else (args.scenario,)
    results = []
    for scenario in scenarios:
        result = await _run_scenario(
            scenario=scenario,
            request_count=args.requests,
            unique_count=args.unique_ids,
            render_concurrency=args.render_concurrency,
            queue_size=args.queue_size,
            queue_timeout_ms=args.queue_timeout_ms,
            render_delay_ms=args.render_delay_ms,
            png_kb=args.png_kb,
            user_count=args.users,
            requests_per_user=args.requests_per_user,
            max_seconds=args.max_seconds,
        )
        results.append(asdict(result))
        gc.collect()

    print(json.dumps({"network_used": False, "results": results}, indent=2))


if __name__ == "__main__":
    asyncio.run(_main())

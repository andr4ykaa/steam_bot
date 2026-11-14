"""Bounded real-Pillow RSS check with deterministic in-memory assets.

This is intentionally a local/staging gate rather than a unit test.  It decodes,
resizes and composites actual PNG data through ``ProfileRenderer`` while forcing
unique cache keys.  No network, Steam, Telegram, Daybreak or database is used.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _make_png() -> bytes:
    image = Image.new("RGB", (2048, 1024), (37, 83, 149))
    output = BytesIO()
    image.save(output, format="PNG", optimize=False)
    image.close()
    return output.getvalue()


def _profile(index: int):
    from src.steam_logics.models import BanStatus, SteamProfileData

    return SteamProfileData(
        steam_id=f"7656119{index:010d}",
        personaname=f"RSS fixture {index}",
        realname="",
        location="",
        location_country_code="",
        location_flag_url="",
        profile_summary_segments=[{"type": "text", "text": "bounded RSS check"}],
        online_status=1,
        timecreated_timestamp=1_700_000_000,
        avatar_url=f"https://cdn.steamstatic.com/rss/avatar-{index}.png",
        profile_background_url=(
            f"https://cdn.steamstatic.com/rss/background-{index}.png"
        ),
        featured_badge=None,
        ban_status=BanStatus(),
        games_count=0,
        last_logoff_timestamp=None,
        level=42,
        recent_games=[],
        recent_total_text="",
    )


def _render_once(index: int, payload: bytes) -> None:
    from src.steam_logics.renderer import ProfileRenderer

    renderer = ProfileRenderer(_profile(index), bytes_loader=lambda _url: payload)
    rendered = renderer.generate_profile()
    rendered.load()
    rendered.close()
    if renderer.background is not None:
        renderer.background.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=80)
    parser.add_argument("--cache-mb", type=int, default=64)
    parser.add_argument("--max-peak-growth-mb", type=float, default=192.0)
    parser.add_argument("--max-final-growth-mb", type=float, default=128.0)
    args = parser.parse_args()

    if args.iterations < 1 or args.iterations > 500:
        parser.error("--iterations must be between 1 and 500")
    if args.cache_mb < 1 or args.cache_mb > 512:
        parser.error("--cache-mb must be between 1 and 512")

    try:
        import psutil
    except ImportError:
        print("psutil is required for this staging gate", file=sys.stderr)
        return 2

    os.environ["RENDER_IMAGE_CACHE_ITEMS"] = "512"
    os.environ["RENDER_IMAGE_CACHE_MAX_MB"] = str(args.cache_mb)

    from src.steam_logics.renderer import get_renderer_cache_snapshot

    process = psutil.Process()
    payload = _make_png()

    _render_once(-1, payload)
    gc.collect()
    baseline = process.memory_info().rss
    peak = baseline

    for index in range(args.iterations):
        _render_once(index, payload)
        if index % 5 == 0:
            gc.collect()
        peak = max(peak, process.memory_info().rss)

    gc.collect()
    final = process.memory_info().rss
    cache = get_renderer_cache_snapshot()
    mib = 1024 * 1024
    result = {
        "iterations": args.iterations,
        "asset_bytes": len(payload),
        "cache_limit_mb": args.cache_mb,
        "cache_image_bytes": cache["image_bytes"],
        "baseline_rss_mb": round(baseline / mib, 2),
        "peak_rss_mb": round(peak / mib, 2),
        "final_rss_mb": round(final / mib, 2),
        "peak_growth_mb": round((peak - baseline) / mib, 2),
        "final_growth_mb": round((final - baseline) / mib, 2),
        "max_peak_growth_mb": args.max_peak_growth_mb,
        "max_final_growth_mb": args.max_final_growth_mb,
    }
    result["passed"] = (
        cache["image_bytes"] <= args.cache_mb * mib
        and result["peak_growth_mb"] <= args.max_peak_growth_mb
        and result["final_growth_mb"] <= args.max_final_growth_mb
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

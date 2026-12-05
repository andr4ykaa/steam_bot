import asyncio
import time
from dataclasses import dataclass

from src.config import (
    get_steam_cache_bans_ttl,
    get_steam_cache_games_ttl,
    get_steam_cache_html_ttl,
    get_steam_cache_level_ttl,
    get_steam_cache_recent_ttl,
    get_steam_cache_resolve_ttl,
    get_steam_cache_summary_ttl,
)
from src.steam_logics.api import SteamAPI
from src.steam_logics.cache import steam_data_cache
from src.steam_logics.http_client import async_get_json, async_get_text
from src.steam_logics.metrics import async_timer, metric_info, metric_warning
from src.steam_logics.models import SteamProfileData
from src.steam_logics.steam_input import parse_steam_input
from src.database_logics.database import steam_user_repository


async def async_resolve_steam_id(api_key: str, value: str) -> str:
    async with async_timer("resolve", input=value):
        parsed_input = parse_steam_input(value)
        if parsed_input.is_steam_id:
            return parsed_input.value

        cache_key = f"resolve:{parsed_input.value.lower()}"

        async def fetch_steam_id() -> str:
            data = await async_get_json(
                "https://api.steampowered.com/ISteamUser/ResolveVanityURL/v0001/",
                {
                    "key": api_key,
                    "vanityurl": parsed_input.value,
                },
                raise_errors=True,
            )

            response = data.get("response", {})
            if response.get("success") != 1 or not response.get("steamid"):
                message = response.get("message", "Steam profile not found")
                raise ValueError(f"Could not resolve SteamID for '{value}': {message}")

            return response["steamid"]

        return await steam_data_cache.get_or_set(cache_key, get_steam_cache_resolve_ttl(), fetch_steam_id)


@dataclass(frozen=True)
class ProfileLoadOptions:
    include_html: bool = True
    recent_count: int = 2
    force_refresh: bool = False


async def _cached_json(
    cache_key: str,
    ttl_seconds: int,
    url: str,
    params: dict,
    optional: bool = False,
    force_refresh: bool = False,
) -> dict:
    async def fetch() -> dict:
        return await async_get_json(url, params, raise_errors=True)

    stage = f"api.{cache_key.split(':', 1)[0]}"
    return await _cached_value(
        stage,
        cache_key,
        ttl_seconds,
        fetch,
        {} if optional else None,
        force_refresh=force_refresh,
    )


async def _cached_text(
    cache_key: str,
    ttl_seconds: int,
    url: str,
    optional: bool = False,
    force_refresh: bool = False,
) -> str:
    async def fetch() -> str:
        return await async_get_text(url, raise_errors=True)

    return await _cached_value(
        "html.profile",
        cache_key,
        ttl_seconds,
        fetch,
        "" if optional else None,
        force_refresh=force_refresh,
    )


async def _cached_value(
    stage: str,
    cache_key: str,
    ttl_seconds: int,
    fetch,
    optional_default,
    force_refresh: bool = False,
):
    started_at = time.perf_counter()
    try:
        if force_refresh:
            await steam_data_cache.invalidate(cache_key)
        value = await steam_data_cache.get_or_set(cache_key, ttl_seconds, fetch)
    except Exception as error:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        if optional_default is not None:
            metric_warning(
                f"{stage}.optional_failed",
                elapsed_ms=elapsed_ms,
                cache_key=cache_key,
                error=type(error).__name__,
            )
            return optional_default
        raise

    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    metric_info(f"{stage}.done", elapsed_ms=elapsed_ms, cache_key=cache_key)
    return value


async def _timed_await(stage: str, awaitable, **fields):
    async with async_timer(stage, **fields):
        return await awaitable


async def load_steam_profile_data(
    api_key: str,
    user_input: str,
    options: ProfileLoadOptions | None = None,
) -> SteamProfileData:
    options = options or ProfileLoadOptions()
    async with async_timer("profile.load", input=user_input):
        steam_id = await async_resolve_steam_id(api_key, user_input)
        steam_api = SteamAPI(api_key, steam_id)
        stored_created_task = _timed_await(
            "db.created_lookup",
            steam_user_repository.fetch_steam_created_timestamp(steam_id),
            steam_id=steam_id,
        )

        summary_task = _cached_json(
            f"summary:{steam_id}",
            get_steam_cache_summary_ttl(),
            "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/",
            {
                "key": api_key,
                "steamids": steam_id,
            },
            optional=False,
            force_refresh=options.force_refresh,
        )
        level_task = _cached_json(
            f"level:{steam_id}",
            get_steam_cache_level_ttl(),
            "https://api.steampowered.com/IPlayerService/GetSteamLevel/v1/",
            {
                "key": api_key,
                "steamid": steam_id,
            },
            optional=True,
            force_refresh=options.force_refresh,
        )
        recent_task = _cached_json(
            f"recent:{steam_id}:{options.recent_count}",
            get_steam_cache_recent_ttl(),
            "https://api.steampowered.com/IPlayerService/GetRecentlyPlayedGames/v1/",
            {
                "key": api_key,
                "steamid": steam_id,
                "count": options.recent_count,
                "format": "json",
            },
            optional=True,
            force_refresh=options.force_refresh,
        )
        bans_task = _cached_json(
            f"bans:{steam_id}",
            get_steam_cache_bans_ttl(),
            "https://api.steampowered.com/ISteamUser/GetPlayerBans/v1/",
            {
                "key": api_key,
                "steamids": steam_id,
            },
            optional=False,
            force_refresh=options.force_refresh,
        )
        games_task = _cached_json(
            f"games_count:{steam_id}",
            get_steam_cache_games_ttl(),
            "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/",
            {
                "key": api_key,
                "steamid": steam_id,
                "include_appinfo": 0,
                # Match the library counter shown by Steam. Played free games
                # that are no longer owned are excluded from that number.
                "include_played_free_games": 0,
            },
            optional=True,
            force_refresh=options.force_refresh,
        )
        if options.include_html:
            page_task = _cached_text(
                f"profile_html:{steam_id}:ru",
                get_steam_cache_html_ttl(),
                f"https://steamcommunity.com/profiles/{steam_id}/?l=russian",
                optional=True,
                force_refresh=options.force_refresh,
            )
        else:
            page_task = asyncio.sleep(0, result="")

        (
            stored_created_timestamp,
            summary_data,
            level_data,
            recent_data,
            bans_data,
            games_data,
            profile_page,
        ) = await asyncio.gather(
            stored_created_task,
            summary_task,
            level_task,
            recent_task,
            bans_task,
            games_task,
            page_task,
            return_exceptions=True,
        )

        stored_created_timestamp = _optional_result("db.created_lookup", stored_created_timestamp, None, steam_id=steam_id)
        summary_data = _optional_result("api.summary", summary_data, {}, steam_id=steam_id)
        level_data = _optional_result("api.level", level_data, {}, steam_id=steam_id)
        recent_data = _optional_result("api.recent", recent_data, {}, steam_id=steam_id)
        bans_data = _optional_result("api.bans", bans_data, None, steam_id=steam_id)
        games_data = _optional_result("api.games_count", games_data, {}, steam_id=steam_id)
        profile_page = _optional_result("html.profile", profile_page, "", steam_id=steam_id)

        steam_api.apply_prefetched_profile_page(profile_page)
        steam_api.apply_prefetched_summary(summary_data)
        steam_api.apply_profile_header_fallback()
        if not steam_api.has_profile_identity():
            raise ValueError(f"Steam profile '{steam_id}' was not found or returned no public identity")
        steam_api.apply_stored_timecreated(stored_created_timestamp)
        steam_api.apply_prefetched_level(level_data)
        steam_api.apply_prefetched_recent_games(recent_data, count=options.recent_count)
        steam_api.apply_prefetched_ban_status(bans_data)
        steam_api.apply_prefetched_games_count(games_data)
        steam_api.apply_prefetched_html_fields()

        profile = SteamProfileData.from_source(steam_api)
        is_new_database_profile = await steam_user_repository.upsert_profile_snapshot(
            profile.steam_id,
            stored_created_timestamp or profile.timecreated_timestamp,
            _build_profile_snapshot(profile),
        )
        profile.is_new_database_profile = is_new_database_profile

        return profile


async def create_async_steam_api(api_key: str, user_input: str) -> SteamProfileData:
    return await load_steam_profile_data(api_key, user_input)


async def create_async_profile_data(api_key: str, user_input: str) -> SteamProfileData:
    return await load_steam_profile_data(api_key, user_input)


def _optional_result(stage: str, result, default, **fields):
    if isinstance(result, Exception):
        metric_warning(f"{stage}.optional_failed", error=type(result).__name__, **fields)
        return default
    return result


def _build_profile_snapshot(profile: SteamProfileData) -> dict:
    featured_badge = profile.featured_badge
    return {
        "personaname": profile.personaname,
        "realname": profile.realname,
        "avatar_url": profile.avatar_url,
        "profile_background_url": profile.profile_background_url,
        "location": profile.location,
        "country_code": profile.location_country_code,
        "level": profile.level,
        "games_count": profile.games_count,
        "featured_badge": featured_badge.to_dict() if featured_badge else {},
        "last_online_text": profile.get_last_online_text(),
        "ban_status": profile.ban_status.to_dict() if profile.ban_status else None,
    }


def extract_asset_urls(profile: SteamProfileData) -> list[str]:
    return profile.asset_urls()

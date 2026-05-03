import asyncio
import re
import urllib.parse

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
from src.steam_logics.metrics import async_timer
from src.steam_logics.models import BanStatus, RecentGame, format_hours
from src.database_logics.database import steam_user_repository


def _extract_vanity(value: str) -> str:
    parsed = urllib.parse.urlparse(value)
    if parsed.netloc:
        path_parts = [part for part in parsed.path.split("/") if part]
        return path_parts[-1] if path_parts else ""
    return value.rstrip("/").split("/")[-1].strip()


async def async_resolve_steam_id(api_key: str, value: str) -> str:
    async with async_timer("resolve", input=value):
        value = value.strip()
        if not value:
            raise ValueError("Steam ID or nickname is empty")

        steam_id_match = re.search(r"\b7656119\d{10}\b", value)
        if steam_id_match:
            return steam_id_match.group(0)

        vanity = _extract_vanity(value)
        if not vanity:
            raise ValueError(f"Could not resolve Steam nickname from: {value}")

        cache_key = f"resolve:{vanity.lower()}"

        async def fetch_steam_id() -> str:
            data = await async_get_json(
                "https://api.steampowered.com/ISteamUser/ResolveVanityURL/v0001/",
                {
                    "key": api_key,
                    "vanityurl": vanity,
                },
            )

            response = data.get("response", {})
            if response.get("success") != 1 or not response.get("steamid"):
                message = response.get("message", "Steam profile not found")
                raise ValueError(f"Could not resolve SteamID for '{value}': {message}")

            return response["steamid"]

        return await steam_data_cache.get_or_set(cache_key, get_steam_cache_resolve_ttl(), fetch_steam_id)


async def _cached_json(cache_key: str, ttl_seconds: int, url: str, params: dict) -> dict:
    async def fetch() -> dict:
        return await async_get_json(url, params)

    stage = f"api.{cache_key.split(':', 1)[0]}"
    async with async_timer(stage, cache_key=cache_key):
        return await steam_data_cache.get_or_set(cache_key, ttl_seconds, fetch)


async def _cached_text(cache_key: str, ttl_seconds: int, url: str) -> str:
    async def fetch() -> str:
        return await async_get_text(url)

    async with async_timer("html.profile", cache_key=cache_key):
        return await steam_data_cache.get_or_set(cache_key, ttl_seconds, fetch)


async def _timed_await(stage: str, awaitable, **fields):
    async with async_timer(stage, **fields):
        return await awaitable


async def create_async_steam_api(api_key: str, user_input: str) -> SteamAPI:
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
        )
        level_task = _cached_json(
            f"level:{steam_id}",
            get_steam_cache_level_ttl(),
            "https://api.steampowered.com/IPlayerService/GetSteamLevel/v1/",
            {
                "key": api_key,
                "steamid": steam_id,
            },
        )
        recent_task = _cached_json(
            f"recent:{steam_id}:2",
            get_steam_cache_recent_ttl(),
            "https://api.steampowered.com/IPlayerService/GetRecentlyPlayedGames/v1/",
            {
                "key": api_key,
                "steamid": steam_id,
                "count": 2,
                "format": "json",
            },
        )
        bans_task = _cached_json(
            f"bans:{steam_id}",
            get_steam_cache_bans_ttl(),
            "https://api.steampowered.com/ISteamUser/GetPlayerBans/v1/",
            {
                "key": api_key,
                "steamids": steam_id,
            },
        )
        games_task = _cached_json(
            f"games_count:{steam_id}",
            get_steam_cache_games_ttl(),
            "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/",
            {
                "key": api_key,
                "steamid": steam_id,
                "include_appinfo": 0,
                "include_played_free_games": 1,
            },
        )
        page_task = _cached_text(
            f"profile_html:{steam_id}:ru",
            get_steam_cache_html_ttl(),
            f"https://steamcommunity.com/profiles/{steam_id}/?l=russian",
        )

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
        )

        steam_api._profile_page = profile_page
        _hydrate_user_data(steam_api, summary_data)
        if stored_created_timestamp:
            steam_api._user_data["timecreated"] = stored_created_timestamp

        _hydrate_level(steam_api, level_data)
        _hydrate_recent_games(steam_api, recent_data)
        _hydrate_ban_status(steam_api, bans_data)
        _hydrate_games_count(steam_api, games_data)

        steam_api._last_online_text = steam_api._fetch_last_online_text()
        steam_api._profile_background_url = steam_api._fetch_profile_background_url()
        steam_api._featured_badge = steam_api._fetch_featured_badge()
        steam_api._profile_summary_segments = steam_api._fetch_profile_summary_segments()
        steam_api._location_flag_url = steam_api._fetch_location_flag_url()

        steam_api._is_new_database_profile = await steam_user_repository.upsert_profile_snapshot(
            steam_api.steam_id,
            stored_created_timestamp or steam_api._fetch_user_data().get("timecreated"),
            _build_profile_snapshot(steam_api),
        )

        return steam_api


def _hydrate_user_data(steam_api: SteamAPI, data: dict) -> None:
    players = data.get("response", {}).get("players", [])
    steam_api._user_data = players[0] if players else {}
    if not steam_api._user_data:
        steam_api._user_data = steam_api._fetch_user_data_from_profile_page()


def _hydrate_level(steam_api: SteamAPI, data: dict) -> None:
    level = data.get("response", {}).get("player_level")
    if level is None:
        level = 0
    level = int(level or 0)
    if not level:
        level_match = re.search(r"friendPlayerLevelNum[^>]*>\s*(\d+)\s*<", steam_api._get_profile_page())
        level = int(level_match.group(1)) if level_match else 0
    steam_api._level = level


def _hydrate_recent_games(steam_api: SteamAPI, data: dict, count: int = 2) -> None:
    games = data.get("response", {}).get("games", [])
    recent_games = [
        RecentGame(
            appid=game.get("appid"),
            name=game.get("name", "Unknown game"),
            playtime_2weeks=game.get("playtime_2weeks", 0),
            playtime_forever=game.get("playtime_forever", 0),
            recent_text=f"за 2 недели: {format_hours(game.get('playtime_2weeks', 0))}",
            total_text=f"всего: {format_hours(game.get('playtime_forever', 0))}",
            header_url=f"https://cdn.akamai.steamstatic.com/steam/apps/{game.get('appid')}/header.jpg",
        ).__dict__
        for game in games[:count]
        if game.get("appid")
    ]

    if len(recent_games) < count:
        existing = {game.get("appid") or game.get("name") for game in recent_games}
        for game in steam_api._fetch_recent_games_from_profile_page(count):
            game_key = game.get("appid") or game.get("name")
            if game_key not in existing:
                recent_games.append(game)
                existing.add(game_key)
            if len(recent_games) >= count:
                break

    steam_api._recent_games = recent_games[:count]


def _hydrate_ban_status(steam_api: SteamAPI, data: dict) -> None:
    player = (data.get("players") or [{}])[0]
    ban_status = BanStatus(
        community_banned=bool(player.get("CommunityBanned", False)),
        vac_banned=bool(player.get("VACBanned", False)),
        vac_bans=int(player.get("NumberOfVACBans", 0) or 0),
        game_bans=int(player.get("NumberOfGameBans", 0) or 0),
        days_since_last_ban=int(player.get("DaysSinceLastBan", 0) or 0),
        economy_ban=player.get("EconomyBan", "none") or "none",
        profile_ban_text=steam_api._fetch_profile_ban_text(),
    )
    steam_api._ban_status = ban_status.__dict__


def _hydrate_games_count(steam_api: SteamAPI, data: dict) -> None:
    html_count = steam_api._fetch_games_count_from_profile_page()
    if html_count is not None:
        steam_api._games_count = html_count
        return

    steam_api._games_count = int(data.get("response", {}).get("game_count", 0) or 0)


def _build_profile_snapshot(steam_api: SteamAPI) -> dict:
    return {
        "personaname": steam_api.get_personaname(),
        "realname": steam_api.get_realname(),
        "avatar_url": steam_api.get_avatar_url(),
        "profile_background_url": steam_api.get_profile_background_url(),
        "location": steam_api.get_location(),
        "country_code": steam_api.get_location_country_code(),
        "level": steam_api.get_level(),
        "games_count": steam_api.get_games_count(),
        "featured_badge": steam_api.get_featured_badge(),
        "last_online_text": steam_api.get_last_online_text(),
        "ban_status": steam_api.get_ban_status(),
    }


def extract_asset_urls(steam_api: SteamAPI) -> list[str]:
    urls = [
        steam_api.get_avatar_url(),
        steam_api.get_profile_background_url(),
        steam_api.get_location_flag_url(),
    ]

    badge = steam_api.get_featured_badge()
    if badge:
        urls.append(badge.get("icon_url", ""))

    for game in steam_api.get_recent_games():
        urls.append(game.get("header_url", ""))

    for segment in steam_api.get_profile_summary_segments():
        if segment.get("type") == "emoticon":
            urls.append(segment.get("url", ""))

    return list(dict.fromkeys(url for url in urls if url))

import logging
import re
from dataclasses import replace

from src.steam_logics.formatters import format_hours, format_last_online_text, format_profile_created_at, format_relative_time
from src.steam_logics.http_client import get_json, get_text
from src.steam_logics.html_parser import SteamProfileHtmlParser, clean_html_text
from src.steam_logics.models import BanStatus, FeaturedBadge, RecentGame
from src.steam_logics.steam_input import parse_steam_input


logger = logging.getLogger(__name__)


def _recent_game_key(game: RecentGame) -> int | str:
    return game.appid or game.name


def _steam_app_header_url(appid: int | str | None) -> str:
    if not appid:
        return ""
    return f"https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/{appid}/header.jpg"


def resolve_steam_id(api_key: str, value: str) -> str:
    parsed_input = parse_steam_input(value)
    if parsed_input.is_steam_id:
        return parsed_input.value

    data = get_json(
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


class SteamAPI:
    def __init__(self, api_key: str, steam_id: str):
        self.api_key = api_key
        self.steam_id = steam_id
        self._user_data = None
        self._level = None
        self._recent_games = None
        self._recent_total_text = None
        self._profile_page = None
        self._profile_background_url = None
        self._featured_badge = None
        self._ban_status = None
        self._ban_status_loaded = False
        self._games_count = None
        self._last_online_text = None
        self._profile_summary_segments = None
        self._location_flag_url = None
        self._is_new_database_profile = False

    def _get_json(self, url: str, params: dict) -> dict:
        return get_json(url, params)

    def _get_text(self, url: str) -> str:
        return get_text(url)

    def _get_profile_page(self) -> str:
        if self._profile_page is None:
            self._profile_page = self._get_text(f"https://steamcommunity.com/profiles/{self.steam_id}/?l=russian")
        return self._profile_page

    def _get_profile_parser(self) -> SteamProfileHtmlParser:
        return SteamProfileHtmlParser(self._get_profile_page())

    @staticmethod
    def _clean_html_text(value: str) -> str:
        return clean_html_text(value)

    def _fetch_user_data(self):
        if self._user_data is None:
            data = self._get_json(
                "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/",
                {
                    "key": self.api_key,
                    "steamids": self.steam_id,
                },
            )
            players = data.get("response", {}).get("players", [])
            self._user_data = players[0] if players else {}
            if not self._user_data:
                self._user_data = self._fetch_user_data_from_profile_page()
        return self._user_data

    def _fetch_user_data_from_profile_page(self) -> dict:
        if not self._get_profile_page():
            return {}
        return self._get_profile_parser().user_data()

    def get_realname(self) -> str:
        return self._fetch_user_data().get("realname", "")

    def get_location(self) -> str:
        location = self._fetch_user_data().get("location", "")
        if location:
            return location
        return self._fetch_location_from_profile_page()

    def get_location_country_code(self) -> str:
        code = self._fetch_user_data().get("loccountrycode", "")
        return code.lower()

    def get_location_flag_url(self) -> str:
        if self._location_flag_url is None:
            self._location_flag_url = self._fetch_location_flag_url()
        return self._location_flag_url

    def _fetch_location_from_profile_page(self) -> str:
        if not self._get_profile_page():
            return ""
        return self._get_profile_parser().location()

    def _fetch_location_flag_url(self) -> str:
        if not self._get_profile_page():
            return ""
        return self._get_profile_parser().location_flag_url()

    def get_profile_summary_segments(self) -> list[dict]:
        if self._profile_summary_segments is None:
            self._profile_summary_segments = self._fetch_profile_summary_segments()
        return self._profile_summary_segments

    def _fetch_profile_summary_segments(self) -> list[dict]:
        if not self._get_profile_page():
            return []
        return self._get_profile_parser().profile_summary_segments()

    def get_personaname(self) -> str:
        return self._fetch_user_data().get("personaname", "Unknown")

    def get_online_status(self) -> int:
        user_data = self._fetch_user_data()
        if user_data.get("gameextrainfo"):
            return 7
        return user_data.get("personastate", -1)

    def get_timecreated(self) -> str:
        return format_profile_created_at(self.get_timecreated_timestamp())

    def get_avatar_url(self) -> str:
        return self._fetch_user_data().get("avatarfull", "")

    def get_profile_background_url(self) -> str:
        if self._profile_background_url is None:
            self._profile_background_url = self._fetch_profile_background_url()
        return self._profile_background_url

    def get_featured_badge(self) -> FeaturedBadge | None:
        if self._featured_badge is None:
            self._featured_badge = self._fetch_featured_badge()
        return self._featured_badge

    def get_ban_status(self) -> BanStatus | None:
        if not self._ban_status_loaded:
            self._ban_status = self._fetch_ban_status()
            self._ban_status_loaded = True
        return self._ban_status

    def get_games_count(self) -> int:
        if self._games_count is None:
            self._games_count = self._fetch_games_count()
        return self._games_count

    def get_last_online_text(self) -> str:
        if self._last_online_text is None:
            self._last_online_text = self._fetch_last_online_text()
        return self._last_online_text

    def _fetch_games_count(self) -> int:
        html_count = self._fetch_games_count_from_profile_page()
        if html_count is not None:
            return html_count

        data = self._get_json(
            "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/",
            {
                "key": self.api_key,
                "steamid": self.steam_id,
                "include_appinfo": 0,
                # Match the library counter shown by Steam. Played free games
                # that are no longer owned are excluded from that number.
                "include_played_free_games": 0,
            },
        )
        return int(data.get("response", {}).get("game_count", 0) or 0)

    def _fetch_games_count_from_profile_page(self) -> int | None:
        if not self._get_profile_page():
            return None
        return self._get_profile_parser().games_count()

    def _fetch_last_online_text(self) -> str:
        return format_last_online_text(self.get_online_status(), self.get_last_logoff_timestamp())

    @staticmethod
    def _format_relative_time(seconds: int) -> str:
        return format_relative_time(seconds)

    def _fetch_ban_status(self) -> BanStatus | None:
        data = self._get_json(
            "https://api.steampowered.com/ISteamUser/GetPlayerBans/v1/",
            {
                "key": self.api_key,
                "steamids": self.steam_id,
            },
        )
        players = data.get("players")
        if not players:
            return None
        player = players[0]

        return BanStatus(
            community_banned=bool(player.get("CommunityBanned", False)),
            vac_banned=bool(player.get("VACBanned", False)),
            vac_bans=int(player.get("NumberOfVACBans", 0) or 0),
            game_bans=int(player.get("NumberOfGameBans", 0) or 0),
            days_since_last_ban=int(player.get("DaysSinceLastBan", 0) or 0),
            economy_ban=player.get("EconomyBan", "none") or "none",
            profile_ban_text=self._fetch_profile_ban_text(),
        )

    def _fetch_profile_ban_text(self) -> str:
        if not self._get_profile_page():
            return ""
        return self._get_profile_parser().profile_ban_text()

    def _fetch_featured_badge(self) -> FeaturedBadge | None:
        if not self._get_profile_page():
            return None
        return self._get_profile_parser().featured_badge()

    def _fetch_profile_background_url(self) -> str:
        if not self._get_profile_page():
            return ""
        return self._get_profile_parser().profile_background_url()

    def apply_prefetched_profile_page(self, profile_page: str) -> None:
        self._profile_page = profile_page

    def apply_prefetched_summary(self, data: dict) -> None:
        players = data.get("response", {}).get("players", [])
        self._user_data = players[0] if players else {}

    def apply_profile_header_fallback(self) -> None:
        if not self._user_data:
            self._user_data = self._fetch_user_data_from_profile_page()

    def apply_stored_timecreated(self, timestamp: int | None) -> None:
        if timestamp:
            if self._user_data is None:
                self._user_data = {}
            self._user_data["timecreated"] = timestamp

    def apply_prefetched_level(self, data: dict) -> None:
        level = data.get("response", {}).get("player_level")
        level = int(level or 0)
        if not level:
            level_match = re.search(r"friendPlayerLevelNum[^>]*>\s*(\d+)\s*<", self._get_profile_page())
            level = int(level_match.group(1)) if level_match else 0
        self._level = level

    def apply_prefetched_recent_games(self, data: dict, count: int = 2) -> None:
        games = data.get("response", {}).get("games", [])
        recent_games = [
            RecentGame(
                appid=game.get("appid"),
                name=game.get("name", "Unknown game"),
                playtime_2weeks=game.get("playtime_2weeks", 0),
                playtime_forever=game.get("playtime_forever", 0),
                recent_text=f"за 2 недели: {format_hours(game.get('playtime_2weeks', 0))}",
                total_text=f"всего: {format_hours(game.get('playtime_forever', 0))}",
                header_url=_steam_app_header_url(game.get("appid")),
            )
            for game in games[:count]
            if game.get("appid")
        ]

        if len(recent_games) < count:
            existing = {_recent_game_key(game) for game in recent_games}
            for game in self._fetch_recent_games_from_profile_page(count):
                game_key = _recent_game_key(game)
                if game_key not in existing:
                    recent_games.append(game)
                    existing.add(game_key)
                if len(recent_games) >= count:
                    break

        recent_games = self._merge_recent_game_html_headers(recent_games, count)
        recent_games = self._prepend_current_game(
            recent_games, count, self._user_data or {}
        )
        self._recent_games = recent_games[:count]

    @staticmethod
    def _prepend_current_game(
        games: list[RecentGame], count: int, user_data: dict
    ) -> list[RecentGame]:
        raw_appid = user_data.get("gameid")
        current_name = str(user_data.get("gameextrainfo", "") or "").strip()
        try:
            current_appid = int(raw_appid or 0)
        except (TypeError, ValueError):
            current_appid = 0

        if not current_appid or not current_name:
            return games[:count]

        current = next(
            (game for game in games if game.appid == current_appid), None
        )
        if current is None:
            current = RecentGame(
                appid=current_appid,
                name=current_name,
                recent_text="В игре",
                header_url=_steam_app_header_url(current_appid),
            )
        else:
            current = replace(
                current,
                name=current_name,
                recent_text="В игре",
                header_url=current.header_url or _steam_app_header_url(current_appid),
            )

        remaining = [game for game in games if game.appid != current_appid]
        return [current, *remaining][:count]

    def _merge_recent_game_html_headers(self, games: list[RecentGame], count: int) -> list[RecentGame]:
        html_games = self._fetch_recent_games_from_profile_page(count)
        if not html_games:
            return games[:count]

        api_by_appid = {game.appid: game for game in games if game.appid}
        api_by_name = {game.name.lower(): game for game in games if game.name}
        merged: list[RecentGame] = []
        consumed_keys: set[int | str] = set()

        # The profile page is the source of truth for visible order and localized
        # names. The Web API can omit mature/currently-running games entirely.
        for html_game in html_games:
            api_game = api_by_appid.get(html_game.appid)
            if api_game is None and html_game.name:
                api_game = api_by_name.get(html_game.name.lower())

            if api_game is None:
                merged.append(html_game)
                consumed_keys.add(_recent_game_key(html_game))
            else:
                merged.append(
                    replace(
                        api_game,
                        name=html_game.name or api_game.name,
                        recent_text=html_game.recent_text or api_game.recent_text,
                        total_text=html_game.total_text or api_game.total_text,
                        header_url=html_game.header_url or api_game.header_url,
                    )
                )
                consumed_keys.add(_recent_game_key(api_game))

            if len(merged) >= count:
                return merged

        for api_game in games:
            if _recent_game_key(api_game) in consumed_keys:
                continue
            merged.append(api_game)
            if len(merged) >= count:
                break

        return merged[:count]

    def apply_prefetched_ban_status(self, data: dict | None) -> None:
        players = data.get("players") if data else None
        if not players:
            self._ban_status = None
            self._ban_status_loaded = True
            return
        player = players[0]
        ban_status = BanStatus(
            community_banned=bool(player.get("CommunityBanned", False)),
            vac_banned=bool(player.get("VACBanned", False)),
            vac_bans=int(player.get("NumberOfVACBans", 0) or 0),
            game_bans=int(player.get("NumberOfGameBans", 0) or 0),
            days_since_last_ban=int(player.get("DaysSinceLastBan", 0) or 0),
            economy_ban=player.get("EconomyBan", "none") or "none",
            profile_ban_text=self._fetch_profile_ban_text(),
        )
        self._ban_status = ban_status
        self._ban_status_loaded = True

    def has_profile_identity(self) -> bool:
        user_data = self._fetch_user_data()
        personaname = (user_data.get("personaname") or "").strip()
        avatar_url = (user_data.get("avatarfull") or "").strip()
        return bool(personaname and personaname.lower() != "unknown" and avatar_url)

    def apply_prefetched_games_count(self, data: dict) -> None:
        html_count = self._fetch_games_count_from_profile_page()
        if html_count is not None:
            self._games_count = html_count
            return

        self._games_count = int(data.get("response", {}).get("game_count", 0) or 0)

    def apply_prefetched_html_fields(self) -> None:
        self._last_online_text = self._fetch_last_online_text()
        self._profile_background_url = self._fetch_profile_background_url()
        self._featured_badge = self._fetch_featured_badge()
        self._profile_summary_segments = self._fetch_profile_summary_segments()
        self._location_flag_url = self._fetch_location_flag_url()

    def get_timecreated_timestamp(self) -> int | None:
        timestamp = self._fetch_user_data().get("timecreated")
        return int(timestamp) if timestamp else None

    def get_last_logoff_timestamp(self) -> int | None:
        timestamp = self._fetch_user_data().get("lastlogoff")
        return int(timestamp) if timestamp else None

    def set_new_database_profile(self, is_new: bool) -> None:
        self._is_new_database_profile = is_new

    def get_level(self) -> int:
        if self._level is None:
            data = self._get_json(
                "https://api.steampowered.com/IPlayerService/GetSteamLevel/v1/",
                {
                    "key": self.api_key,
                    "steamid": self.steam_id,
                },
            )
            self._level = data.get("response", {}).get("player_level", 0)
            if not self._level:
                page = self._get_profile_page()
                level_match = re.search(r"friendPlayerLevelNum[^>]*>\s*(\d+)\s*<", page)
                self._level = int(level_match.group(1)) if level_match else 0
        return self._level

    def get_recent_games(self, count: int = 2) -> list[RecentGame]:
        if self._recent_games is None:
            data = self._get_json(
                "https://api.steampowered.com/IPlayerService/GetRecentlyPlayedGames/v1/",
                {
                    "key": self.api_key,
                    "steamid": self.steam_id,
                    "count": count,
                    "format": "json",
                },
            )
            games = data.get("response", {}).get("games", [])
            self._recent_games = [
                RecentGame(
                    appid=game.get("appid"),
                    name=game.get("name", "Unknown game"),
                    playtime_2weeks=game.get("playtime_2weeks", 0),
                    playtime_forever=game.get("playtime_forever", 0),
                    recent_text=f"за 2 недели: {format_hours(game.get('playtime_2weeks', 0))}",
                    total_text=f"всего: {format_hours(game.get('playtime_forever', 0))}",
                    header_url=_steam_app_header_url(game.get("appid")),
                )
                for game in games[:count]
                if game.get("appid")
            ]

            if len(self._recent_games) < count:
                existing = {_recent_game_key(game) for game in self._recent_games}
                for game in self._fetch_recent_games_from_profile_page(count):
                    game_key = _recent_game_key(game)
                    if game_key not in existing:
                        self._recent_games.append(game)
                        existing.add(game_key)
                    if len(self._recent_games) >= count:
                        break
            self._recent_games = self._merge_recent_game_html_headers(self._recent_games, count)
            self._recent_games = self._prepend_current_game(
                self._recent_games, count, self._fetch_user_data()
            )
        return self._recent_games[:count]

    def get_recent_total_minutes(self) -> int:
        return sum(game.playtime_2weeks for game in self.get_recent_games())

    def get_recent_total_text(self) -> str:
        if self._recent_total_text:
            return self._recent_total_text

        total_minutes = self.get_recent_total_minutes()
        if not total_minutes:
            return ""
        return f"{format_hours(total_minutes)} за последние 2 недели"

    def _fetch_recent_games_from_profile_page(self, count: int) -> list[RecentGame]:
        if not self._get_profile_page():
            return []

        parser = self._get_profile_parser()
        self._recent_total_text = parser.recent_total_text()
        return parser.recent_games(count)

    @staticmethod
    def _normalize_total_playtime_text(value: str) -> str:
        return SteamProfileHtmlParser.normalize_total_playtime_text(value)

    @staticmethod
    def _ensure_float_hours_text(value: str) -> str:
        return SteamProfileHtmlParser.ensure_float_hours_text(value)

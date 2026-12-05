from dataclasses import asdict, dataclass
from typing import Optional

from src.steam_logics.formatters import format_hours, format_last_online_text, format_profile_created_at
from src.steam_logics.level_badges import level_badge_url


def steam_app_header_url(appid: int | str | None) -> str:
    if not appid:
        return ""
    return (
        "https://shared.cloudflare.steamstatic.com/store_item_assets/"
        f"steam/apps/{appid}/header.jpg"
    )


@dataclass(frozen=True)
class RecentGame:
    appid: Optional[int]
    name: str
    playtime_2weeks: int = 0
    playtime_forever: int = 0
    recent_text: str = ""
    total_text: str = ""
    header_url: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class FeaturedBadge:
    name: str
    xp: str
    icon_url: str
    tooltip: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class BanStatus:
    community_banned: bool = False
    vac_banned: bool = False
    vac_bans: int = 0
    game_bans: int = 0
    days_since_last_ban: int = 0
    economy_ban: str = "none"
    profile_ban_text: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SteamProfileData:
    steam_id: str
    personaname: str
    realname: str
    location: str
    location_country_code: str
    location_flag_url: str
    profile_summary_segments: list[dict]
    online_status: int
    timecreated_timestamp: int | None
    avatar_url: str
    profile_background_url: str
    featured_badge: FeaturedBadge | None
    ban_status: BanStatus | None
    games_count: int
    last_logoff_timestamp: int | None
    level: int
    recent_games: list[RecentGame]
    recent_total_text: str
    is_new_database_profile: bool = False

    @classmethod
    def from_source(cls, source) -> "SteamProfileData":
        return cls(
            steam_id=source.steam_id,
            personaname=source.get_personaname(),
            realname=source.get_realname(),
            location=source.get_location(),
            location_country_code=source.get_location_country_code(),
            location_flag_url=source.get_location_flag_url(),
            profile_summary_segments=list(source.get_profile_summary_segments()),
            online_status=source.get_online_status(),
            timecreated_timestamp=source.get_timecreated_timestamp(),
            avatar_url=source.get_avatar_url(),
            profile_background_url=source.get_profile_background_url(),
            featured_badge=source.get_featured_badge(),
            ban_status=source.get_ban_status(),
            games_count=source.get_games_count(),
            last_logoff_timestamp=source.get_last_logoff_timestamp(),
            level=source.get_level(),
            recent_games=list(source.get_recent_games()),
            recent_total_text=source.get_recent_total_text(),
            is_new_database_profile=bool(getattr(source, "_is_new_database_profile", False)),
        )

    def get_personaname(self) -> str:
        return self.personaname

    def get_realname(self) -> str:
        return self.realname

    def get_location(self) -> str:
        return self.location

    def get_location_country_code(self) -> str:
        return self.location_country_code

    def get_location_flag_url(self) -> str:
        return self.location_flag_url

    def get_profile_summary_segments(self) -> list[dict]:
        return self.profile_summary_segments

    def get_online_status(self) -> int:
        return self.online_status

    def get_timecreated(self) -> str:
        return format_profile_created_at(self.timecreated_timestamp)

    def get_avatar_url(self) -> str:
        return self.avatar_url

    def get_profile_background_url(self) -> str:
        return self.profile_background_url

    def get_featured_badge(self) -> FeaturedBadge | None:
        return self.featured_badge

    def get_ban_status(self) -> BanStatus | None:
        return self.ban_status

    def get_games_count(self) -> int:
        return self.games_count

    def get_last_online_text(self) -> str:
        return format_last_online_text(self.online_status, self.last_logoff_timestamp)

    def get_level(self) -> int:
        return self.level

    def get_recent_games(self, count: int = 2) -> list[RecentGame]:
        return self.recent_games[:count]

    def get_current_game_name(self) -> str:
        if self.online_status != 7:
            return ""
        for game in self.recent_games:
            if game.recent_text.strip().lower() == "в игре":
                return game.name
        return ""

    def get_recent_total_text(self) -> str:
        return self.recent_total_text

    def asset_urls(self) -> list[str]:
        urls = [
            self.avatar_url,
            self.profile_background_url,
            self.location_flag_url,
            level_badge_url(self.level),
        ]

        if self.featured_badge:
            urls.append(self.featured_badge.icon_url)

        for game in self.recent_games:
            urls.append(game.header_url)
            urls.append(steam_app_header_url(game.appid))

        for segment in self.profile_summary_segments:
            if segment.get("type") == "emoticon":
                urls.append(segment.get("url", ""))

        return list(dict.fromkeys(url for url in urls if url))

    @property
    def _is_new_database_profile(self) -> bool:
        return self.is_new_database_profile

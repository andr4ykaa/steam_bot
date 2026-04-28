from dataclasses import dataclass
from typing import Optional


@dataclass
class RecentGame:
    appid: Optional[int]
    name: str
    playtime_2weeks: int = 0
    playtime_forever: int = 0
    recent_text: str = ""
    total_text: str = ""
    header_url: str = ""


@dataclass
class FeaturedBadge:
    name: str
    xp: str
    icon_url: str
    tooltip: str = ""


@dataclass
class BanStatus:
    community_banned: bool = False
    vac_banned: bool = False
    vac_bans: int = 0
    game_bans: int = 0
    days_since_last_ban: int = 0
    economy_ban: str = "none"
    profile_ban_text: str = ""


def format_hours(minutes: int) -> str:
    hours = minutes / 60
    if hours < 1:
        return f"{minutes} мин."
    return f"{hours:.1f}".replace(".", ",") + " ч."

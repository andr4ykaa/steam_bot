import datetime
import html
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

from src.config import get_default_steam_profile, get_steam_api_key
from src.steam_logics.models import BanStatus, FeaturedBadge, RecentGame, format_hours


STEAM_ID = get_default_steam_profile()
API_KEY = get_steam_api_key()

logging.basicConfig(level=logging.INFO)


def clean_html_text(value: str) -> str:
    value = re.sub(r"<br\s*/?>", " | ", value, flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    value = re.sub(r"\s+", " ", value)
    return value.strip(" |")


def resolve_steam_id(api_key: str, value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Steam ID or nickname is empty")

    steam_id_match = re.search(r"\b7656119\d{10}\b", value)
    if steam_id_match:
        return steam_id_match.group(0)

    parsed = urllib.parse.urlparse(value)
    if parsed.netloc:
        path_parts = [part for part in parsed.path.split("/") if part]
        vanity = path_parts[-1] if path_parts else ""
    else:
        vanity = value.rstrip("/").split("/")[-1]

    vanity = vanity.strip()
    if not vanity:
        raise ValueError(f"Could not resolve Steam nickname from: {value}")

    data = SteamAPI(api_key, "")._get_json(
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
        self._games_count = None
        self._last_online_text = None
        self._profile_summary_segments = None
        self._location_flag_url = None

    def _get_json(self, url: str, params: dict) -> dict:
        query = urllib.parse.urlencode(params)
        request_url = f"{url}?{query}"
        try:
            request = urllib.request.Request(
                request_url,
                headers={"User-Agent": "Mozilla/5.0 steam-bot-profile-renderer"},
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response)
        except urllib.error.URLError as e:
            logging.error(f"Steam API request failed: {e}")
            return {}

    def _get_text(self, url: str) -> str:
        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 steam-bot-profile-renderer"},
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.read().decode("utf-8", "ignore")
        except urllib.error.URLError as e:
            logging.error(f"Steam community request failed: {e}")
            return ""

    def _get_profile_page(self) -> str:
        if self._profile_page is None:
            self._profile_page = self._get_text(f"https://steamcommunity.com/profiles/{self.steam_id}/?l=russian")
        return self._profile_page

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
        page = self._get_profile_page()
        if not page:
            return {}

        name_match = re.search(r'<span class="actual_persona_name">(.*?)</span>', page, flags=re.DOTALL)
        realname_match = re.search(r'<div class="header_real_name[^"]*">.*?<bdi>(.*?)</bdi>', page, flags=re.DOTALL)
        location_match = re.search(r'<div class="header_location">\s*(.*?)</div>', page, flags=re.DOTALL)
        avatar_match = re.search(r'<div class="playerAvatar[^"]*">.*?<img src="([^"]+)"', page, flags=re.DOTALL)
        status_match = re.search(r'<div class="playerAvatar\s+([^"]+)"', page)

        status_class = status_match.group(1) if status_match else ""
        if "offline" in status_class:
            personastate = 0
        elif "online" in status_class or "in-game" in status_class:
            personastate = 1
        else:
            personastate = -1

        return {
            "personaname": self._clean_html_text(name_match.group(1)) if name_match else "Unknown",
            "realname": self._clean_html_text(realname_match.group(1)) if realname_match else "",
            "location": self._clean_html_text(location_match.group(1)) if location_match else "",
            "avatarfull": html.unescape(avatar_match.group(1)) if avatar_match else "",
            "personastate": personastate,
        }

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
        page = self._get_profile_page()
        if not page:
            return ""

        location_match = re.search(r'<div class="header_location">\s*(.*?)</div>', page, flags=re.DOTALL)
        if not location_match:
            return ""
        return self._clean_html_text(location_match.group(1))

    def _fetch_location_flag_url(self) -> str:
        page = self._get_profile_page()
        if not page:
            return ""

        flag_match = re.search(
            r'<div class="header_location">.*?<img[^>]+class="profile_flag"[^>]+src="([^"]+)"',
            page,
            flags=re.DOTALL,
        )
        if not flag_match:
            return ""

        url = html.unescape(flag_match.group(1)).replace("\\/", "/")
        if url.startswith("//"):
            url = f"https:{url}"
        return url

    def get_profile_summary_segments(self) -> list[dict]:
        if self._profile_summary_segments is None:
            self._profile_summary_segments = self._fetch_profile_summary_segments()
        return self._profile_summary_segments

    def _fetch_profile_summary_segments(self) -> list[dict]:
        page = self._get_profile_page()
        if not page:
            return []

        summary_match = re.search(r'<div class="profile_summary">\s*(.*?)\s*</div>', page, flags=re.DOTALL)
        if not summary_match:
            return []

        summary_html = summary_match.group(1)
        segments = []
        cursor = 0
        image_pattern = re.compile(r'<img\b[^>]*class="[^"]*\bemoticon\b[^"]*"[^>]*>', flags=re.DOTALL)
        for image_match in image_pattern.finditer(summary_html):
            text = self._clean_html_text(summary_html[cursor:image_match.start()])
            if text:
                segments.append({"type": "text", "text": text})

            image_html = image_match.group(0)
            src_match = re.search(r'\bsrc="([^"]+)"', image_html)
            alt_match = re.search(r'\balt="([^"]*)"', image_html)
            if src_match:
                url = html.unescape(src_match.group(1)).replace("\\/", "/")
                if url.startswith("//"):
                    url = f"https:{url}"
                segments.append(
                    {
                        "type": "emoticon",
                        "name": self._clean_html_text(alt_match.group(1)) if alt_match else "",
                        "url": url,
                    }
                )
            cursor = image_match.end()

        tail_text = self._clean_html_text(summary_html[cursor:])
        if tail_text:
            segments.append({"type": "text", "text": tail_text})

        return segments[:12]

    def get_personaname(self) -> str:
        return self._fetch_user_data().get("personaname", "Unknown")

    def get_online_status(self) -> int:
        return self._fetch_user_data().get("personastate", -1)

    def get_timecreated(self) -> str:
        timestamp = self._fetch_user_data().get("timecreated")
        if not timestamp:
            return "Информация о дате\nсоздания профиля\nскрыта"

        dt = datetime.datetime.fromtimestamp(timestamp)
        return dt.strftime("Профиль был создан\n%d.%m.%Y")

    def get_avatar_url(self) -> str:
        return self._fetch_user_data().get("avatarfull", "")

    def get_profile_background_url(self) -> str:
        if self._profile_background_url is None:
            self._profile_background_url = self._fetch_profile_background_url()
        return self._profile_background_url

    def get_featured_badge(self) -> dict:
        if self._featured_badge is None:
            self._featured_badge = self._fetch_featured_badge()
        return self._featured_badge

    def get_ban_status(self) -> dict:
        if self._ban_status is None:
            self._ban_status = self._fetch_ban_status()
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
                "include_played_free_games": 1,
            },
        )
        return int(data.get("response", {}).get("game_count", 0) or 0)

    def _fetch_games_count_from_profile_page(self) -> int | None:
        page = self._get_profile_page()
        if not page:
            return None

        games_match = re.search(
            r'<a href="[^"]*/games/\?tab=all">\s*'
            r'<span class="count_link_label">Игры</span>&nbsp;\s*'
            r'<span class="profile_count_link_total">\s*([0-9]+)\s*</span>',
            page,
            flags=re.DOTALL,
        )
        if not games_match:
            return None
        return int(games_match.group(1))

    def _fetch_last_online_text(self) -> str:
        user_data = self._fetch_user_data()
        personastate = int(user_data.get("personastate", -1) or -1)
        if personastate in (1, 3):
            return ""

        lastlogoff = user_data.get("lastlogoff")
        if not lastlogoff:
            return ""

        seconds_ago = max(0, int(datetime.datetime.now().timestamp()) - int(lastlogoff))
        return f"Был в сети: {self._format_relative_time(seconds_ago)} назад"

    @staticmethod
    def _format_relative_time(seconds: int) -> str:
        minutes = seconds // 60
        if minutes < 1:
            return "только что"
        if minutes < 60:
            return f"{minutes} мин."

        hours = minutes // 60
        if hours < 24:
            rest_minutes = minutes % 60
            if rest_minutes:
                return f"{hours} ч., {rest_minutes} мин."
            return f"{hours} ч."

        days = hours // 24
        if days < 30:
            return f"{days} дн."

        months = days // 30
        if months < 12:
            return f"{months} мес."

        years = days // 365
        return f"{years} г."

    def _fetch_ban_status(self) -> dict:
        data = self._get_json(
            "https://api.steampowered.com/ISteamUser/GetPlayerBans/v1/",
            {
                "key": self.api_key,
                "steamids": self.steam_id,
            },
        )
        player = (data.get("players") or [{}])[0]

        ban_status = BanStatus(
            community_banned=bool(player.get("CommunityBanned", False)),
            vac_banned=bool(player.get("VACBanned", False)),
            vac_bans=int(player.get("NumberOfVACBans", 0) or 0),
            game_bans=int(player.get("NumberOfGameBans", 0) or 0),
            days_since_last_ban=int(player.get("DaysSinceLastBan", 0) or 0),
            economy_ban=player.get("EconomyBan", "none") or "none",
            profile_ban_text=self._fetch_profile_ban_text(),
        )
        return ban_status.__dict__

    def _fetch_profile_ban_text(self) -> str:
        page = self._get_profile_page()
        if not page:
            return ""

        ban_match = re.search(r'<div class="profile_ban_status">(.*?)</div>', page, flags=re.DOTALL)
        if not ban_match:
            return ""
        return self._clean_html_text(ban_match.group(1))

    def _fetch_featured_badge(self) -> dict:
        page = self._get_profile_page()
        if not page:
            return {}

        badge_match = re.search(
            r'<a[^>]+class="favorite_badge"[^>]*>(.*?)</a>',
            page,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if not badge_match:
            return {}

        badge_html = badge_match.group(1)
        icon_match = re.search(r'<img[^>]+src="([^"]+)"', badge_html)
        tooltip_match = re.search(r'data-tooltip-html="([^"]*)"', badge_html, flags=re.DOTALL)
        name_match = re.search(r'<div class="name ellipsis">(.*?)</div>', badge_html, flags=re.DOTALL)
        xp_match = re.search(r'<div class="xp">(.*?)</div>', badge_html, flags=re.DOTALL)

        if not name_match:
            return {}

        icon_url = html.unescape(icon_match.group(1)) if icon_match else ""
        if icon_url.startswith("//"):
            icon_url = f"https:{icon_url}"

        badge = FeaturedBadge(
            name=self._clean_html_text(name_match.group(1)),
            xp=self._clean_html_text(xp_match.group(1)) if xp_match else "",
            icon_url=icon_url,
            tooltip=self._clean_html_text(tooltip_match.group(1)) if tooltip_match else "",
        )
        return badge.__dict__

    def _fetch_profile_background_url(self) -> str:
        page = self._get_profile_page()
        if not page:
            return ""

        candidates = []
        patterns = [
            r'<div[^>]+class="[^"]*profile_animated_background[^"]*"[^>]*>.*?<video[^>]+poster="([^"]+)"',
            r'<div[^>]+class="[^"]*profile_background_image_content[^"]*"[^>]*>.*?<img[^>]+src="([^"]+)"',
            r'data-profile-background-url="([^"]+)"',
            r'background-image:\s*url\(([^)]+)\)',
        ]

        for pattern in patterns:
            candidates.extend(re.findall(pattern, page, flags=re.DOTALL | re.IGNORECASE))

        for candidate in candidates:
            url = html.unescape(candidate).strip().strip('"').strip("'").strip()
            if url.startswith("//"):
                url = f"https:{url}"
            if not url.startswith("http"):
                continue

            lower_url = url.lower()
            if any(part in lower_url for part in ["avatar", "capsule", "header", ".webm", ".mp4"]):
                continue
            if "steamstatic" not in lower_url and "steamcommunity" not in lower_url:
                continue

            return url

        return ""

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

    def get_recent_games(self, count: int = 2) -> list:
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
                    header_url=f"https://cdn.akamai.steamstatic.com/steam/apps/{game.get('appid')}/header.jpg",
                ).__dict__
                for game in games[:count]
                if game.get("appid")
            ]

            if len(self._recent_games) < count:
                existing = {game.get("appid") or game.get("name") for game in self._recent_games}
                for game in self._fetch_recent_games_from_profile_page(count):
                    game_key = game.get("appid") or game.get("name")
                    if game_key not in existing:
                        self._recent_games.append(game)
                        existing.add(game_key)
                    if len(self._recent_games) >= count:
                        break
        return self._recent_games[:count]

    def get_recent_total_minutes(self) -> int:
        return sum(game.get("playtime_2weeks", 0) for game in self.get_recent_games())

    def get_recent_total_text(self) -> str:
        if self._recent_total_text:
            return self._recent_total_text

        total_minutes = self.get_recent_total_minutes()
        if not total_minutes:
            return ""
        return f"{format_hours(total_minutes)} за последние 2 недели"

    def _fetch_recent_games_from_profile_page(self, count: int) -> list:
        page = self._get_profile_page()
        if not page:
            return []

        total_match = re.search(
            r'class="recentgame_quicklinks recentgame_recentplaytime">\s*<div>(.*?)</div>',
            page,
            flags=re.DOTALL,
        )
        if total_match:
            self._recent_total_text = self._clean_html_text(total_match.group(1))

        section_start = page.find('<div class="recent_games">')
        section = page[section_start:] if section_start >= 0 else page
        blocks = re.split(r'<div class="recent_game">', section)[1:]

        games = []
        for block in blocks[:count]:
            appid_match = re.search(r"steamcommunity\.com/app/(\d+)", block)
            name_match = re.search(r'<div class="game_name">\s*<a[^>]*>(.*?)</a>', block, flags=re.DOTALL)
            image_match = re.search(r'<img class="game_capsule" src="([^"]+)"', block)
            details_match = re.search(r'<div class="game_info_details">(.*?)</div>', block, flags=re.DOTALL)

            if not name_match:
                continue

            details = self._clean_html_text(details_match.group(1)) if details_match else ""
            details_parts = [part.strip() for part in details.split("|") if part.strip()]
            total_text = self._normalize_total_playtime_text(details_parts[0] if details_parts else "")

            games.append(
                RecentGame(
                    appid=int(appid_match.group(1)) if appid_match else None,
                    name=self._clean_html_text(name_match.group(1)),
                    playtime_2weeks=0,
                    playtime_forever=0,
                    recent_text=details_parts[1] if len(details_parts) > 1 else "",
                    total_text=total_text,
                    header_url=html.unescape(image_match.group(1)) if image_match else "",
                ).__dict__
            )

        return games

    @staticmethod
    def _normalize_total_playtime_text(value: str) -> str:
        value = value.strip()
        if not value:
            return ""
        if value.lower().startswith("всего:"):
            hours_text = value.split(":", 1)[1].strip()
            return f"всего: {SteamAPI._ensure_float_hours_text(hours_text)}"

        match = re.match(r"(.+?)\s+всего$", value, flags=re.IGNORECASE)
        if match:
            return f"всего: {SteamAPI._ensure_float_hours_text(match.group(1).strip())}"

        return value

    @staticmethod
    def _ensure_float_hours_text(value: str) -> str:
        match = re.match(r"^(\d+)\s*ч\.$", value.strip())
        if match:
            return f"{match.group(1)},0 ч."
        return value

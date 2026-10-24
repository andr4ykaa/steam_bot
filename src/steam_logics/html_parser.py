import html
import re
from bs4 import BeautifulSoup, NavigableString, Tag

from src.steam_logics.models import FeaturedBadge, RecentGame


def normalize_steam_url(value: str) -> str:
    url = html.unescape((value or "").strip()).replace("\\/", "/").strip('"').strip("'").strip()
    if url.startswith("//"):
        url = f"https:{url}"
    return url


def clean_html_text(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"\s+", " ", value)
    return value.strip(" |")


def clean_node_text(node: Tag | None, separator: str = " ") -> str:
    if node is None:
        return ""
    return clean_html_text(node.get_text(separator=separator, strip=True))


class SteamProfileHtmlParser:
    def __init__(self, page: str):
        self.page = page or ""
        self.soup = BeautifulSoup(self.page, "html.parser")

    def user_data(self) -> dict:
        avatar_node = self.soup.select_one(".playerAvatar img")
        status_node = self.soup.select_one(".playerAvatar")
        status_classes = status_node.get("class", []) if status_node else []
        status_class = " ".join(status_classes)

        if "in-game" in status_class:
            personastate = 7
        elif "offline" in status_class:
            personastate = 0
        elif "online" in status_class:
            personastate = 1
        else:
            personastate = -1

        return {
            "personaname": clean_node_text(self.soup.select_one(".actual_persona_name")) or "Unknown",
            "realname": clean_node_text(self.soup.select_one(".header_real_name bdi")),
            "location": self.location(),
            "avatarfull": normalize_steam_url(avatar_node.get("src", "")) if avatar_node else "",
            "personastate": personastate,
        }

    def location(self) -> str:
        location_node = self.soup.select_one(".header_location")
        if not location_node:
            return ""

        clone = BeautifulSoup(str(location_node), "html.parser").select_one(".header_location")
        for flag in clone.select(".profile_flag"):
            flag.decompose()
        return clean_node_text(clone)

    def location_flag_url(self) -> str:
        flag_node = self.soup.select_one(".header_location img.profile_flag")
        return normalize_steam_url(flag_node.get("src", "")) if flag_node else ""

    def profile_summary_segments(self) -> list[dict]:
        summary_node = self.soup.select_one(".profile_summary")
        if not summary_node:
            return []

        segments: list[dict] = []
        text_parts: list[str] = []

        def flush_text() -> None:
            text = clean_html_text(" ".join(text_parts))
            text_parts.clear()
            if text:
                segments.append({"type": "text", "text": text})

        def walk(node) -> None:
            if isinstance(node, NavigableString):
                text_parts.append(str(node))
                return
            if not isinstance(node, Tag):
                return
            if node.name == "br":
                text_parts.append(" | ")
                return
            classes = node.get("class", [])
            if node.name == "img" and "emoticon" in classes:
                flush_text()
                url = normalize_steam_url(node.get("src", ""))
                if url:
                    segments.append(
                        {
                            "type": "emoticon",
                            "name": clean_html_text(node.get("alt", "")),
                            "url": url,
                        }
                    )
                return
            for child in node.children:
                walk(child)

        for child in summary_node.children:
            walk(child)
        flush_text()
        return segments[:12]

    def games_count(self) -> int | None:
        for link in self.soup.select('a[href*="/games/?tab=all"]'):
            label = clean_node_text(link.select_one(".count_link_label"))
            total = clean_node_text(link.select_one(".profile_count_link_total"))
            if label.lower() == "игры" and total.isdigit():
                return int(total)
        return None

    def profile_ban_text(self) -> str:
        return clean_node_text(self.soup.select_one(".profile_ban_status"))

    def featured_badge(self) -> FeaturedBadge | None:
        badge_node = self.soup.select_one("a.favorite_badge")
        if not badge_node:
            return None

        name = clean_node_text(badge_node.select_one(".name.ellipsis"))
        if not name:
            return None

        icon_node = badge_node.select_one("img")
        return FeaturedBadge(
            name=name,
            xp=clean_node_text(badge_node.select_one(".xp")),
            icon_url=normalize_steam_url(icon_node.get("src", "")) if icon_node else "",
            tooltip=clean_html_text(badge_node.get("data-tooltip-html", "")),
        )

    def profile_background_url(self) -> str:
        candidates = []

        video_node = self.soup.select_one(".profile_animated_background video[poster]")
        if video_node:
            candidates.append(video_node.get("poster", ""))

        image_node = self.soup.select_one(".profile_background_image_content img")
        if image_node:
            candidates.append(image_node.get("src", ""))

        for node in self.soup.select("[data-profile-background-url]"):
            candidates.append(node.get("data-profile-background-url", ""))

        for node in self.soup.select("[style]"):
            style = node.get("style", "")
            candidates.extend(re.findall(r"background-image:\s*url\(([^)]+)\)", style, flags=re.IGNORECASE))

        candidates.extend(re.findall(r"background-image:\s*url\(([^)]+)\)", self.page, flags=re.IGNORECASE))

        for candidate in candidates:
            url = normalize_steam_url(candidate)
            if not url.startswith("http"):
                continue

            lower_url = url.lower()
            if any(part in lower_url for part in ["avatar", "capsule", "header", ".webm", ".mp4"]):
                continue
            if "steamstatic" not in lower_url and "steamcommunity" not in lower_url:
                continue

            return url

        return ""

    def recent_total_text(self) -> str:
        return clean_node_text(self.soup.select_one(".recentgame_quicklinks.recentgame_recentplaytime div"))

    def recent_games(self, count: int) -> list[RecentGame]:
        games = []
        for block in self.soup.select(".recent_game")[:count]:
            link = block.select_one(".game_name a")
            if not link:
                continue

            href = link.get("href", "")
            appid_match = re.search(r"steamcommunity\.com/app/(\d+)", href)
            image_node = block.select_one("img.game_capsule")
            details_text = clean_node_text(block.select_one(".game_info_details"), separator="|")
            details_parts = [part.strip() for part in details_text.split("|") if part.strip()]

            games.append(
                RecentGame(
                    appid=int(appid_match.group(1)) if appid_match else None,
                    name=clean_node_text(link),
                    playtime_2weeks=0,
                    playtime_forever=0,
                    recent_text=details_parts[1] if len(details_parts) > 1 else "",
                    total_text=self.normalize_total_playtime_text(details_parts[0] if details_parts else ""),
                    header_url=normalize_steam_url(image_node.get("src", "")) if image_node else "",
                )
            )

        return games

    @staticmethod
    def normalize_total_playtime_text(value: str) -> str:
        value = value.strip()
        if not value:
            return ""
        if value.lower().startswith("всего:"):
            hours_text = value.split(":", 1)[1].strip()
            return f"всего: {SteamProfileHtmlParser.ensure_float_hours_text(hours_text)}"

        match = re.match(r"(.+?)\s+всего$", value, flags=re.IGNORECASE)
        if match:
            return f"всего: {SteamProfileHtmlParser.ensure_float_hours_text(match.group(1).strip())}"

        return value

    @staticmethod
    def ensure_float_hours_text(value: str) -> str:
        match = re.match(r"^(\d+)\s*ч\.$", value.strip())
        if match:
            return f"{match.group(1)},0 ч."
        return value

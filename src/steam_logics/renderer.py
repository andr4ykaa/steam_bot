import logging
import re
import threading
import warnings
from collections import OrderedDict
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Callable, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.config import get_render_image_cache_items, get_render_image_cache_max_mb
from src.steam_logics.formatters import (
    format_hours,
    format_last_online_text,
    format_profile_created_at,
    sanitize_display_text,
)
from src.steam_logics.http_client import get_bytes, get_json
from src.steam_logics.level_badges import level_badge_bucket, level_badge_url
from src.steam_logics.models import BanStatus, SteamProfileData, steam_app_header_url
from src.steam_logics.url_safety import is_allowed_asset_url

CANVAS_SIZE = (1000, 650)
AVATAR_SIZE = (180, 180)
AVATAR_POSITION = (58, 50)
STATUS_POSITION = (680, 62)
LAST_ONLINE_POSITION = (680, 102)
TIMECREATED_POSITION = (58, 264)
FEATURED_BADGE_POSITION = (680, 198)
FEATURED_BADGE_ICON_SIZE = (46, 46)
BAN_STATUS_POSITION = (680, 270)
BAN_STATUS_RIGHT = 946
NAME_POSITION = (292, 66)
NAME_MAX_WIDTH = 352
NAME_MIN_FONT_SIZE = 24
REALNAME_POSITION = (292, 118)
LOCATION_POSITION = (292, 116)
LOCATION_MAX_WIDTH = 352
PROFILE_SUMMARY_MAX_WIDTH = 352
PROFILE_SUMMARY_EMOTICON_SIZE = 20
PROFILE_SUMMARY_GAP = 4
LEVEL_TEXT_POSITION = (680, 144)
LEVEL_NUM_POSITION = (800, 134)
LEVEL_BADGE_POSITION = (812, 134)
LEVEL_BADGE_SIZE = 50
RECENT_TITLE_POSITION = (58, 374)
RECENT_TOTAL_POSITION = (620, 374)
RECENT_TOTAL_RIGHT = 946
RECENT_FIRST_GAME_Y = 419
RECENT_GAME_HEIGHT = 88
RECENT_GAME_GAP = 14
RECENT_HEADER_SIZE = (185, 69)

FONTS_DIR = Path(__file__).parent.parent / "resources"
FONT_PATH = str(FONTS_DIR / "NotoSans-Medium.ttf")

FALLBACK_FONT_CANDIDATES = (
    # Windows
    Path("C:/Windows/Fonts/himalaya.ttf"),
    Path("C:/Windows/Fonts/seguisym.ttf"),
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/msgothic.ttc"),
    # Common Linux Noto/DejaVu locations
    Path("/usr/share/fonts/truetype/noto/NotoSansTibetan-Regular.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSansMath-Regular.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    # macOS
    Path("/System/Library/Fonts/Apple Symbols.ttf"),
    Path("/System/Library/Fonts/PingFang.ttc"),
)
FALLBACK_FONT_PATHS = tuple(
    str(path) for path in FALLBACK_FONT_CANDIDATES if path.is_file()
)

STATUS_COLORS = {
    0: (137, 137, 137),
    1: (87, 203, 222),
    2: (238, 91, 91),
    3: (180, 190, 204),
    4: (150, 158, 170),
    5: (87, 203, 222),
    6: (87, 203, 222),
    7: (140, 196, 38),
}

STATUS_TEXTS = {
    0: "Не в сети",
    1: "В сети",
    2: "Занят",
    3: "В сети, нет на месте",
    4: "Спит",
    5: "Хочет обменяться",
    6: "Хочет играть",
    7: "В игре",
}


_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}
_LEVEL_BADGE_CACHE: dict[int, Image.Image] = {}
_LEVEL_BADGE_SPRITE_CACHE: dict[int, Image.Image] = {}
_RENDER_IMAGE_CACHE: OrderedDict[tuple, Image.Image] = OrderedDict()
_RENDER_IMAGE_CACHE_BYTES = 0
_RENDER_CACHE_LOCK = threading.RLock()
_GLYPH_SUPPORT_CACHE: dict[tuple[int, str], bool] = {}

MAX_IMAGE_PIXELS = 25_000_000
MAX_IMAGE_DIMENSION = 8192
MAX_IMAGE_ASPECT_RATIO = 100
ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "GIF", "WEBP"}
ADULT_ONLY_CONTENT_DESCRIPTOR_IDS = frozenset({3, 4})


def _get_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    key = (path, size)
    with _RENDER_CACHE_LOCK:
        font = _FONT_CACHE.get(key)
        if font:
            return font

    font = ImageFont.truetype(path, size)
    with _RENDER_CACHE_LOCK:
        _FONT_CACHE[key] = font
    return font


def _font_supports_character(
    font: ImageFont.FreeTypeFont, character: str
) -> bool:
    if character in {"\n", "\r", "\t", "\u200d"} or character.isspace():
        return True

    key = (id(font), character)
    with _RENDER_CACHE_LOCK:
        cached = _GLYPH_SUPPORT_CACHE.get(key)
        if cached is not None:
            return cached

    try:
        glyph = bytes(font.getmask(character))
        missing = bytes(font.getmask("\U0010ffff"))
        supported = glyph != missing
    except (OSError, ValueError):
        supported = False

    with _RENDER_CACHE_LOCK:
        _GLYPH_SUPPORT_CACHE[key] = supported
    return supported


def _fallback_fonts(size: int) -> tuple[ImageFont.FreeTypeFont, ...]:
    fonts = []
    for path in FALLBACK_FONT_PATHS:
        try:
            fonts.append(_get_font(path, size))
        except OSError:
            continue
    return tuple(fonts)


def _font_for_character(
    primary: ImageFont.FreeTypeFont, character: str
) -> ImageFont.FreeTypeFont:
    if _font_supports_character(primary, character):
        return primary
    for fallback in _fallback_fonts(primary.size):
        if _font_supports_character(fallback, character):
            return fallback
    return primary


def _font_runs(
    text: str, primary: ImageFont.FreeTypeFont
) -> list[tuple[str, ImageFont.FreeTypeFont]]:
    runs: list[tuple[str, ImageFont.FreeTypeFont]] = []
    for character in text:
        font = _font_for_character(primary, character)
        if runs and runs[-1][1] is font:
            runs[-1] = (runs[-1][0] + character, font)
        else:
            runs.append((character, font))
    return runs


def _fallback_text_width(
    draw: ImageDraw.Draw, text: str, primary: ImageFont.FreeTypeFont
) -> int:
    lines = text.split("\n")
    return round(
        max(
            (
                sum(
                    draw.textlength(run, font=font)
                    for run, font in _font_runs(line, primary)
                )
                for line in lines
            ),
            default=0,
        )
    )


def _draw_text_with_fallback(
    draw: ImageDraw.Draw,
    position: Tuple[int, int],
    text: str,
    primary: ImageFont.FreeTypeFont,
    fill: Tuple[int, int, int],
) -> None:
    lines = text.split("\n")
    line_height = primary.size + 4
    for line_index, line in enumerate(lines):
        cursor_x = float(position[0])
        y = position[1] + line_index * line_height
        for run, font in _font_runs(line, primary):
            draw.text((cursor_x, y), run, font=font, fill=fill)
            cursor_x += draw.textlength(run, font=font)


def _sanitize_render_text(value: str) -> str:
    return "\n".join(
        sanitize_display_text(line) for line in str(value or "").split("\n")
    )


def _get_cached_image(key: tuple) -> Optional[Image.Image]:
    with _RENDER_CACHE_LOCK:
        image = _RENDER_IMAGE_CACHE.get(key)
        if image is None:
            return None
        _RENDER_IMAGE_CACHE.move_to_end(key)
        return image


def _set_cached_image(key: tuple, image: Image.Image) -> Image.Image:
    global _RENDER_IMAGE_CACHE_BYTES
    max_items = get_render_image_cache_items()
    max_bytes = get_render_image_cache_max_mb() * 1024 * 1024
    image_bytes = _estimated_image_bytes(image)
    if max_items <= 0 or max_bytes <= 0 or image_bytes > max_bytes:
        return image

    with _RENDER_CACHE_LOCK:
        previous = _RENDER_IMAGE_CACHE.get(key)
        if previous is not None:
            _RENDER_IMAGE_CACHE_BYTES -= _estimated_image_bytes(previous)
        _RENDER_IMAGE_CACHE[key] = image
        _RENDER_IMAGE_CACHE_BYTES += image_bytes
        _RENDER_IMAGE_CACHE.move_to_end(key)
        while (
            len(_RENDER_IMAGE_CACHE) > max_items
            or _RENDER_IMAGE_CACHE_BYTES > max_bytes
        ):
            _, evicted = _RENDER_IMAGE_CACHE.popitem(last=False)
            _RENDER_IMAGE_CACHE_BYTES -= _estimated_image_bytes(evicted)
    return image


def _estimated_image_bytes(image: Image.Image) -> int:
    bands = len(image.getbands()) if hasattr(image, "getbands") else 4
    return max(1, image.width) * max(1, image.height) * max(1, bands)


def _renderer_cache_snapshot() -> dict:
    with _RENDER_CACHE_LOCK:
        return {
            "fonts": len(_FONT_CACHE),
            "level_badges": len(_LEVEL_BADGE_CACHE),
            "images": len(_RENDER_IMAGE_CACHE),
            "image_bytes": _RENDER_IMAGE_CACHE_BYTES,
        }


def get_renderer_cache_snapshot() -> dict:
    return _renderer_cache_snapshot()


def _safe_asset_bytes_loader(url: str) -> bytes:
    return get_bytes(url, url_validator=is_allowed_asset_url)


@lru_cache(maxsize=512)
def _get_steam_app_media(appid: int) -> tuple[str, bool]:
    payload = get_json(
        "https://store.steampowered.com/api/appdetails",
        {"appids": str(appid), "l": "english", "cc": "us"},
    )
    entry = payload.get(str(appid), {})
    details = entry.get("data", {}) if entry.get("success") else {}
    if not isinstance(details, dict):
        return "", False

    try:
        required_age = int(details.get("required_age", 0) or 0)
    except (TypeError, ValueError):
        required_age = 0

    descriptor_ids = {
        int(value)
        for value in details.get("content_descriptors", {}).get("ids", [])
        if str(value).isdigit()
    }
    is_age_restricted = (
        required_age >= 18
        or bool(descriptor_ids & ADULT_ONLY_CONTENT_DESCRIPTOR_IDS)
        or {1, 5}.issubset(descriptor_ids)
    )
    return str(details.get("header_image", "") or ""), is_age_restricted


class ProfileRenderer:
    def __init__(
        self,
        profile: SteamProfileData,
        bytes_loader: Callable[[str], bytes] = _safe_asset_bytes_loader,
    ):
        self.profile = profile
        self._get_bytes = bytes_loader
        self.background: Optional[Image.Image] = None
        self.fonts = {}
        self._initialize()

    def _initialize(self):
        self._load_fonts()
        self._load_background()

    def _load_fonts(self):
        try:
            self.fonts = {
                "status": _get_font(FONT_PATH, 30),
                "last_online": _get_font(FONT_PATH, 15),
                "time_created": _get_font(FONT_PATH, 21),
                "name": _get_font(FONT_PATH, 34),
                "realname": _get_font(FONT_PATH, 26),
                "location": _get_font(FONT_PATH, 15),
                "profile_summary": _get_font(FONT_PATH, 15),
                "level": _get_font(FONT_PATH, 26),
                "level_small": _get_font(FONT_PATH, 22),
                "level_tiny": _get_font(FONT_PATH, 18),
                "level_label": _get_font(FONT_PATH, 29),
                "recent_title": _get_font(FONT_PATH, 23),
                "recent_total": _get_font(FONT_PATH, 20),
                "recent_game": _get_font(FONT_PATH, 20),
                "recent_meta": _get_font(FONT_PATH, 16),
                "badge_name": _get_font(FONT_PATH, 17),
                "badge_xp": _get_font(FONT_PATH, 15),
                "ban_primary": _get_font(FONT_PATH, 15),
                "ban_secondary": _get_font(FONT_PATH, 17),
                "games_count": _get_font(FONT_PATH, 17),
            }
        except IOError as e:
            logging.error(f"Font loading failed: {e}")
            self._load_fallback_fonts()

    def _load_fallback_fonts(self):
        self.fonts = {
            key: ImageFont.load_default()
            for key in [
                "status",
                "last_online",
                "time_created",
                "name",
                "realname",
                "location",
                "profile_summary",
                "level",
                "level_small",
                "level_tiny",
                "level_label",
                "recent_title",
                "recent_total",
                "recent_game",
                "recent_meta",
                "badge_name",
                "badge_xp",
                "ban_primary",
                "ban_secondary",
                "games_count",
            ]
        }

    def _load_background(self):
        background = None
        background_url = self.profile.profile_background_url

        try:
            if background_url:
                cache_key = ("background", background_url, CANVAS_SIZE)
                background = _get_cached_image(cache_key)
                if background is None:
                    background_bytes = self._get_bytes(background_url)
                    if background_bytes:
                        raw_background = self._open_remote_image(background_bytes)
                        background = self._prepare_background(raw_background)
                        _set_cached_image(cache_key, background)
        except Exception as e:
            logging.error(f"Profile background load failed: {e}")
            background = None

        if background is None:
            cache_key = ("background", "generated-gradient", CANVAS_SIZE)
            background = _get_cached_image(cache_key)
            if background is None:
                background = self._prepare_background(
                    self._create_fallback_background()
                )
                _set_cached_image(cache_key, background)

        self.background = background.copy()

    @staticmethod
    def _create_fallback_background() -> Image.Image:
        """Create a project-owned fallback without redistributing artwork."""
        width, height = CANVAS_SIZE
        image = Image.new("RGBA", CANVAS_SIZE)
        pixels = image.load()
        start = (29, 32, 84)
        end = (10, 11, 28)
        for y in range(height):
            ratio = y / max(height - 1, 1)
            color = tuple(
                round(first + (last - first) * ratio)
                for first, last in zip(start, end)
            ) + (255,)
            for x in range(width):
                pixels[x, y] = color
        return image

    def _prepare_background(self, background: Image.Image) -> Image.Image:
        background = self._cover_image(background, CANVAS_SIZE)
        background = background.filter(ImageFilter.GaussianBlur(radius=1.2))
        overlay = Image.new("RGBA", CANVAS_SIZE, (8, 8, 26, 168))
        return Image.alpha_composite(background, overlay)

    @staticmethod
    def _cover_image(image: Image.Image, size: Tuple[int, int]) -> Image.Image:
        target_width, target_height = size
        width, height = image.size
        scale = max(target_width / width, target_height / height)
        resized_size = (round(width * scale), round(height * scale))
        image = image.resize(resized_size, Image.Resampling.LANCZOS)

        left = (image.width - target_width) // 2
        top = (image.height - target_height) // 2
        return image.crop(
            (left, top, left + target_width, top + target_height)
        ).convert("RGBA")

    def _draw_avatar(self):
        try:
            avatar_url = self.profile.avatar_url
            avatar = self._load_resized_url_image("avatar", avatar_url, AVATAR_SIZE)
            if not avatar:
                return
            self.background.paste(avatar, AVATAR_POSITION, avatar)
        except Exception as e:
            logging.error(f"Avatar load failed: {e}")

    def _load_resized_url_image(
        self,
        kind: str,
        url: str,
        size: Tuple[int, int],
        resample=Image.Resampling.LANCZOS,
    ) -> Optional[Image.Image]:
        if not url:
            return None

        cache_key = (kind, url, size)
        image = _get_cached_image(cache_key)
        if image:
            return image

        image_bytes = self._get_bytes(url)
        if not image_bytes:
            return None

        image = self._open_remote_image(image_bytes).resize(size, resample)
        return _set_cached_image(cache_key, image)

    @staticmethod
    def _open_remote_image(image_bytes: bytes) -> Image.Image:
        return ProfileRenderer._open_safe_image(BytesIO(image_bytes))

    @staticmethod
    def _open_safe_image(source) -> Image.Image:
        image = None
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                image = Image.open(source)
                width, height = image.width, image.height
                if width <= 0 or height <= 0:
                    raise ValueError(f"Image dimensions are invalid: {width}x{height}")
                if width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
                    raise ValueError(
                        f"Image dimensions are too large: {width}x{height}"
                    )
                if width * height > MAX_IMAGE_PIXELS:
                    raise ValueError(
                        f"Image pixel count is too large: {width}x{height}"
                    )
                if max(width / height, height / width) > MAX_IMAGE_ASPECT_RATIO:
                    raise ValueError(
                        f"Image aspect ratio is too large: {width}x{height}"
                    )
                image_format = (getattr(image, "format", "") or "").upper()
                if image_format not in ALLOWED_IMAGE_FORMATS:
                    raise ValueError(
                        f"Unsupported image format: {image_format or 'unknown'}"
                    )
                image.load()
                return image.convert("RGBA")
        finally:
            if image is not None:
                close = getattr(image, "close", None)
                if callable(close):
                    close()

    def _load_scaled_url_image(
        self, kind: str, url: str, target_height: int
    ) -> Optional[Image.Image]:
        if not url:
            return None
        cache_key = (kind, url, target_height)
        image = _get_cached_image(cache_key)
        if image:
            return image
        image_bytes = self._get_bytes(url)
        if not image_bytes:
            return None
        image = self._open_remote_image(image_bytes)
        scale = target_height / max(image.height, 1)
        size = (max(1, round(image.width * scale)), target_height)
        return _set_cached_image(
            cache_key, image.resize(size, Image.Resampling.LANCZOS)
        )

    def _load_emoticon(self, name: str, url: str) -> Optional[Image.Image]:
        if not url:
            return None

        try:
            return self._load_scaled_url_image(
                "emoticon", url, PROFILE_SUMMARY_EMOTICON_SIZE
            )
        except Exception as e:
            logging.error(f"Emoticon load failed: {e}")
            return None

    def _load_flag(self, code: str, url: str) -> Optional[Image.Image]:
        code = (code or "").lower()
        if code and re.fullmatch(r"[a-z]{2}", code) is None:
            return None
        if not url:
            return None

        try:
            return self._load_resized_url_image("flag", url, (18, 12))
        except Exception as e:
            logging.error(f"Flag load failed: {e}")
            return None

    def _draw_text_element(
        self,
        draw: ImageDraw.Draw,
        position: Tuple[int, int],
        text: str,
        font_key: str,
        color: Tuple[int, int, int] = (255, 255, 255),
    ):
        text = _sanitize_render_text(text)
        if not text:
            return

        try:
            _draw_text_with_fallback(
                draw, position, text, self.fonts[font_key], color
            )
        except KeyError:
            logging.error(f"Font {font_key} not found")
        except Exception as e:
            logging.error(f"Text drawing error: {e}")

    def _draw_right_aligned_text(
        self,
        draw: ImageDraw.Draw,
        right: int,
        y: int,
        text: str,
        font_key: str,
        color: Tuple[int, int, int] = (255, 255, 255),
    ):
        if not text:
            return

        font = self.fonts.get(font_key)
        if not font:
            self._draw_text_element(draw, (right, y), text, font_key, color)
            return

        text = sanitize_display_text(text)
        text_width = self._text_width(draw, text, font)
        _draw_text_with_fallback(
            draw, (right - text_width, y), text, font, color
        )

    def _draw_centered_text(
        self,
        draw: ImageDraw.Draw,
        center: Tuple[int, int],
        text: str,
        font_key: str,
        color: Tuple[int, int, int] = (255, 255, 255),
    ) -> None:
        font = self.fonts.get(font_key)
        if not font or not text:
            return

        text = sanitize_display_text(text)
        width = self._text_width(draw, text, font)
        bbox = draw.textbbox((0, 0), "Ag", font=font)
        height = bbox[3] - bbox[1]
        _draw_text_with_fallback(
            draw,
            (center[0] - width // 2, center[1] - height // 2 - bbox[1]),
            text,
            font,
            color,
        )

    def _text_width(
        self,
        draw: ImageDraw.Draw, text: str, font: ImageFont.FreeTypeFont
    ) -> int:
        return _fallback_text_width(draw, text, font)

    def _truncate_to_width(
        self,
        draw: ImageDraw.Draw,
        text: str,
        font: ImageFont.FreeTypeFont,
        max_width: int,
    ) -> str:
        text = sanitize_display_text(text)
        if max_width <= 0:
            return ""
        if self._text_width(draw, text, font) <= max_width:
            return text

        suffix = "…"
        if self._text_width(draw, suffix, font) > max_width:
            return ""
        trimmed = text
        while (
            trimmed
            and self._text_width(draw, trimmed.rstrip() + suffix, font) > max_width
        ):
            trimmed = trimmed[:-1]
        return trimmed.rstrip() + suffix if trimmed else suffix

    def _draw_fitted_text(
        self,
        draw: ImageDraw.Draw,
        position: Tuple[int, int],
        text: str,
        max_width: int,
        font_path: str,
        start_size: int,
        min_size: int,
        color: Tuple[int, int, int] = (255, 255, 255),
    ):
        text = sanitize_display_text(text)
        if not text:
            return

        font = self.fonts.get("name")
        for size in range(start_size, min_size - 1, -1):
            try:
                font = _get_font(font_path, size)
            except IOError:
                break
            if self._text_width(draw, text, font) <= max_width:
                break

        fitted_text = self._truncate_to_width(draw, text, font, max_width)
        _draw_text_with_fallback(draw, position, fitted_text, font, color)

    def _draw_colored_right_aligned_parts(
        self,
        draw: ImageDraw.Draw,
        right: int,
        y: int,
        parts: list[tuple[str, Tuple[int, int, int]]],
        font_key: str,
    ):
        font = self.fonts.get(font_key)
        if not font:
            return

        widths = []
        total_width = 0
        for text, _color in parts:
            width = self._text_width(draw, text, font)
            widths.append(width)
            total_width += width

        x = right - total_width
        for index, (text, color) in enumerate(parts):
            width = widths[index]
            _draw_text_with_fallback(draw, (x, y), text, font, color)
            x += width

    def _draw_colored_left_aligned_parts(
        self,
        draw: ImageDraw.Draw,
        x: int,
        y: int,
        parts: list[tuple[str, Tuple[int, int, int]]],
        font_key: str,
        max_width: int | None = None,
    ):
        font = self.fonts.get(font_key)
        if not font:
            return

        cursor_x = x
        for text, color in parts:
            if max_width is not None:
                remaining_width = max_width - (cursor_x - x)
                text = self._truncate_to_width(draw, text, font, remaining_width)
            if not text:
                break

            _draw_text_with_fallback(draw, (cursor_x, y), text, font, color)
            cursor_x += self._text_width(draw, text, font)
            if max_width is not None and cursor_x - x >= max_width:
                break

    def _draw_status(self, draw: ImageDraw.Draw):
        status = self.profile.online_status
        text = STATUS_TEXTS.get(status, "Статус неизвестен")
        color = STATUS_COLORS.get(status, (255, 255, 255))
        self._draw_text_element(draw, STATUS_POSITION, text, "status", color)

        current_game_name = self.profile.get_current_game_name()
        if current_game_name:
            font = self.fonts.get("last_online")
            if font:
                current_game_name = self._truncate_to_width(
                    draw,
                    current_game_name,
                    font,
                    BAN_STATUS_RIGHT - LAST_ONLINE_POSITION[0],
                )
            self._draw_text_element(
                draw,
                LAST_ONLINE_POSITION,
                current_game_name,
                "last_online",
                color,
            )
            return

        last_online_text = format_last_online_text(
            self.profile.online_status, self.profile.last_logoff_timestamp
        )
        if last_online_text:
            self._draw_text_element(
                draw,
                LAST_ONLINE_POSITION,
                last_online_text,
                "last_online",
                (150, 158, 170),
            )

    def _draw_names(self, draw: ImageDraw.Draw):
        self._draw_fitted_text(
            draw,
            NAME_POSITION,
            self.profile.personaname,
            NAME_MAX_WIDTH,
            FONT_PATH,
            34,
            NAME_MIN_FONT_SIZE,
        )

        next_y = LOCATION_POSITION[1]
        realname = self.profile.realname
        if realname:
            self._draw_text_element(draw, REALNAME_POSITION, realname, "realname")
            next_y = REALNAME_POSITION[1] + 34

        location = self.profile.location
        if location:
            location_x = LOCATION_POSITION[0]
            flag_url = self.profile.location_flag_url
            country_code = self.profile.location_country_code
            flag = self._load_flag(country_code, flag_url)
            if flag:
                self.background.paste(flag, (location_x, next_y + 4), flag)
                location_x += flag.width + 6

            self._draw_fitted_text(
                draw,
                (location_x, next_y),
                location,
                LOCATION_MAX_WIDTH - (location_x - LOCATION_POSITION[0]),
                FONT_PATH,
                15,
                12,
                (205, 210, 220),
            )
            next_y += 24

        self._draw_profile_summary(draw, next_y)

    def _draw_profile_summary(self, draw: ImageDraw.Draw, y: int):
        segments = self.profile.profile_summary_segments
        if not segments:
            return

        font = self.fonts.get("profile_summary")
        if not font:
            return

        x = NAME_POSITION[0]
        max_x = NAME_POSITION[0] + PROFILE_SUMMARY_MAX_WIDTH
        baseline_y = y
        for segment in segments:
            kind = segment.get("type")
            if kind == "emoticon":
                image = self._load_emoticon(
                    segment.get("name", ""), segment.get("url", "")
                )
                if not image:
                    continue
                if x + image.width > max_x:
                    break
                self.background.paste(image, (x, baseline_y - 1), image)
                x += image.width + PROFILE_SUMMARY_GAP
                continue

            text = segment.get("text", "")
            if not text:
                continue
            text = self._truncate_to_width(draw, text, font, max_x - x)
            if not text:
                break
            _draw_text_with_fallback(
                draw, (x, baseline_y), text, font, (205, 210, 220)
            )
            x += self._text_width(draw, text, font) + PROFILE_SUMMARY_GAP
            if x >= max_x:
                break

    def _draw_time_created(self, draw: ImageDraw.Draw):
        time_text = format_profile_created_at(self.profile.timecreated_timestamp)
        self._draw_text_element(draw, TIMECREATED_POSITION, time_text, "time_created")

    def _draw_level_badge(self, level: int):
        try:
            crop = self._get_level_badge(level)
            self.background.paste(crop, LEVEL_BADGE_POSITION, crop)
        except Exception as e:
            logging.error(f"Level badge error: {e}")

    def _get_level_badge(self, level: int) -> Image.Image:
        with _RENDER_CACHE_LOCK:
            cached = _LEVEL_BADGE_CACHE.get(level)
            if cached:
                return cached

        sprite_url = level_badge_url(level)
        if sprite_url:
            sprite = self._get_level_sprite(level, sprite_url)
            if sprite is not None:
                frame_height = sprite.height // 10
                frame_index = (level // 10) % 10
                if frame_height > 0:
                    crop = sprite.crop(
                        (
                            0,
                            frame_height * frame_index,
                            sprite.width,
                            frame_height * (frame_index + 1),
                        )
                    ).resize(
                        (LEVEL_BADGE_SIZE, LEVEL_BADGE_SIZE),
                        Image.Resampling.LANCZOS,
                    )
                    with _RENDER_CACHE_LOCK:
                        _LEVEL_BADGE_CACHE[level] = crop
                    return crop

        colors = (
            (155, 155, 155),
            (192, 41, 66),
            (217, 91, 67),
            (254, 204, 35),
            (70, 122, 60),
            (78, 141, 219),
            (118, 82, 201),
            (194, 82, 201),
            (84, 36, 55),
            (153, 124, 82),
        )
        color = colors[(max(level, 0) // 10) % len(colors)]
        crop = Image.new("RGBA", (LEVEL_BADGE_SIZE, LEVEL_BADGE_SIZE))
        draw = ImageDraw.Draw(crop)
        draw.ellipse(
            (2, 2, LEVEL_BADGE_SIZE - 3, LEVEL_BADGE_SIZE - 3),
            fill=(*color, 34),
            outline=(*color, 255),
            width=3,
        )
        draw.ellipse(
            (7, 7, LEVEL_BADGE_SIZE - 8, LEVEL_BADGE_SIZE - 8),
            outline=(*color, 150),
            width=1,
        )

        with _RENDER_CACHE_LOCK:
            _LEVEL_BADGE_CACHE[level] = crop
        return crop

    def _get_level_sprite(self, level: int, url: str) -> Optional[Image.Image]:
        bucket = level_badge_bucket(level)
        with _RENDER_CACHE_LOCK:
            cached = _LEVEL_BADGE_SPRITE_CACHE.get(bucket)
            if cached:
                return cached

        image_bytes = self._get_bytes(url)
        if not image_bytes:
            return None

        try:
            sprite = self._open_remote_image(image_bytes)
        except (OSError, ValueError) as error:
            logging.warning("Level badge sprite rejected: %s", error)
            return None

        with _RENDER_CACHE_LOCK:
            _LEVEL_BADGE_SPRITE_CACHE[bucket] = sprite
        return sprite

    def _draw_level_text(self, draw: ImageDraw.Draw, level: int):
        self._draw_text_element(draw, LEVEL_TEXT_POSITION, "Уровень", "level_label")

        if level >= 1000:
            font_key = "level_tiny"
        elif level >= 100:
            font_key = "level_small"
        else:
            font_key = "level"
        font = self.fonts.get(font_key)
        if not font:
            self._draw_text_element(draw, LEVEL_NUM_POSITION, str(level), font_key)
            return

        text = str(level)
        badge_x, badge_y = LEVEL_BADGE_POSITION
        text_bbox = draw.textbbox((0, 0), text, font=font)
        text_width = text_bbox[2] - text_bbox[0]
        text_height = text_bbox[3] - text_bbox[1]
        text_x = badge_x + (LEVEL_BADGE_SIZE - text_width) / 2 - text_bbox[0]
        text_y = badge_y + (LEVEL_BADGE_SIZE - text_height) / 2 - text_bbox[1]
        draw.text((text_x, text_y), text, font=font, fill=(255, 255, 255))

    @staticmethod
    def _format_hours(minutes: int) -> str:
        return format_hours(minutes)

    @staticmethod
    def _truncate_text(text: str, limit: int) -> str:
        text = sanitize_display_text(text)
        if len(text) <= limit:
            return text
        return text[: limit - 1].rstrip() + "…"

    def _load_game_header(
        self, url: str, appid: int | None = None
    ) -> Optional[Image.Image]:
        candidates = list(
            dict.fromkeys(
                candidate
                for candidate in (url, steam_app_header_url(appid))
                if candidate
            )
        )
        for candidate in candidates:
            try:
                image = self._load_resized_url_image(
                    "game_header", candidate, RECENT_HEADER_SIZE
                )
                if image:
                    return image
            except Exception as error:
                logging.warning("Game header candidate rejected: %s", error)

        if appid:
            store_header_url, _ = _get_steam_app_media(appid)
            if store_header_url and store_header_url not in candidates:
                try:
                    return self._load_resized_url_image(
                        "game_header", store_header_url, RECENT_HEADER_SIZE
                    )
                except Exception as error:
                    logging.warning("Steam Store header rejected: %s", error)
        return None

    def _load_badge_icon(self, url: str) -> Optional[Image.Image]:
        if not url:
            return None

        try:
            return self._load_resized_url_image(
                "badge_icon", url, FEATURED_BADGE_ICON_SIZE
            )
        except Exception as e:
            logging.error(f"Featured badge icon load failed: {e}")
            return None

    def _draw_featured_badge(self, draw: ImageDraw.Draw):
        badge = self.profile.featured_badge
        if not badge:
            return

        x, y = FEATURED_BADGE_POSITION
        icon = self._load_badge_icon(badge.icon_url)
        if icon:
            self.background.paste(icon, (x, y), icon)

        name = self._truncate_text(badge.name, 27)
        xp = badge.xp
        self._draw_text_element(
            draw, (x + 58, y + 4), name, "badge_name", (245, 245, 248)
        )
        self._draw_text_element(draw, (x + 58, y + 27), xp, "badge_xp", (205, 205, 215))

    @staticmethod
    def _format_economy_ban(economy_ban: str) -> str:
        economy_ban = (economy_ban or "none").lower()
        if economy_ban == "none":
            return "нет"
        if economy_ban == "probation":
            return "огр."
        if economy_ban == "banned":
            return "бан"
        return economy_ban

    def _build_ban_lines(
        self, ban_status: BanStatus
    ) -> list[list[tuple[str, Tuple[int, int, int]]]]:
        vac_bans = ban_status.vac_bans
        game_bans = ban_status.game_bans
        economy_ban = ban_status.economy_ban
        economy_text = self._format_economy_ban(economy_ban)
        community_banned = ban_status.community_banned
        profile_ban_text = ban_status.profile_ban_text
        days_since_last_ban = ban_status.days_since_last_ban

        red = (236, 92, 104)
        white = (226, 229, 236)
        separator = (170, 176, 186)

        if vac_bans:
            vac_text = f"VAC: {vac_bans}"
            if days_since_last_ban and not game_bans:
                vac_text += f" ({days_since_last_ban} дн.)"
            vac_color = red
        else:
            vac_text = "VAC: нет"
            vac_color = white

        if game_bans:
            game_text = f"Game: {game_bans}"
            if days_since_last_ban and not vac_bans:
                game_text += f" ({days_since_last_ban} дн.)"
            game_color = red
        else:
            game_text = "Game: нет"
            game_color = white

        community_text = f"Community: {'бан' if community_banned else 'нет'}"
        community_color = red if community_banned else white
        trade_text = f"Trade: {economy_text}"
        trade_color = red if economy_text != "нет" else white

        first_line = [(vac_text, vac_color), (", ", separator), (game_text, game_color)]
        second_line = [
            (community_text, community_color),
            (", ", separator),
            (trade_text, trade_color),
        ]
        if vac_bans and game_bans and days_since_last_ban:
            first_line.extend(
                [(", ", separator), (f"посл.: {days_since_last_ban} дн.", red)]
            )
        has_structured_ban = (
            vac_bans or game_bans or community_banned or economy_text != "нет"
        )
        if profile_ban_text and not has_structured_ban:
            second_line.extend([(", ", separator), (profile_ban_text, red)])

        return [first_line, second_line]

    def _draw_ban_status(self, draw: ImageDraw.Draw):
        ban_status = self.profile.ban_status
        if not ban_status:
            return

        ban_lines = self._build_ban_lines(ban_status)
        y = BAN_STATUS_POSITION[1]
        max_width = BAN_STATUS_RIGHT - BAN_STATUS_POSITION[0]

        for index, line in enumerate(ban_lines):
            self._draw_colored_left_aligned_parts(
                draw,
                BAN_STATUS_POSITION[0],
                y + index * 18,
                line,
                "ban_secondary",
                max_width=max_width,
            )

    def _draw_games_count(self, draw: ImageDraw.Draw):
        games_count = self.profile.games_count
        if not games_count:
            return

        self._draw_text_element(
            draw,
            (BAN_STATUS_POSITION[0], BAN_STATUS_POSITION[1] + 46),
            f"Игры: {games_count}",
            "games_count",
            (150, 158, 170),
        )

    def _draw_recent_games(self, draw: ImageDraw.Draw):
        games = self.profile.get_recent_games()
        total_text = self.profile.recent_total_text

        self._draw_text_element(
            draw, RECENT_TITLE_POSITION, "Недавняя активность", "recent_title"
        )
        if total_text:
            self._draw_right_aligned_text(
                draw,
                RECENT_TOTAL_RIGHT,
                RECENT_TOTAL_POSITION[1],
                total_text,
                "recent_total",
            )

        if not games:
            self._draw_text_element(
                draw,
                (40, RECENT_FIRST_GAME_Y),
                "Недавно сыгранные игры скрыты или отсутствуют",
                "recent_meta",
                (180, 180, 190),
            )
            return

        for index, game in enumerate(games):
            y = RECENT_FIRST_GAME_Y + index * (RECENT_GAME_HEIGHT + RECENT_GAME_GAP)
            draw.rectangle(
                (58, y - 8, 946, y + RECENT_GAME_HEIGHT), fill=(5, 7, 20, 205)
            )

            header = self._load_game_header(game.header_url, game.appid)
            if header:
                self.background.paste(header, (74, y + 10), header)
            else:
                self._draw_game_header_placeholder(
                    draw, (74, y + 10), game.name, game.appid
                )

            name = self._truncate_text(game.name, 34)
            self._draw_text_element(draw, (290, y + 16), name, "recent_game")

            recent_text = (
                game.recent_text
                or f"за 2 недели: {self._format_hours(game.playtime_2weeks)}"
            )
            total_text = (
                game.total_text or f"всего: {self._format_hours(game.playtime_forever)}"
            )
            self._draw_text_element(
                draw, (290, y + 52), recent_text, "recent_meta", (205, 205, 215)
            )
            self._draw_text_element(
                draw, (680, y + 52), total_text, "recent_meta", (205, 205, 215)
            )

    def _draw_game_header_placeholder(
        self,
        draw: ImageDraw.Draw,
        position: Tuple[int, int],
        game_name: str,
        appid: int | None = None,
    ) -> None:
        x, y = position
        width, height = RECENT_HEADER_SIZE
        draw.rounded_rectangle(
            (x, y, x + width, y + height),
            radius=4,
            fill=(18, 22, 38, 235),
            outline=(55, 65, 90),
        )

        is_age_restricted = False
        if appid:
            _, is_age_restricted = _get_steam_app_media(appid)
        if is_age_restricted:
            draw.rounded_rectangle(
                (x, y, x + width, y + height),
                radius=4,
                fill=(54, 15, 23, 240),
                outline=(190, 62, 78),
                width=2,
            )
            placeholder_text = "18+"
            color = (255, 220, 224)
        else:
            words = [word for word in re.split(r"\W+", game_name.upper()) if word]
            placeholder_text = "".join(word[0] for word in words[:3]) or "?"
            color = (210, 218, 235)
        self._draw_centered_text(
            draw,
            (x + width // 2, y + height // 2),
            placeholder_text,
            "recent_game",
            color,
        )

    def generate_profile(self) -> Image.Image:
        try:
            draw = ImageDraw.Draw(self.background)

            self._draw_avatar()
            self._draw_names(draw)
            self._draw_status(draw)
            self._draw_time_created(draw)

            level = self.profile.level
            if level >= 0:
                self._draw_level_badge(level)
                self._draw_level_text(draw, level)

            self._draw_featured_badge(draw)
            self._draw_ban_status(draw)
            self._draw_games_count(draw)
            self._draw_recent_games(draw)

            return self.background
        except Exception as e:
            logging.error(f"Profile generation failed: {e}")
            raise

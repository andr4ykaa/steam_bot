import datetime
import unicodedata


def sanitize_display_text(value: str) -> str:
    """Remove unsafe/non-rendering code points without breaking emoji ZWJ sequences."""
    return "".join(
        character
        for character in str(value or "")
        if not 0xE0000 <= ord(character) <= 0xE007F
        and not 0xFE00 <= ord(character) <= 0xFE0F
        and not 0xE0100 <= ord(character) <= 0xE01EF
        and unicodedata.category(character) not in {"Cc", "Cs"}
    )


def format_hours(minutes: int) -> str:
    minutes = max(0, int(minutes or 0))
    if minutes < 60:
        return f"{minutes} мин."
    if minutes % 60 == 0:
        return f"{minutes // 60} ч."
    rounded_hours = round(minutes / 60, 1)
    if rounded_hours.is_integer():
        return f"{int(rounded_hours)} ч."
    return f"{rounded_hours:.1f}".replace(".", ",") + " ч."


def format_profile_created_at(timestamp: int | None) -> str:
    if not timestamp:
        return "Информация о дате\nсоздания профиля\nскрыта"

    created_at = datetime.datetime.fromtimestamp(int(timestamp), tz=datetime.UTC)
    return created_at.strftime("Профиль был создан\n%d.%m.%Y")


def format_relative_time(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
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


def format_last_online_text(
    online_status: int,
    last_logoff_timestamp: int | None,
    now_timestamp: int | None = None,
) -> str:
    if online_status != 0:
        return ""
    if not last_logoff_timestamp:
        return ""

    now = int(now_timestamp or datetime.datetime.now(tz=datetime.UTC).timestamp())
    seconds_ago = max(0, now - int(last_logoff_timestamp))
    return f"Был в сети: {format_relative_time(seconds_ago)} назад"

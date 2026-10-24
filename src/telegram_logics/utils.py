import re


def clean_profile_input(value: str) -> str:
    return (value or "").strip()


def clean_inline_profile_input(value: str) -> str:
    value = clean_profile_input(value)
    for prefix in ("Собираю Steam-карточку:", "Steam-карточка:"):
        if value.lower().startswith(prefix.lower()):
            return clean_profile_input(value[len(prefix) :])
    return value


def is_profile_input_candidate(value: str) -> bool:
    value = clean_profile_input(value)
    if not value:
        return False
    if re.search(r"\b7656119\d{10}\b", value):
        return True
    if "steamcommunity.com/id/" in value.lower() or "steamcommunity.com/profiles/" in value.lower():
        return True
    if any(char.isspace() for char in value):
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{3,64}", value))


def can_generate_from_inline_query(value: str) -> bool:
    value = clean_profile_input(value)
    return is_profile_input_candidate(value)

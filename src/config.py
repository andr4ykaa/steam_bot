import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"

_ENV_LOADED = False


def load_env(path: Path = ENV_PATH):
    global _ENV_LOADED
    if _ENV_LOADED:
        return

    _ENV_LOADED = True
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(name, value)


def get_env(name: str, default: str = "", required: bool = False) -> str:
    load_env()
    value = os.environ.get(name, default)
    if required and not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def get_steam_api_key() -> str:
    return get_env("STEAM_API_KEY", required=True)


def get_default_steam_profile() -> str:
    return get_env("STEAM_PROFILE_INPUT", "tankovvv")


def get_telegram_bot_token() -> str:
    return get_env("TELEGRAM_BOT_TOKEN")

from urllib.parse import urlsplit


MAX_ASSET_URL_LENGTH = 2048
ALLOWED_ASSET_HOST_SUFFIXES = (
    "steamstatic.com",
    "steamusercontent.com",
    "steamcommunity.com",
    "akamaihd.net",
)


def is_allowed_asset_url(url: str) -> bool:
    if not url or len(url) > MAX_ASSET_URL_LENGTH:
        return False

    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False

    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if port not in (None, 443):
        return False

    hostname = parsed.hostname.lower().rstrip(".")
    return any(
        hostname == suffix or hostname.endswith(f".{suffix}")
        for suffix in ALLOWED_ASSET_HOST_SUFFIXES
    )

import atexit
import logging
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx


USER_AGENT = "Mozilla/5.0 steam-bot-profile-renderer"
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_ASSET_BYTES = 16 * 1024 * 1024

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

_client: httpx.Client | None = None
_async_client: httpx.AsyncClient | None = None


class SteamRequestError(Exception):
    def __init__(
        self,
        kind: str,
        url: str,
        status_code: int | None = None,
        response_body: str = "",
        original: Exception | None = None,
    ):
        self.kind = kind
        self.url = url
        self.status_code = status_code
        self.response_body = response_body
        self.original = original
        status_part = f", status={status_code}" if status_code else ""
        super().__init__(f"Steam {kind} request failed: {url}{status_part}")


def _create_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(DEFAULT_TIMEOUT_SECONDS),
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        follow_redirects=True,
    )


def _create_async_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(DEFAULT_TIMEOUT_SECONDS),
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        follow_redirects=True,
    )


def _get_client() -> httpx.Client:
    global _client
    if _client is None or _client.is_closed:
        _client = _create_client()
    return _client


def _get_async_client() -> httpx.AsyncClient:
    global _async_client
    if _async_client is None or _async_client.is_closed:
        _async_client = _create_async_client()
    return _async_client


def _safe_url(url: str) -> str:
    parts = urlsplit(url)
    if not parts.query:
        return url
    safe_query = "&".join(
        f"{key}=***" if key.lower() == "key" else item
        for item in parts.query.split("&")
        for key in [item.split("=", 1)[0]]
    )
    return urlunsplit((parts.scheme, parts.netloc, parts.path, safe_query, parts.fragment))


def _build_request_error(kind: str, url: str, error: Exception) -> SteamRequestError:
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None)
    body = ""
    if response is not None:
        try:
            body = (getattr(response, "text", "") or "")[:300].replace("\n", " ").replace("\r", " ")
        except httpx.ResponseNotRead:
            body = ""
    return SteamRequestError(kind=kind, url=_safe_url(url), status_code=status, response_body=body, original=error)


def _log_request_error(error: SteamRequestError) -> None:
    body_part = f", body={error.response_body!r}" if error.response_body else ""
    logging.error(
        "HTTP %s request failed: %s, url=%s, status=%s%s",
        error.kind,
        type(error.original).__name__ if error.original else type(error).__name__,
        error.url,
        error.status_code,
        body_part,
    )
    logging.debug("HTTP request traceback", exc_info=error.original)


def _handle_request_error(kind: str, url: str, error: Exception, raise_errors: bool) -> None:
    request_error = _build_request_error(kind, url, error)
    _log_request_error(request_error)
    if raise_errors:
        raise request_error from error


def close_http_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        _client.close()
    _client = None


async def async_close_http_client() -> None:
    global _async_client
    if _async_client is not None and not _async_client.is_closed:
        await _async_client.aclose()
    _async_client = None


atexit.register(close_http_client)


def get_json(url: str, params: dict[str, Any] | None = None, raise_errors: bool = False) -> dict:
    try:
        response = _get_client().get(url, params=params)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error("JSON", str(httpx.URL(url, params=params or {})), e, raise_errors)
        return {}


def get_text(url: str, params: dict[str, Any] | None = None, raise_errors: bool = False) -> str:
    try:
        response = _get_client().get(url, params=params)
        response.raise_for_status()
        return response.text
    except httpx.HTTPError as e:
        _handle_request_error("text", str(httpx.URL(url, params=params or {})), e, raise_errors)
        return ""


def get_bytes(
    url: str,
    params: dict[str, Any] | None = None,
    raise_errors: bool = False,
    max_bytes: int = MAX_ASSET_BYTES,
) -> bytes:
    try:
        with _get_client().stream("GET", url, params=params) as response:
            response.raise_for_status()
            content_length = int(response.headers.get("content-length", "0") or 0)
            if content_length > max_bytes:
                raise ValueError(f"Response is too large: {content_length} bytes")
            chunks = []
            total = 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} bytes")
                chunks.append(chunk)
            return b"".join(chunks)
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error("bytes", str(httpx.URL(url, params=params or {})), e, raise_errors)
        return b""


async def async_get_json(url: str, params: dict[str, Any] | None = None, raise_errors: bool = False) -> dict:
    try:
        response = await _get_async_client().get(url, params=params)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error("async JSON", str(httpx.URL(url, params=params or {})), e, raise_errors)
        return {}


async def async_get_text(url: str, params: dict[str, Any] | None = None, raise_errors: bool = False) -> str:
    try:
        response = await _get_async_client().get(url, params=params)
        response.raise_for_status()
        return response.text
    except httpx.HTTPError as e:
        _handle_request_error("async text", str(httpx.URL(url, params=params or {})), e, raise_errors)
        return ""


async def async_get_bytes(
    url: str,
    params: dict[str, Any] | None = None,
    raise_errors: bool = False,
    max_bytes: int = MAX_ASSET_BYTES,
) -> bytes:
    try:
        async with _get_async_client().stream("GET", url, params=params) as response:
            response.raise_for_status()
            content_length = int(response.headers.get("content-length", "0") or 0)
            if content_length > max_bytes:
                raise ValueError(f"Response is too large: {content_length} bytes")
            chunks = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} bytes")
                chunks.append(chunk)
            return b"".join(chunks)
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error("async bytes", str(httpx.URL(url, params=params or {})), e, raise_errors)
        return b""

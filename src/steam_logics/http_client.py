import atexit
import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from src.steam_logics.safe_transport import (
    PublicAsyncHTTPTransport,
    PublicHTTPTransport,
)

USER_AGENT = "Mozilla/5.0 steam-bot-profile-renderer"
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_ASSET_BYTES = 16 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024
MAX_REDIRECTS = 3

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
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(DEFAULT_TIMEOUT_SECONDS),
        limits=limits,
        transport=PublicHTTPTransport(limits=limits),
        follow_redirects=False,
        trust_env=False,
    )


def _create_async_client() -> httpx.AsyncClient:
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(DEFAULT_TIMEOUT_SECONDS),
        limits=limits,
        transport=PublicAsyncHTTPTransport(limits=limits),
        follow_redirects=False,
        trust_env=False,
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
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, safe_query, parts.fragment)
    )


def _request_url(url: str, params: dict[str, Any] | None) -> str:
    """Build a request URL without deleting a query already present in *url*."""

    if params is None:
        return str(httpx.URL(url))
    return str(httpx.URL(url, params=params))


def _build_request_error(kind: str, url: str, error: Exception) -> SteamRequestError:
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None)
    body = ""
    if response is not None:
        try:
            body = (
                (getattr(response, "text", "") or "")[:300]
                .replace("\n", " ")
                .replace("\r", " ")
            )
        except httpx.ResponseNotRead:
            body = ""
    return SteamRequestError(
        kind=kind,
        url=_safe_url(url),
        status_code=status,
        response_body=body,
        original=error,
    )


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


def _handle_request_error(
    kind: str,
    url: str,
    error: Exception,
    raise_errors: bool,
    log_errors: bool = True,
) -> None:
    request_error = _build_request_error(kind, url, error)
    if log_errors:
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


def get_json(
    url: str, params: dict[str, Any] | None = None, raise_errors: bool = False
) -> dict:
    try:
        content = _get_limited_content(
            url,
            params=params,
            max_bytes=MAX_TEXT_BYTES,
            url_validator=_same_origin_validator(url),
            max_redirects=MAX_REDIRECTS,
        )
        return httpx.Response(200, content=content).json()
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error(
            "JSON", _request_url(url, params), e, raise_errors
        )
        return {}


def get_text(
    url: str, params: dict[str, Any] | None = None, raise_errors: bool = False
) -> str:
    try:
        content = _get_limited_content(
            url,
            params=params,
            max_bytes=MAX_TEXT_BYTES,
            url_validator=_same_origin_validator(url),
            max_redirects=MAX_REDIRECTS,
        )
        return content.decode("utf-8", errors="replace")
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error(
            "text", _request_url(url, params), e, raise_errors
        )
        return ""


def get_bytes(
    url: str,
    params: dict[str, Any] | None = None,
    raise_errors: bool = False,
    max_bytes: int = MAX_ASSET_BYTES,
    url_validator: Callable[[str], bool] | None = None,
    max_redirects: int = MAX_REDIRECTS,
) -> bytes:
    try:
        return _get_limited_content(
            url,
            params=params,
            max_bytes=max_bytes,
            url_validator=url_validator,
            max_redirects=max_redirects,
        )
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error(
            "bytes", _request_url(url, params), e, raise_errors
        )
        return b""


async def async_get_json(
    url: str, params: dict[str, Any] | None = None, raise_errors: bool = False
) -> dict:
    try:
        content = await _async_get_limited_content(
            url,
            params=params,
            max_bytes=MAX_TEXT_BYTES,
            url_validator=_same_origin_validator(url),
            max_redirects=MAX_REDIRECTS,
        )
        return httpx.Response(200, content=content).json()
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error(
            "async JSON", _request_url(url, params), e, raise_errors
        )
        return {}


async def async_get_text(
    url: str, params: dict[str, Any] | None = None, raise_errors: bool = False
) -> str:
    try:
        content = await _async_get_limited_content(
            url,
            params=params,
            max_bytes=MAX_TEXT_BYTES,
            url_validator=_same_origin_validator(url),
            max_redirects=MAX_REDIRECTS,
        )
        return content.decode("utf-8", errors="replace")
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error(
            "async text", _request_url(url, params), e, raise_errors
        )
        return ""


async def async_get_bytes(
    url: str,
    params: dict[str, Any] | None = None,
    raise_errors: bool = False,
    max_bytes: int = MAX_ASSET_BYTES,
    url_validator: Callable[[str], bool] | None = None,
    max_redirects: int = MAX_REDIRECTS,
    log_errors: bool = True,
) -> bytes:
    try:
        return await _async_get_limited_content(
            url,
            params=params,
            max_bytes=max_bytes,
            url_validator=url_validator,
            max_redirects=max_redirects,
        )
    except (httpx.HTTPError, ValueError) as e:
        _handle_request_error(
            "async bytes",
            _request_url(url, params),
            e,
            raise_errors,
            log_errors=log_errors,
        )
        return b""


def _validated_url(url: str, validator: Callable[[str], bool] | None) -> None:
    if validator is not None and not validator(url):
        raise ValueError(f"URL failed the security policy: {_safe_url(url)}")


def _same_origin_validator(initial_url: str) -> Callable[[str], bool]:
    """Allow HTTPS redirects only within the request's original origin."""

    def origin(url: str) -> tuple[str, str, int] | None:
        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError:
            return None
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            return None
        if parsed.username is not None or parsed.password is not None:
            return None
        return (parsed.scheme.lower(), parsed.hostname.lower(), port or 443)

    expected_origin = origin(initial_url)
    return lambda candidate_url: (
        expected_origin is not None and origin(candidate_url) == expected_origin
    )


def _redirect_target(response: httpx.Response, current_url: str) -> str | None:
    if response.status_code not in {301, 302, 303, 307, 308}:
        return None
    location = response.headers.get("location")
    if not location:
        raise ValueError("Redirect response has no Location header")
    return urljoin(current_url, location)


def _get_limited_content(
    url: str,
    *,
    params: dict[str, Any] | None,
    max_bytes: int,
    url_validator: Callable[[str], bool] | None = None,
    max_redirects: int = 0,
) -> bytes:
    current_url = _request_url(url, params)
    for redirect_count in range(max_redirects + 1):
        _validated_url(current_url, url_validator)
        with _get_client().stream(
            "GET", current_url, follow_redirects=False
        ) as response:
            target = _redirect_target(response, current_url)
            if target is not None:
                if redirect_count >= max_redirects:
                    raise ValueError(f"Response exceeded {max_redirects} redirects")
                _validated_url(target, url_validator)
                current_url = target
                continue
            response.raise_for_status()
            content_length = int(response.headers.get("content-length", "0") or 0)
            if content_length > max_bytes:
                raise ValueError(f"Response is too large: {content_length} bytes")
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} bytes")
                chunks.append(chunk)
            return b"".join(chunks)
    raise ValueError("Redirect handling terminated unexpectedly")


async def _async_get_limited_content(
    url: str,
    *,
    params: dict[str, Any] | None,
    max_bytes: int,
    url_validator: Callable[[str], bool] | None = None,
    max_redirects: int = 0,
) -> bytes:
    current_url = _request_url(url, params)
    for redirect_count in range(max_redirects + 1):
        _validated_url(current_url, url_validator)
        async with _get_async_client().stream(
            "GET", current_url, follow_redirects=False
        ) as response:
            target = _redirect_target(response, current_url)
            if target is not None:
                if redirect_count >= max_redirects:
                    raise ValueError(f"Response exceeded {max_redirects} redirects")
                _validated_url(target, url_validator)
                current_url = target
                continue
            response.raise_for_status()
            content_length = int(response.headers.get("content-length", "0") or 0)
            if content_length > max_bytes:
                raise ValueError(f"Response is too large: {content_length} bytes")
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} bytes")
                chunks.append(chunk)
            return b"".join(chunks)
    raise ValueError("Redirect handling terminated unexpectedly")

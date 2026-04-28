import atexit
import logging
from typing import Any

import httpx


USER_AGENT = "Mozilla/5.0 steam-bot-profile-renderer"
DEFAULT_TIMEOUT_SECONDS = 10.0

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

_client: httpx.Client | None = None
_async_client: httpx.AsyncClient | None = None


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


def _log_request_error(kind: str, error: Exception) -> None:
    status = getattr(getattr(error, "response", None), "status_code", None)
    status_part = f", status={status}" if status else ""
    logging.error(f"HTTP {kind} request failed: {type(error).__name__}{status_part}")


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


def get_json(url: str, params: dict[str, Any] | None = None) -> dict:
    try:
        response = _get_client().get(url, params=params)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as e:
        _log_request_error("JSON", e)
        return {}


def get_text(url: str, params: dict[str, Any] | None = None) -> str:
    try:
        response = _get_client().get(url, params=params)
        response.raise_for_status()
        return response.text
    except httpx.HTTPError as e:
        _log_request_error("text", e)
        return ""


def get_bytes(url: str, params: dict[str, Any] | None = None) -> bytes:
    try:
        response = _get_client().get(url, params=params)
        response.raise_for_status()
        return response.content
    except httpx.HTTPError as e:
        _log_request_error("bytes", e)
        return b""


async def async_get_json(url: str, params: dict[str, Any] | None = None) -> dict:
    try:
        response = await _get_async_client().get(url, params=params)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as e:
        _log_request_error("async JSON", e)
        return {}


async def async_get_text(url: str, params: dict[str, Any] | None = None) -> str:
    try:
        response = await _get_async_client().get(url, params=params)
        response.raise_for_status()
        return response.text
    except httpx.HTTPError as e:
        _log_request_error("async text", e)
        return ""


async def async_get_bytes(url: str, params: dict[str, Any] | None = None) -> bytes:
    try:
        response = await _get_async_client().get(url, params=params)
        response.raise_for_status()
        return response.content
    except httpx.HTTPError as e:
        _log_request_error("async bytes", e)
        return b""

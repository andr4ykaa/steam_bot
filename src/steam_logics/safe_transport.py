"""HTTP transports that pin outbound connections to prevalidated public IPs.

The default socket backends resolve a hostname during ``connect()``.  A separate
allowlist lookup before that call is vulnerable to DNS rebinding because the
answer can change between validation and connection.  These backends perform
the lookup once, reject every non-public answer, and pass an IP literal to the
real connector.  TLS still receives the original hostname from httpcore, so
certificate and SNI validation are unchanged.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Iterable
from typing import Any

import httpcore
import httpx


class UnsafeNetworkTargetError(ValueError):
    """Raised when DNS returns an address that is unsafe for outbound HTTP."""


def resolve_public_addresses(host: str, port: int) -> list[str]:
    """Resolve *host* once and return unique globally routable IP literals.

    The whole resolution is rejected if it contains any private, loopback,
    link-local, reserved, multicast or otherwise non-global address.  Failing
    closed on mixed answers prevents an attacker from steering a later retry
    toward an internal address.
    """

    try:
        records = socket.getaddrinfo(
            host,
            port,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise UnsafeNetworkTargetError(f"DNS resolution failed for {host}") from exc

    addresses: list[str] = []
    unsafe_addresses: list[str] = []
    for _family, _type, _proto, _canonname, sockaddr in records:
        address = str(sockaddr[0]).split("%", 1)[0]
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            unsafe_addresses.append(address)
            continue
        if not parsed.is_global:
            unsafe_addresses.append(address)
            continue
        normalized = str(parsed)
        if normalized not in addresses:
            addresses.append(normalized)

    if unsafe_addresses:
        raise UnsafeNetworkTargetError(
            f"DNS returned a non-public address for {host}"
        )
    if not addresses:
        raise UnsafeNetworkTargetError(f"DNS returned no public addresses for {host}")
    return addresses


class PublicSyncBackend(httpcore.NetworkBackend):
    """Synchronous httpcore backend that connects only to approved literals."""

    def __init__(self, backend: httpcore.NetworkBackend | None = None) -> None:
        self._backend = backend or httpcore.SyncBackend()

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        try:
            addresses = resolve_public_addresses(host, port)
        except UnsafeNetworkTargetError as exc:
            raise httpcore.ConnectError(str(exc)) from exc

        last_error: Exception | None = None
        for address in addresses:
            try:
                return self._backend.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except httpcore.NetworkError as exc:
                last_error = exc
        if last_error is None:  # Defensive: resolution guarantees a non-empty list.
            raise httpcore.ConnectError(f"No public address was usable for {host}")
        raise last_error

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        raise httpcore.ConnectError("Unix sockets are disabled for outbound HTTP")

    def sleep(self, seconds: float) -> None:
        self._backend.sleep(seconds)


class PublicAsyncBackend(httpcore.AsyncNetworkBackend):
    """Async httpcore backend that connects only to approved literals."""

    def __init__(self, backend: httpcore.AsyncNetworkBackend | None = None) -> None:
        self._backend = backend or httpcore.AnyIOBackend()

    async def connect_tcp(  # noqa: ASYNC109 - signature is defined by httpcore.
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            addresses = await asyncio.to_thread(resolve_public_addresses, host, port)
        except UnsafeNetworkTargetError as exc:
            raise httpcore.ConnectError(str(exc)) from exc

        last_error: Exception | None = None
        for address in addresses:
            try:
                return await self._backend.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except httpcore.NetworkError as exc:
                last_error = exc
        if last_error is None:  # Defensive: resolution guarantees a non-empty list.
            raise httpcore.ConnectError(f"No public address was usable for {host}")
        raise last_error

    async def connect_unix_socket(  # noqa: ASYNC109 - httpcore interface.
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("Unix sockets are disabled for outbound HTTP")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class PublicHTTPTransport(httpx.HTTPTransport):
    """httpx transport backed by :class:`PublicSyncBackend`."""

    def __init__(self, *, limits: httpx.Limits) -> None:
        super().__init__(trust_env=False, limits=limits)
        original_pool = self._pool
        self._pool = httpcore.ConnectionPool(
            ssl_context=original_pool._ssl_context,
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            network_backend=PublicSyncBackend(),
        )
        original_pool.close()


class PublicAsyncHTTPTransport(httpx.AsyncHTTPTransport):
    """httpx transport backed by :class:`PublicAsyncBackend`."""

    def __init__(self, *, limits: httpx.Limits) -> None:
        super().__init__(trust_env=False, limits=limits)
        original_pool = self._pool
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=original_pool._ssl_context,
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            network_backend=PublicAsyncBackend(),
        )

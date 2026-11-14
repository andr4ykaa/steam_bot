import socket
import unittest
from unittest.mock import patch

import httpcore

from src.steam_logics.safe_transport import (
    PublicAsyncBackend,
    PublicSyncBackend,
    UnsafeNetworkTargetError,
    resolve_public_addresses,
)


class RecordingSyncBackend:
    def __init__(self) -> None:
        self.hosts: list[str] = []

    def connect_tcp(self, host: str, port: int, **_kwargs):
        self.hosts.append(host)
        return object()


class RecordingAsyncBackend:
    def __init__(self) -> None:
        self.hosts: list[str] = []

    async def connect_tcp(self, host: str, port: int, **_kwargs):
        self.hosts.append(host)
        return object()


class PublicAddressResolutionTest(unittest.TestCase):
    def test_private_only_dns_answer_is_rejected(self) -> None:
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))
        ]
        with (
            patch("socket.getaddrinfo", return_value=records),
            self.assertRaises(UnsafeNetworkTargetError),
        ):
            resolve_public_addresses("cdn.steamstatic.com", 443)

    def test_mixed_public_and_private_dns_answer_is_rejected(self) -> None:
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
        ]
        with (
            patch("socket.getaddrinfo", return_value=records),
            self.assertRaises(UnsafeNetworkTargetError),
        ):
            resolve_public_addresses("cdn.steamstatic.com", 443)

    def test_public_dns_answers_are_deduplicated(self) -> None:
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                ("2606:2800:220:1:248:1893:25c8:1946", 443, 0, 0),
            ),
        ]
        with patch("socket.getaddrinfo", return_value=records):
            addresses = resolve_public_addresses("cdn.steamstatic.com", 443)

        self.assertEqual(
            addresses,
            ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"],
        )

    def test_sync_backend_connects_to_validated_ip_literal(self) -> None:
        recorder = RecordingSyncBackend()
        backend = PublicSyncBackend(recorder)

        with patch(
            "src.steam_logics.safe_transport.resolve_public_addresses",
            return_value=["93.184.216.34"],
        ):
            stream = backend.connect_tcp("cdn.steamstatic.com", 443)

        self.assertIsNotNone(stream)
        self.assertEqual(recorder.hosts, ["93.184.216.34"])

    def test_backend_maps_unsafe_resolution_to_connect_error(self) -> None:
        backend = PublicSyncBackend(RecordingSyncBackend())
        with (
            patch(
                "src.steam_logics.safe_transport.resolve_public_addresses",
                side_effect=UnsafeNetworkTargetError("unsafe"),
            ),
            self.assertRaises(httpcore.ConnectError),
        ):
            backend.connect_tcp("cdn.steamstatic.com", 443)


class AsyncPublicAddressResolutionTest(unittest.IsolatedAsyncioTestCase):
    async def test_async_backend_connects_to_validated_ip_literal(self) -> None:
        recorder = RecordingAsyncBackend()
        backend = PublicAsyncBackend(recorder)

        with patch(
            "src.steam_logics.safe_transport.resolve_public_addresses",
            return_value=["93.184.216.34"],
        ):
            stream = await backend.connect_tcp("cdn.steamstatic.com", 443)

        self.assertIsNotNone(stream)
        self.assertEqual(recorder.hosts, ["93.184.216.34"])


if __name__ == "__main__":
    unittest.main()

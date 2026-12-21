"""Tests for the LAN UDP client."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any
from unittest.mock import Mock

from custom_components.ultimate_govee.api.lan import LISTEN_PORT, GoveeLan


class FakeLoop:
    """Build protocols the way asyncio does, without opening the LAN ports."""

    def __init__(self) -> None:
        self.listener: asyncio.DatagramProtocol | None = None

    async def create_datagram_endpoint(
        self, protocol_factory: Callable[[], asyncio.DatagramProtocol], **kwargs: Any
    ) -> tuple[Mock, asyncio.DatagramProtocol]:
        protocol = protocol_factory()
        if kwargs.get("local_addr") == ("0.0.0.0", LISTEN_PORT):
            self.listener = protocol
        if sock := kwargs.get("sock"):
            sock.close()
        return Mock(), protocol


async def test_started_client_delivers_datagrams(socket_enabled: None) -> None:
    received: list[tuple[str, str, dict[str, Any], str]] = []
    loop = FakeLoop()
    lan = GoveeLan(loop, lambda *message: received.append(message))  # type: ignore[arg-type]

    await lan.async_start()
    assert loop.listener is not None
    data = {"device": "device-1", "ip": "192.0.2.1"}
    payload = json.dumps({"msg": {"cmd": "scan", "data": data}}).encode()
    loop.listener.datagram_received(payload, ("192.0.2.1", 4002))

    assert received == [("device-1", "scan", data, "192.0.2.1")]

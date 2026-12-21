"""Tests for the LAN UDP client."""

from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.ultimate_govee.api import lan as lan_api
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


async def test_a_reload_can_bind_the_port_again(
    socket_enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("0.0.0.0", 0))
        monkeypatch.setattr(lan_api, "LISTEN_PORT", probe.getsockname()[1])
    monkeypatch.setattr(GoveeLan, "async_scan", AsyncMock())
    loop = asyncio.get_running_loop()
    first, second = (GoveeLan(loop, Mock()) for _ in range(2))

    await first.async_start()
    await first.async_stop()
    await second.async_start()

    await second.async_stop()

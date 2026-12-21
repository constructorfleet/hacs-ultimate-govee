"""Tests for the diagnostics view of typed transport status."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ultimate_govee.const import DOMAIN
from custom_components.ultimate_govee.coordinator import GoveeCoordinator
from custom_components.ultimate_govee.diagnostics import async_get_config_entry_diagnostics


async def test_diagnostics_renders_typed_transport_status_as_json(
    hass: Any, tmp_path: Path
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"email": "user@example.com", "password": "secret"},
        options={"enable_lan": True, "enable_iot": False},
    )
    entry.add_to_hass(hass)
    coordinator = GoveeCoordinator(hass, entry, async_get_clientsession(hass), tmp_path)
    entry.runtime_data = coordinator

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["lan"]["enabled"] is True
    assert diagnostics["iot"]["enabled"] is False
    assert diagnostics["iot"]["connected"] is False
    assert diagnostics["transports"]["lan_udp"]["enabled"] is True
    assert diagnostics["transports"]["cloud_mqtt"]["enabled"] is False
    # The payload must survive Home Assistant's JSON serializer.
    assert json.loads(json.dumps(diagnostics))["transports"]["ble_gatt"]["kind"] == "ble_gatt"


async def test_diagnostics_redacts_account_and_device_identifiers(
    hass: Any, tmp_path: Path
) -> None:
    device_id = "11:22:AA:BB:CC:DD:EE:FF"
    ignored_id = "33:44:AA:BB:CC:DD:EE:00"
    ble_mac = "AA:BB:CC:DD:EE:FF"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"email": "user@example.com", "password": "secret"},
        options={"enable_iot": False, "ignored_devices": [ignored_id]},
    )
    entry.add_to_hass(hass)
    coordinator = GoveeCoordinator(hass, entry, async_get_clientsession(hass), tmp_path)
    entry.runtime_data = coordinator
    settings = {"device": device_id, "bleMac": ble_mac, "versionSoft": "1.0.0"}
    coordinator.fleet.refresh(
        [
            {
                "device": device_id,
                "sku": "H6001",
                "deviceName": "Lamp",
                "deviceExt": {"deviceSettings": json.dumps(settings)},
            }
        ]
    )

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    rendered = json.dumps(diagnostics)
    for identifier in ("user@example.com", device_id, ignored_id, ble_mac):
        assert identifier not in rendered
    assert diagnostics["devices"][0]["sku"] == "H6001"
    assert diagnostics["devices"][0]["settings"]["versionSoft"] == "1.0.0"

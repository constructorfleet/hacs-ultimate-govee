"""Sensor broadcasts travel from Home Assistant's scanner to the entities."""

from __future__ import annotations

import json
import time
from typing import Any

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from homeassistant.components import bluetooth
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.ultimate_govee.const import DOMAIN

ADDRESS = "A4:C1:38:00:11:22"
DEVICES_URL = "https://app2.govee.com/device/rest/devices/v1/list"
# Govee H5075 broadcasts: 21.3 C / 44.2 %, then -21.3 C / 44.2 %, battery 100 %.
WARM = b"\x00\x03A\xc2d\x00"
COLD = b"\x00\x83A\xc2d\x00"


def _broadcast(hass: Any, address: str, data: bytes) -> None:
    """Deliver an advertisement the way a real or proxied scanner does."""
    name = "GVH5075_1122"
    advertisement = AdvertisementData(
        local_name=name,
        manufacturer_data={60552: data},
        service_data={},
        service_uuids=["0000ec88-0000-1000-8000-00805f9b34fb"],
        tx_power=None,
        rssi=-60,
        platform_data=(),
    )
    info = bluetooth.BluetoothServiceInfoBleak.from_device_and_advertisement_data(
        BLEDevice(address, name, {}), advertisement, "local", time.monotonic(), False
    )
    bluetooth.async_get_advertisement_callback(hass)(info)


async def _setup(hass: Any, mocker: AiohttpClientMocker, **options: Any) -> MockConfigEntry:
    settings = {"address": "a4c138001122", "battery": 50}
    device = {
        "device": "device-1",
        "sku": "H5075",
        "deviceName": "Porch",
        "deviceExt": {"deviceSettings": json.dumps(settings)},
    }
    mocker.post(DEVICES_URL, json={"status": 200, "devices": [device]})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"email": "user@example.com", "password": "secret", "access_token": "token"},
        options={"enable_lan": False, "enable_iot": False, **options},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_broadcasts_update_the_matching_sensor(
    hass: Any, aioclient_mock: AiohttpClientMocker
) -> None:
    entry = await _setup(hass, aioclient_mock)

    _broadcast(hass, ADDRESS, WARM)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.porch_temperature").state) == 21.3
    assert float(hass.states.get("sensor.porch_humidity").state) == 44.2
    assert float(hass.states.get("sensor.porch_battery").state) == 100

    _broadcast(hass, ADDRESS, COLD)
    _broadcast(hass, "A4:C1:38:99:99:99", WARM)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.porch_temperature").state) == -21.3

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_broadcast_heard_before_setup_is_used(
    hass: Any, aioclient_mock: AiohttpClientMocker
) -> None:
    # Home Assistant only reports changed broadcasts, so a steady reading that
    # arrived before the Fleet was loaded would otherwise never be seen.
    assert await async_setup_component(hass, "bluetooth", {})
    _broadcast(hass, ADDRESS, WARM)

    await _setup(hass, aioclient_mock)

    assert float(hass.states.get("sensor.porch_temperature").state) == 21.3


async def test_disabled_bluetooth_ignores_broadcasts(
    hass: Any, aioclient_mock: AiohttpClientMocker
) -> None:
    await _setup(hass, aioclient_mock, enable_ble=False)

    _broadcast(hass, ADDRESS, WARM)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.porch_temperature").state in ("unknown", "unavailable")

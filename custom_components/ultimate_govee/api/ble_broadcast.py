"""Readings that Govee sensors broadcast over Bluetooth.

Thermometers and air monitors put their readings in the advertisement, so no
connection is needed. ``govee-ble``, the library behind Home Assistant's own
Govee Bluetooth integration, decodes them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from govee_ble import GoveeBluetoothDeviceData

# govee-ble reading key -> DeviceState field.
READING_FIELDS = {
    "temperature": "temperature",
    "humidity": "humidity",
    "battery": "battery",
    "pm25": "pm25",
    "carbon_dioxide": "co2",
}
# Two-part sensors label the readings of the main unit "primary".
MAIN_UNIT_IDS = (None, "primary")


class GoveeBroadcastListener:
    """Decode the advertisements of the addresses the caller recognises."""

    def __init__(
        self,
        hass: Any,
        wanted: Callable[[str], bool],
        on_reading: Callable[[str, dict[str, float]], None],
    ) -> None:
        self._hass = hass
        self._wanted = wanted
        self._on_reading = on_reading
        self._decoders: dict[str, GoveeBluetoothDeviceData] = {}
        self._cancel: Callable[[], None] | None = None

    @property
    def started(self) -> bool:
        """Return whether advertisements are being received."""
        return self._cancel is not None

    def start(self) -> None:
        """Receive every advertisement, including ones from Bluetooth proxies."""
        from homeassistant.components import bluetooth  # noqa: PLC0415

        if self._cancel is None:
            self._cancel = bluetooth.async_register_callback(
                self._hass,
                lambda info, _change: self._handle(info),
                bluetooth.BluetoothCallbackMatcher(connectable=False),
                bluetooth.BluetoothScanningMode.ACTIVE,
            )

    def stop(self) -> None:
        """Stop receiving advertisements."""
        if self._cancel is not None:
            self._cancel()
            self._cancel = None

    def replay(self) -> None:
        """Read the latest advertisement Home Assistant holds for each device.

        Home Assistant reports an advertisement only when it changes, so a
        steady reading from before a device was known would never arrive.
        """
        from homeassistant.components import bluetooth  # noqa: PLC0415

        for info in bluetooth.async_discovered_service_info(self._hass, connectable=False):
            self._handle(info)

    def _handle(self, info: Any) -> None:
        if not self._wanted(info.address):
            return
        decoder = self._decoders.setdefault(info.address, GoveeBluetoothDeviceData())
        update = decoder.update(info)
        readings = {
            READING_FIELDS[key.key]: value.native_value
            for key, value in update.entity_values.items()
            if key.key in READING_FIELDS
            and key.device_id in MAIN_UNIT_IDS
            # The decoder reports a failed probe as the string "error".
            and isinstance(value.native_value, (int, float))
        }
        if readings:
            self._on_reading(info.address, readings)

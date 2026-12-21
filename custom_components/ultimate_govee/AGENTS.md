# INTEGRATION RUNTIME

Home Assistant surface, device fleet, and transport routing. Has its own file as the largest module boundary (26 files, most-referenced symbols). Wire bytes live in `protocol/` (see its AGENTS.md).

## DATA FLOW

- **Setup**: `__init__.async_setup_entry` -> `GoveeCoordinator` (`entry.runtime_data`) -> `router.async_start()` -> first refresh -> platforms.
- **Inbound**: `api/*` client -> transport adapter -> `StatusReport` / `LanObservation` -> `coordinator._handle_inbound` -> `protocol.state.decode_message` -> `Fleet.apply_report` -> listeners -> entities.
- **Outbound**: platform -> `EntitySpec.control(ControlContext)` -> `ControlResult(command, optimistic)` -> `GoveeEntity._send` -> `CommandRouter.send` -> adapter encodes the wire form.

## WHERE TO LOOK

| Task | Location | Notes |
|------|----------|-------|
| Add or change an entity | `entity_plan.py` | Only place that decides which entities exist |
| New entity platform | `entity_plan.py`, `const.PLATFORMS`, `<platform>.py` | Platform modules are thin adapters over `entities_for_platform` |
| Tap-to-run buttons | `button.py`, `tap_to_runs.py` | Account-level; the one platform outside the entity plan |
| New option | `const.py`, `options.py`, `config_flow.py`, both string files | Read options through `GoveeOptions`, not `entry.options` |
| New transport | `transport.py` | Subclass `Transport`, add a builder to `DEFAULT_TRANSPORT_BUILDERS` |
| BLE link lifetime | `ble_links.py` | Pool and eviction; `api/ble.py` owns a single connection |
| Cloud payload -> device | `fleet.py` | `_build_device`, `_update_device_metadata` |
| Light effects | `effects.py` | Cached per SKU, not per device |

## TRANSPORT RULES

- Order: BLE GATT, LAN UDP, local MQTT, cloud MQTT. The first adapter where `supports()` and `supports_command()` both hold gets the command.
- Fallback happens only on `TransportNotSent`. Any other exception propagates, so an adapter must raise `TransportNotSent` only when nothing was accepted.
- BLE declines colour (layout is family-specific) and per-gang power (no documented frame); LAN and BLE decline `ACTION_CLOUD`.
- Status order puts BLE GATT last: its status read returns only power, so it would hide the full LAN or cloud report.
- BLE GATT writes to `...2b11` and listens on `...2b10`. Protocol version 2 devices (`...2b12`) drop plain frames silently, so they must count as not sent. Battery sensors are never connected to.
- BLE broadcast is receive-only: `api/ble_broadcast.py` decodes sensor advertisements into `SensorReading`.
- Local MQTT is registered but reports `supported=False`. Keep it visible in diagnostics.
- Cloud status polls skip devices whose state is offline.
- Adapters declare `scan_interval`; the router owns the clock. Do not add timers inside adapters.

## INVARIANTS

- Mutate device state only through `Fleet` methods. Changes run inside `Fleet._change()`, which notifies once per outermost block; `_record()` outside one raises.
- `Fleet` never imports Home Assistant, the cloud client, or a transport.
- Refresh reuses `GoveeDevice` objects by id. The profile is not rebuilt; changed profile inputs log a warning asking for a reload.
- Platforms create entities once at setup, so a newly added device needs an integration reload.
- In `DeviceState`, `None` means "not reported". A merge never clears a value.
- Govee's cloud reports failures as HTTP 200 with the real status in the body: 401 is an expired token, 454 means the login needs an emailed code.
- A stored token is used until Govee rejects it. Do not log in early: accounts with email verification need a new code each time.
- paho callbacks run on paho's thread: cross to the loop with `call_soon_threadsafe` (see `api/iot.py`).
- `BleLinkSet` stop is terminal until an explicit start, so a racing command cannot reopen links.

## CONVENTIONS

- `strings.json` and `translations/en.json` are byte-identical. Edit both.
- `NoTransportAvailable` subclasses `GoveeApiError`; `GoveeEntity._send` turns that into `HomeAssistantError`.
- Bluetooth and bleak imports stay lazy inside `api/ble.py` and `api/ble_broadcast.py` functions so tests can run without a stack.

## ANTI-PATTERNS

- Deciding entities, metadata, or command bytes in a platform module.
- Constructing a concrete adapter in the coordinator instead of using `CommandRouter.from_options`.
- Adding a secret or identifier to config or device data without extending `diagnostics.REDACTED_KEYS`.

# PROJECT KNOWLEDGE BASE

**Generated:** 2026-12-21
**Commit:** 8435006
**Branch:** main

## OVERVIEW

Home Assistant custom integration (HACS, domain `ultimate_govee`) for Govee devices over BLE GATT, LAN UDP, and AWS IoT MQTT. Python 3.14, Home Assistant 2026.10+.

## STRUCTURE

```
./
├── custom_components/ultimate_govee/   # the integration; see its AGENTS.md
│   ├── api/                            # raw clients: auth, cloud REST, IoT, LAN, BLE
│   └── protocol/                       # codecs and per-SKU dialects; see its AGENTS.md
├── docs/adr/                           # binding design decisions
├── docs/reference/                     # reverse-engineered wire tables (evidence source)
├── GLOSSARY.md                         # required vocabulary
└── tests/                              # flat, roughly one file per module
```

## WHERE TO LOOK

| Task | Location | Notes |
|------|----------|-------|
| Support a new SKU | `profiles.py`, then `protocol/families/` | Steps in `protocol/AGENTS.md` |
| Change which entities appear | `entity_plan.py` | Platform files only instantiate |
| Command not reaching a device | `transport.py` | Router order and fallback |
| Wrong or missing state | `protocol/state.py`, `protocol/families/` | |
| Login, reauth, options UI | `config_flow.py`, `api/auth.py` | |
| Bytes for a device family | `docs/reference/*.md` | appliances; fans-heaters-ice; sensors-switches |

Paths without a prefix are under `custom_components/ultimate_govee/`.

## CODE MAP

Reference counts are name-based (AST), including tests.

| Symbol | Type | Location | Refs | Role |
|--------|------|----------|------|------|
| `profile_for` | function | `profiles.py` | 149 | SKU -> capability profile |
| `DeviceProfile` | dataclass | `profiles.py` | 139 | Capabilities plus dialect name |
| `Command` | dataclass | `protocol/command.py` | 86 | Transport-neutral intent |
| `GoveeDevice` | dataclass | `models.py` | 72 | Device identity and endpoints |
| `DeviceState` | dataclass | `models.py` | 69 | Partial state; `None` = unreported |
| `EntitySpec` | dataclass | `entity_plan.py` | 50 | One planned entity |
| `GoveeCoordinator` | class | `coordinator.py` | 34 | Wires auth, fleet, router |
| `Fleet` | class | `fleet.py` | 25 | Only writer of device state |
| `CommandRouter` | class | `transport.py` | 23 | Transport selection and fallback |

## CONVENTIONS

- Use `GLOSSARY.md` terms in code, docs, and commits, and respect each _Avoid_ list (Device not appliance, Transport not channel, Family dialect not codec).
- Conventional Commits: release-please derives versions and `CHANGELOG.md` from them on `main`.
- `except A, B:` without parentheses is valid Python 3.14 and what `ruff format` emits. It is not a Python 2 leftover.
- Line length 100. Protocol constants stay as literals (`PLR2004` is disabled).
- Dev pins live in both `pyproject.toml` and `requirements_test.txt`; CI installs the latter. Change both.

## TESTS

- `asyncio_mode = "auto"`: write plain `async def test_*`, no marker.
- `tests/conftest.py` enables custom integrations and mocked Bluetooth for every test.
- Fakes (`FakeIot`, `FakeLan`, `device()`) are defined per file. Tests do not import from each other.
- Inject clocks, clients, and factories through constructor arguments (`now=`, `client=`, `manager_factory=`) where they exist; do not sleep to wait.

## ANTI-PATTERNS (THIS PROJECT)

- Inferring a wire format from device kind, category, or SKU prefix (ADR 0001).
- Retrying an accepted command on another transport (ADR 0002).
- Dropping or silently rerouting an unimplemented transport; it must report unsupported (ADR 0002).
- Editing `version.txt`, `.release-please-manifest.json`, `CHANGELOG.md`, or the manifest version by hand.

## COMMANDS

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
.venv/bin/ruff check custom_components tests
.venv/bin/ruff format --check custom_components tests
.venv/bin/python -m pytest
.venv/bin/python -m pytest tests/test_families.py -k heater1
```

CI runs the same ruff and pytest commands, plus hassfest and HACS validation. There is no type-check step.

## NOTES

- ADR 0002 and the glossary's Transport entry predate the BLE GATT adapter and still say only AWS IoT and LAN are implemented. The code is right.
- `pyproject.toml` says version 0.1.0; release-please does not manage it. `version.txt` and `manifest.json` hold the real version.
- `constructorfleet/govee-ultimate` (domain `govee`) is a separate, older integration. A traceback under `custom_components/govee/` is not from this repo.

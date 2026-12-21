# PROTOCOL CODECS

Transport-neutral commands, frame codecs, and per-SKU family dialects. Has its own file as a distinct domain: pure Python that imports only `..models` and `..profiles` from outside, never Home Assistant.

## WHERE TO LOOK

| Task | Location | Notes |
|------|----------|-------|
| Frame build/parse, base64 | `codec.py` | |
| `Command`, `ACTION_*`, strategies | `command.py` | Intent only, no wire spelling |
| Builders entities call | `commands.py` | `_dispatch`: SKU dialect, then `GENERIC`, else `UnsupportedCommand` |
| Status message -> `DeviceState` | `state.py` | Unwraps nested `msg` / `data` / `state` / `op` layers |
| Dialect registry | `families/__init__.py` | `DIALECTS`, `dialect_for` |
| Dialect contract | `families/base.py` | `encode`, `decode_frame`, `decode_raw` |
| Fallback registers | `families/generic.py` | Universal registers plus kind-keyed branches marked `LEGACY` |
| Shared scaling and sensor frames | `families/common.py` | |
| SKU -> profile + dialect | `../profiles.py` | `_SKU_GROUPS` expands to `SKU_ROWS` |

## ADDING A SKU

1. **Known variant**: add the SKU to the model set its `SkuGroup` reads in `../profiles.py`. A SKU in two groups raises at import.
   - Purifiers: use a variant set such as `PURIFIER_3A_MODELS`; no group reads `PURIFIER_MODELS`.
   - Humidifiers and ice makers: the generic group is the umbrella set minus the variant sets, so a variant SKU belongs in both.
2. **New variant**: subclass `FamilyDialect` in `families/`, set `name`, `source`, and `confidence`, register it in `DIALECTS`, then add a `SkuGroup` that names it. An unknown dialect name raises at import.
3. Add per-SKU golden-frame or round-trip tests in `tests/test_families.py`.

An exact row beats the light-prefix rule: `H1310` is a ceiling fan, `H1161` a TV, and `H7014` a switch, despite light-like prefixes. Unlisted SKUs become a light by prefix or a bare power switch.

## ADDING AN ACTION

`ACTION_*` in `command.py` -> builder in `commands.py` through `_dispatch` -> `encode` in the owning dialect -> control builder in `../entity_plan.py`.

## FRAME FORMAT

- 20 bytes: opcode, register, values, zero padding to 19, then an XOR checksum of those 19.
- Opcodes: `0x33` command, `0xAA` report, `0x3A` in some purifier, heater, and fan dialects.
- `codec.FRAME_LENGTH` is 19 (body only); the constant of the same name in `transport.py` and `api/ble.py` is 20.
- `decode_frame` returns `frame[2:]`, so a full frame's payload still ends with the checksum byte.

## CONVENTIONS

- `encode` returns `None` and `decode_*` returns `False` for anything the dialect does not own. That is what triggers the generic fallback.
- Decoders write `DeviceState` field names into `result`. Unknown keys are dropped with only a debug log, so a typo fails silently.
- Malformed input degrades to an empty result; it must not fail a status update.
- Brightness is 0-100 at this layer. Adapters apply `brightness_max` and `power_on` / `power_off`.
- Gangs are zero-based on the intent; adapters map them to 17/16, 34/32, 68/64.

## ANTI-PATTERNS

- Choosing a dialect from kind, category, or prefix (ADR 0001).
- Asserting that two SKUs of one kind produce the same frame.
- Adding new kind-keyed branches to `families/generic.py`; write a dialect.
- Treating `ptReal` or `multiSync` as transports. They are strategies on a frame command.

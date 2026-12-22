"""Register map for the Modbus polling mode.

EXPERIMENTAL SCAFFOLD: EVERY ENTRY IN THIS FILE IS A PLACEHOLDER.

Newer T10-G3 firmware (master 1.58) is reported to serve its live data in
registers 39000-39159, but the meaning of the individual registers is not
known yet. The entries below only exist to exercise the decoding code. Their
keys, scales and units are made up and must be replaced once a register map
is available. See docs/modbus-polling.md.
"""
from __future__ import annotations

from dataclasses import dataclass

# Live data block reported for firmware master 1.58.
LIVE_REGISTER_START = 39000
LIVE_REGISTER_COUNT = 160


@dataclass(frozen=True)
class RegisterDefinition:
    """How to turn one or two registers into a value."""

    address: int
    key: str
    # 1 for a 16-bit value, 2 for a 32-bit value (high word first).
    count: int = 1
    signed: bool = False
    scale: float = 1
    unit: str | None = None
    # True until the entry has been confirmed against a real inverter.
    placeholder: bool = True


# PLACEHOLDERS ONLY. None of these describe a real register.
REGISTER_MAP: tuple[RegisterDefinition, ...] = (
    RegisterDefinition(address=39000, key="placeholder_first_register"),
    RegisterDefinition(address=39001, key="placeholder_signed_scaled", signed=True, scale=0.1),
    RegisterDefinition(address=39002, key="placeholder_32_bit", count=2),
    RegisterDefinition(address=39159, key="placeholder_last_register"),
)


def decode_registers(
    start: int,
    values: list[int],
    register_map: tuple[RegisterDefinition, ...] = REGISTER_MAP,
) -> dict[str, float | int]:
    """Decode the map entries that lie inside the registers that were read.

    values[0] is register start. Entries outside the read range are left out.
    """
    decoded: dict[str, float | int] = {}
    for definition in register_map:
        offset = definition.address - start
        if offset < 0 or offset + definition.count > len(values):
            continue
        raw = 0
        for word in values[offset:offset + definition.count]:
            raw = (raw << 16) | word
        bits = 16 * definition.count
        if definition.signed and raw >= 1 << (bits - 1):
            raw -= 1 << bits
        decoded[definition.key] = raw if definition.scale == 1 else round(raw * definition.scale, 6)
    return decoded

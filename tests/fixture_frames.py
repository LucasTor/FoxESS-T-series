"""Real frames captured from inverters (see tests/fixtures/README.md)."""
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"

TELEMETRY_FIXTURES = [
    "t-series-original-165.hex",
    "t10-g3-original.hex",
    "t10-g3-mqtt-telemetry.hex",
    "t10-g3-rs485-telemetry.hex",
]
FIRMWARE_FIXTURE = "t10-g3-mqtt-firmware.hex"


def load_frame(name: str) -> bytes:
    """Return the frame stored in a fixture file."""
    return bytes.fromhex((FIXTURES / name).read_text().strip())


def with_fault_word(frame: bytes, word: int, value: int, payload_version: int = 0) -> bytes:
    """Copy of a frame with fault word 1-8 set to value and the checksum recomputed."""
    from custom_components.foxess_tseries.helpers.inverter_payload import (
        FAULT_BLOCK_OFFSET,
        calculate_crc,
    )

    start = FAULT_BLOCK_OFFSET[payload_version] + 4 * (word - 1)
    changed = bytearray(frame)
    changed[start:start + 4] = value.to_bytes(4, "big")
    changed[-4:-2] = calculate_crc(bytes(changed[2:-4]))
    return bytes(changed)

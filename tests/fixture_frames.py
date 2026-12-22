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

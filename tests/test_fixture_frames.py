"""Parser tests against real captures. All of them are payload version 0."""
import pytest

from custom_components.foxess_tseries.helpers.inverter_payload import (
    calculate_crc,
    looks_plausible,
    parse_inverter_payload,
    suggest_payload_version,
    validate_inverter_payload,
)
from custom_components.foxess_tseries.reader import extract_frame

from .fixture_frames import FIRMWARE_FIXTURE, TELEMETRY_FIXTURES, load_frame


@pytest.mark.parametrize("name", TELEMETRY_FIXTURES + [FIRMWARE_FIXTURE])
def test_fixture_framing(name):
    frame = load_frame(name)
    assert frame[:2] == b"\x7e\x7e"
    assert frame[-2:] == b"\xe7\xe7"
    assert len(frame) == int.from_bytes(frame[7:9], "big") + 13
    assert frame[-4:-2] == calculate_crc(frame[2:-4])


@pytest.mark.parametrize("name", TELEMETRY_FIXTURES)
def test_telemetry_fixture_is_valid_version_0(name):
    frame = load_frame(name)
    assert validate_inverter_payload(frame)
    assert looks_plausible(parse_inverter_payload(frame, 0))
    assert suggest_payload_version(frame, 0) is None
    assert extract_frame(frame + frame) == (frame, len(frame))


def test_firmware_fixture_is_not_telemetry():
    assert not validate_inverter_payload(load_frame(FIRMWARE_FIXTURE))


def test_t10_g3_original_known_values():
    parsed = parse_inverter_payload(load_frame("t10-g3-original.hex"), 0)
    assert parsed["grid_voltage_R"] == 239.5
    assert parsed["grid_current_R"] == 8.5
    assert parsed["grid_frequency_R"] == 49.99
    assert parsed["gen_power"] == 6120
    assert parsed["todays_yield"] == 13.0
    assert parsed["total_yield"] == 2185.0


def test_t10_g3_rs485_known_values():
    parsed = parse_inverter_payload(load_frame("t10-g3-rs485-telemetry.hex"), 0)
    assert parsed["todays_yield"] == 14.6
    assert parsed["total_yield"] == 1582.2

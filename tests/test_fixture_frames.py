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
    assert parsed["grid_power_R"] == 2033
    assert parsed["gen_power"] == 6120
    assert parsed["todays_yield"] == 13.0
    assert parsed["total_yield"] == 2185.0


def test_t10_g3_rs485_known_values():
    parsed = parse_inverter_payload(load_frame("t10-g3-rs485-telemetry.hex"), 0)
    assert parsed["todays_yield"] == 14.6
    assert parsed["total_yield"] == 1582.2


def test_phase_power_comes_from_the_frame():
    parsed = parse_inverter_payload(load_frame("t10-g3-rs485-telemetry.hex"), 0)
    phases = [parsed[f"grid_power_{phase}"] for phase in "RST"]
    assert phases == [361, 374, 361]
    assert all(isinstance(power, int) for power in phases)
    assert abs(sum(phases) - parsed["gen_power"]) <= 3


def test_phase_power_is_not_voltage_times_current():
    # 232.8 V * 0.7 A is 163 VA, but the inverter reports 8 W of real power.
    parsed = parse_inverter_payload(load_frame("t-series-original-165.hex"), 0)
    assert parsed["grid_voltage_R"] == 232.8
    assert parsed["grid_current_R"] == 0.7
    assert [parsed[f"grid_power_{phase}"] for phase in "RST"] == [8, 8, 8]


def test_pv_power_stays_calculated():
    # The PV power fields are 0 in the frame; they are voltage * current.
    parsed = parse_inverter_payload(load_frame("t10-g3-original.hex"), 0)
    assert parsed["PV1_power"] == 5124.48
    assert parsed["PV2_power"] == 1001.97

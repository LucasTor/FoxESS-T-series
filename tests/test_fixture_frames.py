"""Parser tests against real captures of both payload versions."""
import pytest

from custom_components.foxess_tseries.helpers.inverter_payload import (
    calculate_crc,
    looks_plausible,
    parse_inverter_payload,
    suggest_payload_version,
    validate_inverter_payload,
)
from custom_components.foxess_tseries.reader import extract_frame

from .fixture_frames import (
    FIRMWARE_FIXTURES,
    TELEMETRY_FIXTURES,
    V1_TELEMETRY_FIXTURES,
    load_frame,
)


@pytest.mark.parametrize("name", TELEMETRY_FIXTURES + V1_TELEMETRY_FIXTURES + FIRMWARE_FIXTURES)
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


@pytest.mark.parametrize("name", TELEMETRY_FIXTURES)
def test_version_0_fixture_is_flagged_when_read_as_version_1(name):
    frame = load_frame(name)
    assert not looks_plausible(parse_inverter_payload(frame, 1))
    assert suggest_payload_version(frame, 1) == 0


@pytest.mark.parametrize("name", V1_TELEMETRY_FIXTURES)
def test_telemetry_fixture_is_valid_version_1(name):
    frame = load_frame(name)
    assert validate_inverter_payload(frame)
    assert looks_plausible(parse_inverter_payload(frame, 1))
    assert suggest_payload_version(frame, 1) is None
    assert extract_frame(frame + frame) == (frame, len(frame))
    # Read as version 0 it is implausible and the other version is suggested.
    assert not looks_plausible(parse_inverter_payload(frame, 0))
    assert suggest_payload_version(frame, 0) == 1


@pytest.mark.parametrize("name", FIRMWARE_FIXTURES)
def test_firmware_fixture_is_not_telemetry(name):
    assert not validate_inverter_payload(load_frame(name))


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


def test_siw200g_known_values():
    """Values confirmed in issue #13 for a single-phase inverter on a 60 Hz grid."""
    parsed = parse_inverter_payload(load_frame("siw200g-v0-telemetry.hex"), 0)
    expected = {
        "gen_power": 495, "grid_voltage_R": 240.1, "grid_current_R": 2.0, "grid_frequency_R": 60.04,
        "PV1_voltage": 200.2, "PV1_current": 0.9, "PV2_voltage": 273.7, "PV2_current": 1.0,
        "boost_temperature": 33, "inverter_temperature": 33, "todays_yield": 16.5, "total_yield": 27769.6,
    }
    assert {key: parsed[key] for key in expected} == expected


def test_f4600_version_0_values():
    parsed = parse_inverter_payload(load_frame("f4600-v0-telemetry.hex"), 0)
    expected = {
        "gen_power": 254, "grid_voltage_R": 249.7, "grid_current_R": 1.1, "grid_frequency_R": 50.07,
        "PV1_voltage": 160.9, "PV1_current": 0.6, "PV2_voltage": 193.6, "PV2_current": 0.7,
        "boost_temperature": 22, "inverter_temperature": 22, "ambient_temperature": 37,
        "todays_yield": 2.1, "total_yield": 44.1,
    }
    assert {key: parsed[key] for key in expected} == expected


def test_f4600_version_1_known_values():
    """Values decoded in issue #2; the owner confirmed about 18 kWh for the day."""
    parsed = parse_inverter_payload(load_frame("f4600-v1-telemetry.hex"), 1)
    expected = {
        "grid_voltage_R": 245.1, "grid_current_R": 0.7, "grid_frequency_R": 50.05,
        "PV1_voltage": 140.2, "PV1_current": 0.1, "PV2_voltage": 172.6, "PV2_current": 0.2,
        "boost_temperature": 30, "inverter_temperature": 30, "ambient_temperature": 45,
        "todays_yield": 18.6, "total_yield": 171.2,
    }
    assert {key: parsed[key] for key in expected} == expected
    # Unused phases and strings read as zero rather than shifted garbage.
    for key in ("grid_voltage_S", "grid_voltage_T", "PV3_voltage", "PV4_voltage"):
        assert parsed[key] == 0


@pytest.mark.parametrize(
    ("name", "payload_version", "power"),
    [
        ("siw200g-v0-telemetry.hex", 0, 495),
        ("f4600-v0-telemetry.hex", 0, 254),
        ("f4600-v1-telemetry.hex", 1, 81),
    ],
)
def test_single_phase_power_in_both_versions(name, payload_version, power):
    """On single-phase inverters the R phase carries all of the power."""
    parsed = parse_inverter_payload(load_frame(name), payload_version)
    assert parsed["grid_power_R"] == power
    assert parsed["grid_power_S"] == parsed["grid_power_T"] == 0


def test_version_1_power_offsets():
    """Generation power is at bytes 15-16 and load power at 19-20 (issue #2, forum reports)."""
    frame = load_frame("f4600-v1-telemetry.hex")
    assert int.from_bytes(frame[15:17], "big", signed=True) == 81
    parsed = parse_inverter_payload(frame, 1)
    assert parsed["gen_power"] == 81
    assert parsed["gen_power"] == parsed["grid_power_R"]
    assert parsed["load_power"] == int.from_bytes(frame[19:21], "big", signed=True) == 0
    assert parsed["grid_power"] == int.from_bytes(frame[11:13], "big", signed=True) == 0


def test_version_1_power_fields_use_the_low_word():
    """Each power field is 4 bytes wide in version 1, with the value in the last 2."""
    from custom_components.foxess_tseries.helpers.inverter_payload import calculate_crc

    frame = bytearray(load_frame("f4600-v1-telemetry.hex"))
    frame[9:21] = bytes.fromhex("0000" "fed4" "0000" "0bb8" "0000" "04b0")
    frame[-4:-2] = calculate_crc(bytes(frame[2:-4]))
    parsed = parse_inverter_payload(bytes(frame), 1)
    assert (parsed["grid_power"], parsed["gen_power"], parsed["load_power"]) == (-300, 3000, 1200)
    # The fields after them are untouched.
    assert parsed["grid_voltage_R"] == 245.1

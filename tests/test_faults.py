"""Tests for the fault words, the fault warning and the status sensor."""
import logging

import pytest
from homeassistant.const import EntityCategory
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.foxess_tseries.const import DOMAIN
from custom_components.foxess_tseries.helpers.inverter_payload import (
    calculate_crc,
    fault_keys,
    parse_inverter_payload,
    validate_inverter_payload,
)
from custom_components.foxess_tseries.reader import InverterReader

from .fixture_frames import (
    TELEMETRY_FIXTURES,
    V1_TELEMETRY_FIXTURES,
    load_frame,
    with_fault_word,
)
from .test_inverter_payload import build_frame

TCP_DATA = {"connection_type": "tcp", "ip_address": "192.168.0.50", "port": 502, "payload_version": 0}
GOOD_FRAME = load_frame("t10-g3-rs485-telemetry.hex")
# Fault word 3 with bit 8 set.
FAULT_FRAME = with_fault_word(GOOD_FRAME, 3, 0x00000100)


@pytest.mark.parametrize("name", TELEMETRY_FIXTURES)
def test_fixtures_report_no_faults(name):
    parsed = parse_inverter_payload(load_frame(name), 0)
    assert [parsed[key] for key in fault_keys] == [0] * 8


@pytest.mark.parametrize("name", V1_TELEMETRY_FIXTURES)
def test_version_1_fixtures_report_no_faults(name):
    parsed = parse_inverter_payload(load_frame(name), 1)
    assert [parsed[key] for key in fault_keys] == [0] * 8


def test_fault_block_position_matches_between_real_frames():
    """The bytes right after the block are the same in both layouts, 6 bytes apart."""
    version_0 = load_frame("t10-g3-original.hex")
    version_1 = load_frame("f4600-v1-telemetry.hex")
    marker = bytes.fromhex("00020002")
    assert version_0[125:157] == b"\x00" * 32 and version_0[157:161] == marker
    assert version_1[131:163] == b"\x00" * 32 and version_1[163:167] == marker
    # Read 6 bytes early, the version 1 block would swallow other data.
    assert version_1[125:131] != b"\x00" * 6


def test_fault_word_in_a_real_version_1_frame():
    frame = with_fault_word(load_frame("f4600-v1-telemetry.hex"), 8, 0x00010000, payload_version=1)
    assert validate_inverter_payload(frame)
    parsed = parse_inverter_payload(frame, 1)
    assert parsed["fault_8"] == 0x00010000
    assert [parsed[key] for key in fault_keys[:7]] == [0] * 7
    assert parsed["todays_yield"] == 18.6


def test_fault_frame_is_still_a_valid_frame():
    assert FAULT_FRAME != GOOD_FRAME
    assert validate_inverter_payload(FAULT_FRAME)


def test_fault_word_is_parsed():
    parsed = parse_inverter_payload(FAULT_FRAME, 0)
    assert parsed["fault_3"] == 0x100
    assert [parsed[key] for key in fault_keys if key != "fault_3"] == [0] * 7
    # The other values are untouched.
    assert parsed["total_yield"] == 1582.2


def test_fault_block_spans_bytes_125_to_156():
    first = parse_inverter_payload(with_fault_word(GOOD_FRAME, 1, 0x80000000), 0)
    assert GOOD_FRAME[125:157] == b"\x00" * 32
    assert first["fault_1"] == 0x80000000
    last = parse_inverter_payload(with_fault_word(GOOD_FRAME, 8, 1), 0)
    assert last["fault_8"] == 1
    assert with_fault_word(GOOD_FRAME, 8, 1)[156] == 1


def test_fault_block_follows_payload_version_1():
    # Payload version 1 shifts the block by 6 bytes, to 131-162.
    frame = with_fault_word(build_frame(1), 2, 0xDEADBEEF, payload_version=1)
    assert frame[135:139] == bytes.fromhex("deadbeef")
    parsed = parse_inverter_payload(frame, 1)
    assert parsed["fault_2"] == 0xDEADBEEF
    assert parsed["grid_frequency_R"] == 60.04


def test_short_frame_has_unknown_faults():
    # A frame that ends before the fault block still decodes its other values.
    import struct

    from custom_components.foxess_tseries.helpers.inverter_payload import calculate_crc

    data = GOOD_FRAME[9:9 + 100]
    body = b"\x02" + GOOD_FRAME[3:7] + struct.pack(">H", len(data)) + data
    frame = b"\x7e\x7e" + body + calculate_crc(body) + b"\xe7\xe7"
    parsed = parse_inverter_payload(frame, 0)
    assert parsed["total_yield"] == 1582.2
    assert [parsed[key] for key in fault_keys] == [None] * 8


def make_reader():
    return InverterReader(
        host="192.168.0.50", port=502, serial_port=None, baudrate=9600, payload_version=0
    )


def test_reader_warns_when_fault_words_become_non_zero(caplog):
    caplog.set_level(logging.INFO)
    reader = make_reader()
    reader._handle_frame(GOOD_FRAME)
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]

    reader._handle_frame(FAULT_FRAME)
    reader._handle_frame(FAULT_FRAME)  # unchanged: not logged again
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "fault_3=0x00000100" in message
    assert "fault_1=0x00000000" in message

    # A different fault is logged again, a cleared one is not a warning.
    reader._handle_frame(with_fault_word(FAULT_FRAME, 1, 0x2))
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 2
    reader._handle_frame(GOOD_FRAME)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 2
    assert any("no longer reports a fault" in r.getMessage() for r in caplog.records)


async def setup_entry(hass, enable=(), payload_version=0):
    entry = MockConfigEntry(
        domain=DOMAIN, data={**TCP_DATA, "payload_version": payload_version}, version=2
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for key in enable:
        # Entities that are already registered keep their enabled state.
        registry.async_get_or_create(
            "sensor", DOMAIN, f"{entry.entry_id}_{key}", config_entry=entry, suggested_object_id=key
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_status_sensor_states(hass, no_reader):
    entry = await setup_entry(hass)
    reader = hass.data[DOMAIN][entry.entry_id]

    state = hass.states.get("sensor.foxess_t_series_inverter_status")
    assert state.state == "waiting"
    assert state.attributes["options"] == ["waiting", "online", "offline", "error"]

    reader._handle_frame(GOOD_FRAME)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_inverter_status").state == "online"

    reader._handle_frame(FAULT_FRAME)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_inverter_status").state == "error"

    reader._handle_frame(GOOD_FRAME)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_inverter_status").state == "online"

    reader.on_lost()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_inverter_status").state == "offline"

    reader._handle_frame(GOOD_FRAME)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_inverter_status").state == "online"


async def test_status_goes_offline_without_any_frame(hass, no_reader):
    entry = await setup_entry(hass)
    hass.data[DOMAIN][entry.entry_id].on_lost()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_inverter_status").state == "offline"


async def test_fault_sensors_are_diagnostic_and_disabled_by_default(hass, no_reader):
    entry = await setup_entry(hass)
    registry = er.async_get(hass)
    for key in fault_keys:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        registered = registry.async_get(entity_id)
        assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert registered.entity_category is EntityCategory.DIAGNOSTIC
        assert hass.states.get(entity_id) is None
    # The status sensor is enabled.
    status_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_inverter_status")
    assert registry.async_get(status_id).disabled_by is None


async def test_enabled_fault_sensor_reports_the_word(hass, no_reader):
    entry = await setup_entry(hass, enable=["fault_3"])
    reader = hass.data[DOMAIN][entry.entry_id]

    reader._handle_frame(GOOD_FRAME)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.fault_3")
    assert state.state == "0"
    assert state.attributes["hex"] == "0x00000000"

    reader._handle_frame(FAULT_FRAME)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.fault_3")
    assert state.state == "256"
    assert state.attributes["hex"] == "0x00000100"

    # The last fault code stays readable after the inverter goes to sleep.
    reader.on_lost()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fault_3").state == "256"


async def test_status_with_a_real_version_1_frame(hass, no_reader):
    entry = await setup_entry(hass, payload_version=1)
    reader = hass.data[DOMAIN][entry.entry_id]
    good = load_frame("f4600-v1-telemetry.hex")

    reader._handle_frame(good)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_inverter_status").state == "online"

    reader._handle_frame(with_fault_word(good, 1, 0x4, payload_version=1))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_inverter_status").state == "error"


@pytest.mark.parametrize(
    ("name", "wrong_version"),
    [("f4600-v1-telemetry.hex", 0), ("t10-g3-original.hex", 1), ("t10-g3-rs485-telemetry.hex", 1)],
)
def test_wrong_payload_version_is_not_reported_as_a_fault(caplog, name, wrong_version):
    """Read 6 bytes off, the fault block picks up other data that is not a fault."""
    frame = load_frame(name)
    assert any(parse_inverter_payload(frame, wrong_version)[key] for key in fault_keys)

    reader = InverterReader(
        host="192.168.0.50", port=502, serial_port=None, baudrate=9600, payload_version=wrong_version
    )
    payloads = []
    reader.on_payload = payloads.append
    reader._handle_frame(frame)

    assert [payloads[0][key] for key in fault_keys] == [None] * 8
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "payload version" in warnings[0]
    assert not any("reports a fault" in message for message in warnings)


def test_fault_is_kept_when_no_payload_version_fits(caplog):
    """With the grid down the frequency is 0 for both versions; a fault must still show."""
    frame = bytearray(with_fault_word(GOOD_FRAME, 2, 0x8))
    frame[15:21] = b"\x00" * 6  # phase R voltage, current and frequency
    frame[-4:-2] = calculate_crc(bytes(frame[2:-4]))
    reader = make_reader()
    payloads = []
    reader.on_payload = payloads.append
    reader._handle_frame(bytes(frame))
    assert payloads[0]["grid_frequency_R"] == 0
    assert payloads[0]["fault_2"] == 0x8
    assert any("reports a fault" in r.getMessage() for r in caplog.records)

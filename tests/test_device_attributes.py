"""Tests for the device attribute frame (function code 0x01): model and firmware."""
import asyncio
import logging
import struct

from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.foxess_tseries.const import DOMAIN
from custom_components.foxess_tseries.device import format_sw_version
from custom_components.foxess_tseries.helpers.inverter_payload import (
    calculate_crc,
    parse_device_attributes,
)
from custom_components.foxess_tseries.reader import InverterReader, extract_frame

from .fixture_frames import FIRMWARE_FIXTURE, load_frame

TCP_DATA = {"connection_type": "tcp", "ip_address": "192.168.0.50", "port": 502, "payload_version": 0}
FIRMWARE_FRAME = load_frame(FIRMWARE_FIXTURE)
TELEMETRY_FRAME = load_frame("t10-g3-mqtt-telemetry.hex")
SW_VERSION = "Master 1.24, Slave 1.00, Manager 1.14"


def attribute_frame(data: bytes) -> bytes:
    """A device attribute frame around data, with a valid checksum."""
    body = b"\x01" + FIRMWARE_FRAME[3:7] + struct.pack(">H", len(data)) + data
    return b"\x7e\x7e" + body + calculate_crc(body) + b"\xe7\xe7"


def make_reader():
    reader = InverterReader(
        host="192.168.0.50", port=502, serial_port=None, baudrate=9600, payload_version=0
    )
    attributes, payloads = [], []
    reader.on_device_attributes = attributes.append
    reader.on_payload = payloads.append
    return reader, attributes, payloads


def test_fixture_is_decoded():
    assert parse_device_attributes(FIRMWARE_FRAME) == {
        "master_version": "1.24",
        "slave_version": "1.00",
        "manager_version": "1.14",
        "model": "T10-G3",
    }


def test_f4600_fixture_is_decoded():
    """A second model: the versions match what the owner reported in issue #2."""
    parsed = parse_device_attributes(load_frame("f4600-v1-firmware.hex"))
    assert parsed == {
        "master_version": "1.73",
        "slave_version": "1.06",
        "manager_version": "2.46",
        "model": "F4600",
    }
    assert format_sw_version(parsed) == "Master 1.73, Slave 1.06, Manager 2.46"


def test_attribute_frame_helper_reproduces_the_fixture():
    assert attribute_frame(FIRMWARE_FRAME[9:-4]) == FIRMWARE_FRAME


def test_format_sw_version():
    assert format_sw_version(parse_device_attributes(FIRMWARE_FRAME)) == SW_VERSION
    assert format_sw_version({"master_version": "1.58", "slave_version": None}) == "Master 1.58"
    assert format_sw_version({}) is None


def test_versions_without_a_model():
    parsed = parse_device_attributes(attribute_frame(b"1.24\x00\x001.00\x00\x001.14\x00\x00" + b"\x00" * 20))
    assert parsed["master_version"] == "1.24"
    assert parsed["model"] is None


def test_model_at_another_position_is_found():
    data = b"1.58\x00\x001.02\x00\x001.20\x00\x00" + b"\x00" * 3 + b"T8-G3" + b"\x00" * 9
    assert parse_device_attributes(attribute_frame(data))["model"] == "T8-G3"


def test_unreadable_fields_are_none():
    data = b"\xff\xfe\x01\x02\x03\x04" + b"\x00" * 6 + b"1.14\x00\x00" + b"\x80\x90" * 10
    assert parse_device_attributes(attribute_frame(data)) == {
        "master_version": None,
        "slave_version": None,
        "manager_version": "1.14",
        "model": None,
    }


def test_too_short_or_broken_frames_return_none():
    assert parse_device_attributes(attribute_frame(b"1.24")) is None
    assert parse_device_attributes(b"") is None
    assert parse_device_attributes(None) is None


def test_extract_frame_cuts_attribute_frames_by_length():
    stream = FIRMWARE_FRAME + TELEMETRY_FRAME
    assert extract_frame(stream) == (FIRMWARE_FRAME, len(FIRMWARE_FRAME))


async def test_reader_handles_firmware_then_telemetry_burst():
    """The two MQTT captures are consecutive messages; neither may eat the other."""
    reader, attributes, payloads = make_reader()
    stream = asyncio.StreamReader()
    stream.feed_data(FIRMWARE_FRAME + TELEMETRY_FRAME)
    stream.feed_eof()
    reader._reader = stream
    reader._handle_frame(await reader._read_frame())
    reader._handle_frame(await reader._read_frame())

    assert attributes == [parse_device_attributes(FIRMWARE_FRAME)]
    assert len(payloads) == 1
    assert payloads[0]["gen_power"] == 4361
    assert reader._frames_rejected == 0


def test_reader_logs_decoded_fields(caplog):
    caplog.set_level(logging.DEBUG)
    reader, _, _ = make_reader()
    reader._handle_frame(FIRMWARE_FRAME)
    assert any(
        "Device attributes from" in r.getMessage() and "T10-G3" in r.getMessage() and "1.24" in r.getMessage()
        for r in caplog.records
    )


def test_reader_rejects_corrupt_attribute_frames():
    reader, attributes, _ = make_reader()
    corrupt = bytearray(FIRMWARE_FRAME)
    corrupt[40] ^= 0xFF
    reader._handle_frame(bytes(corrupt))
    reader._handle_frame(FIRMWARE_FRAME[:60] + b"\xe7\xe7")  # cut short
    assert attributes == []
    assert reader._frames_rejected == 2


async def setup_entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, data=TCP_DATA, version=2)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def get_device(hass, entry):
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    return devices[0]


async def test_device_gets_model_and_firmware(hass, no_reader, caplog):
    caplog.set_level(logging.INFO)
    entry = await setup_entry(hass)
    reader = hass.data[DOMAIN][entry.entry_id]
    assert get_device(hass, entry).model is None
    assert get_device(hass, entry).sw_version is None

    reader._handle_frame(FIRMWARE_FRAME)
    await hass.async_block_till_done()
    device = get_device(hass, entry)
    assert device.model == "T10-G3"
    assert device.sw_version == SW_VERSION
    assert device.manufacturer == "FoxESS"
    assert device.name == "FoxESS T Series"

    # The same frame again changes nothing and is not logged again.
    logged = [r for r in caplog.records if "Inverter reports model" in r.getMessage()]
    assert len(logged) == 1
    reader._handle_frame(FIRMWARE_FRAME)
    await hass.async_block_till_done()
    assert len([r for r in caplog.records if "Inverter reports model" in r.getMessage()]) == 1


async def test_partial_attributes_do_not_erase_known_values(hass, no_reader):
    entry = await setup_entry(hass)
    reader = hass.data[DOMAIN][entry.entry_id]
    reader._handle_frame(FIRMWARE_FRAME)
    # A later frame with new versions but no readable model keeps the model.
    reader._handle_frame(attribute_frame(b"1.25\x00\x001.00\x00\x001.14\x00\x00" + b"\x00" * 20))
    await hass.async_block_till_done()
    device = get_device(hass, entry)
    assert device.model == "T10-G3"
    assert device.sw_version == "Master 1.25, Slave 1.00, Manager 1.14"


async def test_device_survives_a_reload(hass, no_reader):
    entry = await setup_entry(hass)
    hass.data[DOMAIN][entry.entry_id]._handle_frame(FIRMWARE_FRAME)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    device = get_device(hass, entry)
    assert device.model == "T10-G3"
    assert device.sw_version == SW_VERSION

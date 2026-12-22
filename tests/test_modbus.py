"""Tests for the experimental Modbus polling scaffold."""
import asyncio
import struct
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.foxess_tseries import modbus_reader as modbus_reader_module
from custom_components.foxess_tseries import reader as reader_module
from custom_components.foxess_tseries.const import DOMAIN
from custom_components.foxess_tseries.helpers.inverter_payload import calculate_crc
from custom_components.foxess_tseries.helpers.modbus import (
    ModbusError,
    ModbusExceptionResponse,
    build_read_request,
    parse_read_response,
    response_length,
    split_register_range,
)
from custom_components.foxess_tseries.modbus_reader import ModbusPollingReader
from custom_components.foxess_tseries.modbus_registers import (
    LIVE_REGISTER_COUNT,
    LIVE_REGISTER_START,
    REGISTER_MAP,
    RegisterDefinition,
    decode_registers,
)
from custom_components.foxess_tseries.reader import InverterReader

from .fakes import FakeTransport, wait_for

POLL = {"slave_id": 1, "function_code": 3, "register_start": 39000, "register_count": 160, "poll_interval": 10}
MODBUS_TCP_INPUT = {"ip_address": "192.168.0.60", "port": 502, **POLL}
MODBUS_SERIAL_INPUT = {"serial_port": "/dev/ttyUSB0", "baudrate": 9600, **POLL}
MODBUS_TCP_DATA = {"connection_type": "modbus", "modbus_transport": "tcp", **MODBUS_TCP_INPUT}


# ---- Request builder ----

def test_request_matches_published_modbus_examples():
    # Reference frames from the Modbus RTU literature, CRC low byte first.
    assert build_read_request(1, 3, 0, 10) == bytes.fromhex("01030000000ac5cd")
    assert build_read_request(1, 4, 0, 1) == bytes.fromhex("01040000000131ca")


def test_request_for_the_live_data_block():
    request = build_read_request(1, 3, 39000, 125)
    assert request[:6] == bytes.fromhex("0103" "9858" "007d")
    assert len(request) == 8
    # Built with the integration's existing CRC routine.
    assert request[6:] == calculate_crc(request[:6])
    assert build_read_request(1, 4, 39125, 35)[:6] == bytes.fromhex("0104" "98d5" "0023")


@pytest.mark.parametrize(
    ("slave_id", "function_code", "start", "count"),
    [
        (248, 3, 0, 1),      # slave address out of range
        (1, 6, 0, 1),        # not a read function
        (1, 3, 0, 0),        # nothing to read
        (1, 3, 0, 126),      # more than one request may carry
        (1, 3, 65535, 2),    # runs past the last register
        (1, 3, -1, 1),
    ],
)
def test_request_rejects_invalid_arguments(slave_id, function_code, start, count):
    with pytest.raises(ValueError):
        build_read_request(slave_id, function_code, start, count)


def test_live_block_is_split_into_two_requests():
    assert split_register_range(39000, 160) == [(39000, 125), (39125, 35)]
    assert split_register_range(0, 125) == [(0, 125)]
    assert split_register_range(10, 251) == [(10, 125), (135, 125), (260, 1)]
    with pytest.raises(ValueError):
        split_register_range(0, 0)


# ---- Response parser ----

def response(values, slave_id=1, function_code=3):
    body = struct.pack(">BBB", slave_id, function_code, 2 * len(values)) + struct.pack(f">{len(values)}H", *values)
    return body + calculate_crc(body)


def test_response_is_parsed():
    frame = response([0x0001, 0xFFFF, 0x1234])
    assert len(frame) == response_length(3)
    assert parse_read_response(frame, 1, 3, 3) == [1, 0xFFFF, 0x1234]


def test_exception_response_is_reported():
    # Slave 1, function 3 with the error bit, exception 2 (illegal data address).
    with pytest.raises(ModbusExceptionResponse) as raised:
        parse_read_response(bytes.fromhex("018302c0f1"), 1, 3, 10)
    assert raised.value.exception_code == 2


@pytest.mark.parametrize(
    "frame",
    [
        b"",
        b"\x01\x03",
        response([1, 2, 3])[:-1] + b"\x00",       # checksum does not match
        response([1, 2, 3], slave_id=2),            # another slave answered
        response([1, 2, 3], function_code=4),       # answer to another function
        response([1, 2]),                           # fewer registers than asked for
    ],
)
def test_unusable_responses_are_rejected(frame):
    with pytest.raises(ModbusError):
        parse_read_response(frame, 1, 3, 3)


# ---- Register map ----

def test_register_map_holds_only_placeholders():
    """Fails on purpose once real entries are added: update the docs then."""
    assert REGISTER_MAP
    for definition in REGISTER_MAP:
        assert definition.placeholder
        assert definition.key.startswith("placeholder_")
        assert LIVE_REGISTER_START <= definition.address
        assert definition.address + definition.count <= LIVE_REGISTER_START + LIVE_REGISTER_COUNT
    assert (LIVE_REGISTER_START, LIVE_REGISTER_COUNT) == (39000, 160)


def test_decode_registers():
    register_map = (
        RegisterDefinition(address=100, key="plain"),
        RegisterDefinition(address=101, key="signed_scaled", signed=True, scale=0.1),
        RegisterDefinition(address=102, key="wide", count=2),
        RegisterDefinition(address=104, key="wide_signed", count=2, signed=True),
        RegisterDefinition(address=200, key="outside"),
        RegisterDefinition(address=105, key="half_outside", count=2),
    )
    values = [7, 0xFFFE, 0x0001, 0x0002, 0xFFFF, 0xFFFF]
    assert decode_registers(100, values, register_map) == {
        "plain": 7,
        "signed_scaled": -0.2,
        "wide": 0x00010002,
        "wide_signed": -1,
    }


def test_decode_placeholder_map_over_the_live_block():
    decoded = decode_registers(39000, list(range(160)))
    assert decoded["placeholder_first_register"] == 0
    assert decoded["placeholder_last_register"] == 159
    assert set(decoded) == {definition.key for definition in REGISTER_MAP}


# ---- Polling reader ----

def make_reader(**kwargs):
    options = {
        "host": "192.168.0.60", "port": 502, "serial_port": None, "baudrate": 9600,
        "slave_id": 1, "function_code": 3, "register_start": 39000, "register_count": 160,
        "poll_interval": 0.01,
    }
    options.update(kwargs)
    reader = ModbusPollingReader(**options)
    polls, lost = [], []
    reader.on_registers = lambda start, values: polls.append((start, values))
    reader.on_lost = lambda: lost.append(True)
    return reader, polls, lost


def inverter(request):
    """Answer a read request with registers holding their own address."""
    slave_id, function_code, start, count = struct.unpack(">BBHH", request[:6])
    assert request[6:] == calculate_crc(request[:6])
    return response(list(range(start, start + count)), slave_id, function_code)


@pytest.fixture
def fast_timers(monkeypatch):
    monkeypatch.setattr(reader_module, "RECONNECT_DELAY", 0.01)
    monkeypatch.setattr(reader_module, "NO_DATA_TIMEOUT", 0.05)
    monkeypatch.setattr(reader_module, "CONNECT_TIMEOUT", 0.5)
    monkeypatch.setattr(modbus_reader_module, "RESPONSE_TIMEOUT", 0.02)
    monkeypatch.setattr(modbus_reader_module, "DRAIN_TIMEOUT", 0.005)


@pytest.fixture
async def running():
    readers = []

    def track(made):
        readers.append(made[0])
        return made

    yield track
    for reader in readers:
        await reader.async_stop()


def test_reader_describes_itself():
    reader, _, _ = make_reader(poll_interval=10)
    assert reader.describe() == (
        "Modbus polling (slave 1, function 3, registers 39000-39159 every 10s) "
        "over TCP bridge 192.168.0.60:502"
    )
    assert "serial port /dev/ttyUSB0" in make_reader(serial_port="/dev/ttyUSB0")[0].describe()


def test_reader_rejects_an_invalid_range():
    with pytest.raises(ValueError):
        make_reader(register_start=65500, register_count=100)
    with pytest.raises(ValueError):
        make_reader(function_code=6)


async def test_polls_the_configured_range_over_tcp(fast_timers, running):
    transport = FakeTransport(inverter)
    with patch.object(reader_module.asyncio, "open_connection", transport.open):
        reader, polls, lost = running(make_reader())
        reader.start()
        await wait_for(lambda: len(polls) >= 2)
        await reader.async_stop()

    start, values = polls[0]
    assert start == 39000
    assert values == list(range(39000, 39160))
    # Each poll is two requests, because one request carries 125 registers at most.
    assert transport.written[:2] == [
        build_read_request(1, 3, 39000, 125),
        build_read_request(1, 3, 39125, 35),
    ]
    assert len(transport.connections) == 1
    assert not lost


async def test_polls_over_a_serial_port(fast_timers, running):
    transport = FakeTransport(inverter)
    with patch.object(reader_module.serialx, "open_serial_connection", transport.open):
        reader, polls, _ = running(
            make_reader(serial_port="/dev/ttyUSB0", function_code=4, register_start=39000, register_count=10)
        )
        reader.start()
        await wait_for(lambda: polls)
        await reader.async_stop()
    assert polls[0] == (39000, list(range(39000, 39010)))
    assert transport.written[0] == build_read_request(1, 4, 39000, 10)


async def test_silence_is_reported_as_lost_once(fast_timers, running):
    transport = FakeTransport(lambda request: None)
    with patch.object(reader_module.asyncio, "open_connection", transport.open):
        reader, polls, lost = running(make_reader())
        reader.start()
        await wait_for(lambda: lost)
        await asyncio.sleep(0.1)
        await reader.async_stop()
    assert not polls
    assert len(lost) == 1
    assert reader._polls_failed >= 2
    # A few failed polls do not close the connection.
    assert len(transport.connections) == 1


async def test_tcp_connection_is_cycled_after_many_failed_polls(fast_timers, running, monkeypatch):
    monkeypatch.setattr(modbus_reader_module, "TCP_CYCLE_AFTER_FAILED_POLLS", 3)
    transport = FakeTransport(lambda request: None)
    with patch.object(reader_module.asyncio, "open_connection", transport.open):
        reader, polls, _ = running(make_reader())
        reader.start()
        await wait_for(lambda: len(transport.connections) >= 2)
        assert transport.connections[0][1].closed
        # The new connection is used and works once the device answers again.
        transport.responder = inverter
        await wait_for(lambda: polls)
        await reader.async_stop()


async def test_serial_port_is_not_cycled_after_failed_polls(fast_timers, running, monkeypatch):
    monkeypatch.setattr(modbus_reader_module, "TCP_CYCLE_AFTER_FAILED_POLLS", 2)
    transport = FakeTransport(lambda request: None)
    with patch.object(reader_module.serialx, "open_serial_connection", transport.open):
        reader, _, _ = running(make_reader(serial_port="/dev/ttyUSB0"))
        reader.start()
        await wait_for(lambda: reader._polls_failed >= 5)
        await reader.async_stop()
    assert len(transport.connections) == 1


async def test_failing_callback_does_not_stop_polling(fast_timers, running, caplog):
    transport = FakeTransport(inverter)
    calls = []

    def flaky(start, values):
        calls.append(start)
        if len(calls) == 1:
            raise ValueError("boom")

    with patch.object(reader_module.asyncio, "open_connection", transport.open):
        reader, _, _ = running(make_reader())
        reader.on_registers = flaky
        reader.start()
        await wait_for(lambda: len(calls) >= 3)
        assert not reader._task.done()
        await reader.async_stop()
    assert any("Unexpected error while handling registers" in r.getMessage() for r in caplog.records)


async def test_recovers_after_bad_and_exception_responses(fast_timers, running):
    answers = iter([
        b"\x01\x03\xfa" + b"\x00" * 252,   # right length, wrong checksum
        bytes.fromhex("018302c0f1"),       # Modbus exception
    ])

    def flaky(request):
        return next(answers, None) or inverter(request)

    transport = FakeTransport(flaky)
    with patch.object(reader_module.asyncio, "open_connection", transport.open):
        reader, polls, _ = running(make_reader())
        reader.start()
        await wait_for(lambda: polls)
        await reader.async_stop()
    assert reader._polls_failed == 2
    assert polls[0][1] == list(range(39000, 39160))


async def test_reconnects_after_the_connection_closes(fast_timers, running):
    transport = FakeTransport(inverter)
    with patch.object(reader_module.asyncio, "open_connection", transport.open):
        reader, polls, _ = running(make_reader())
        reader.start()
        await wait_for(lambda: polls)
        # The bridge closes the connection: stop answering, then send EOF.
        transport.responder = None
        transport.reader.feed_eof()
        await wait_for(lambda: len(transport.connections) == 2)
        seen = len(polls)
        transport.responder = inverter
        await wait_for(lambda: len(polls) > seen)
        await reader.async_stop()


# ---- Config flow ----

async def start_modbus_flow(hass, transport):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"connection_type": "modbus"}
    )
    assert result["step_id"] == "modbus"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"modbus_transport": transport}
    )


async def test_flow_creates_modbus_tcp_entry(hass, no_reader):
    result = await start_modbus_flow(hass, "tcp")
    assert result["step_id"] == "modbus_tcp"
    defaults = {str(key): key.default() for key in result["data_schema"].schema if str(key) in POLL}
    assert defaults == POLL

    with patch("custom_components.foxess_tseries.config_flow.ping_server", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"ip_address": "192.168.0.60", "port": 502}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == MODBUS_TCP_DATA


async def test_flow_creates_modbus_serial_entry(hass, no_reader):
    result = await start_modbus_flow(hass, "serial")
    assert result["step_id"] == "modbus_serial"
    user_input = {**MODBUS_SERIAL_INPUT, "function_code": 4, "register_count": 20, "poll_interval": 30}
    with patch(
        "custom_components.foxess_tseries.config_flow.validate_serial_port", return_value=None
    ), patch("custom_components.foxess_tseries.reader.InverterReader.async_connect"):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"connection_type": "modbus", "modbus_transport": "serial", **user_input}


async def test_flow_rejects_a_range_past_the_last_register(hass):
    result = await start_modbus_flow(hass, "tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**MODBUS_TCP_INPUT, "register_start": 65500, "register_count": 100}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_register_range"}


async def test_flow_reports_unreachable_bridge(hass):
    result = await start_modbus_flow(hass, "tcp")
    with patch("custom_components.foxess_tseries.config_flow.ping_server", return_value=False):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], MODBUS_TCP_INPUT)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_flow_rejects_a_connection_that_is_already_used(hass):
    # A passive entry on the same bridge: both cannot own the RS485 line.
    MockConfigEntry(
        domain=DOMAIN,
        data={"connection_type": "tcp", "ip_address": "192.168.0.60", "port": 502, "payload_version": 0},
        version=2,
    ).add_to_hass(hass)
    result = await start_modbus_flow(hass, "tcp")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], MODBUS_TCP_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# ---- Setup ----

async def setup_entry(hass, data):
    entry = MockConfigEntry(domain=DOMAIN, data=data, version=2)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_modbus_entry_uses_the_polling_reader(hass, no_reader):
    entry = await setup_entry(hass, {**MODBUS_TCP_DATA, "slave_id": 5, "poll_interval": 30})
    assert entry.state is ConfigEntryState.LOADED
    reader = hass.data[DOMAIN][entry.entry_id]
    assert isinstance(reader, ModbusPollingReader)
    assert reader._slave_id == 5
    assert reader._poll_interval == 30
    assert (reader._register_start, reader._register_count) == (39000, 160)


async def test_passive_entries_keep_the_passive_reader(hass, no_reader):
    entry = await setup_entry(
        hass, {"connection_type": "tcp", "ip_address": "192.168.0.50", "port": 502, "payload_version": 0}
    )
    reader = hass.data[DOMAIN][entry.entry_id]
    assert type(reader) is InverterReader
    registry = er.async_get(hass)
    assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == 32


async def test_modbus_entry_only_has_the_placeholder_sensor(hass, no_reader):
    entry = await setup_entry(hass, MODBUS_TCP_DATA)
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert [e.unique_id for e in entities] == [f"{entry.entry_id}_modbus_registers_read"]

    reader = hass.data[DOMAIN][entry.entry_id]
    assert hass.states.get("sensor.modbus_registers_read").state == "unknown"

    reader.on_registers(39000, list(range(160)))
    await hass.async_block_till_done()
    state = hass.states.get("sensor.modbus_registers_read")
    assert state.state == "160"
    assert state.attributes["register_start"] == 39000
    assert state.attributes["placeholder_last_register"] == 159

    reader.on_lost()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.modbus_registers_read").state == "0"


async def test_modbus_entry_unloads(hass, no_reader):
    entry = await setup_entry(hass, MODBUS_TCP_DATA)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED

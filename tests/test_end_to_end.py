"""End-to-end: real captures sent over a real TCP socket to a set-up config entry."""
import asyncio

import pytest
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.foxess_tseries.const import DOMAIN

from .fakes import wait_for
from .fixture_frames import load_frame


class FakeBridge:
    """A TCP server standing in for an RS485 to TCP bridge."""

    def __init__(self):
        self.writers = []
        self.server = None

    async def start(self):
        self.server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def _accept(self, reader, writer):
        self.writers.append(writer)

    async def send(self, data: bytes):
        await wait_for(lambda: self.writers)
        self.writers[-1].write(data)
        await self.writers[-1].drain()

    async def stop(self):
        for writer in self.writers:
            writer.close()
        self.server.close()
        await self.server.wait_closed()


@pytest.fixture
async def bridge(socket_enabled):
    fake = FakeBridge()
    fake.port = await fake.start()
    yield fake
    await fake.stop()


async def setup_entry(hass, port, payload_version):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"connection_type": "tcp", "ip_address": "127.0.0.1", "port": port, "payload_version": payload_version},
        version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def state(hass, key):
    found = hass.states.get(f"sensor.foxess_t_series_{key}")
    return found.state if found else None


async def test_version_0_inverter_over_tcp(hass, bridge):
    entry = await setup_entry(hass, bridge.port, 0)
    try:
        assert state(hass, "inverter_status") == "waiting"

        # Firmware and telemetry arrive in one burst, split at an awkward place.
        burst = load_frame("t10-g3-mqtt-firmware.hex") + load_frame("t10-g3-mqtt-telemetry.hex")
        await bridge.send(b"\x00\x13" + burst[:200])
        await bridge.send(burst[200:])
        await wait_for(lambda: state(hass, "inverter_status") == "online")

        assert state(hass, "generation_power") == "4361"
        assert state(hass, "grid_voltage_r") == "240.5"
        assert state(hass, "grid_power_r") == "1441"
        assert state(hass, "yield_today") == "5.5"
        assert state(hass, "total_yield") == "2177.6"
        device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
        assert device.model == "T10-G3"
        assert device.sw_version == "Master 1.24, Slave 1.00, Manager 1.14"

        await bridge.send(load_frame("t10-g3-original.hex"))
        await wait_for(lambda: state(hass, "generation_power") == "6120")
        assert state(hass, "total_yield") == "2185.0"
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_version_1_inverter_over_tcp(hass, bridge):
    entry = await setup_entry(hass, bridge.port, 1)
    try:
        await bridge.send(load_frame("f4600-v1-firmware.hex") + load_frame("f4600-v1-telemetry.hex"))
        await wait_for(lambda: state(hass, "inverter_status") == "online")

        assert state(hass, "generation_power") == "81"
        assert state(hass, "grid_power") == "0"
        assert state(hass, "grid_voltage_r") == "245.1"
        assert state(hass, "grid_frequency_r") == "50.05"
        assert state(hass, "grid_power_r") == "81"
        assert state(hass, "yield_today") == "18.6"
        assert state(hass, "total_yield") == "171.2"
        device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
        assert device.model == "F4600"
        assert device.sw_version == "Master 1.73, Slave 1.06, Manager 2.46"
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)

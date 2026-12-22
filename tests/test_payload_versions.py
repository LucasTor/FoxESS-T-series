"""Guards for the payload version handling: two manual versions, no detection."""
import logging

import pytest
from homeassistant.data_entry_flow import InvalidData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.foxess_tseries.config_flow import PAYLOAD_VERSION_VALIDATOR
from custom_components.foxess_tseries.const import DEFAULT_PAYLOAD_VERSION, DOMAIN
from custom_components.foxess_tseries.helpers.inverter_payload import PAYLOAD_VERSIONS
from custom_components.foxess_tseries.reader import InverterReader

from .test_inverter_payload import build_frame

TCP_DATA = {"connection_type": "tcp", "ip_address": "192.168.0.50", "port": 502, "payload_version": 0}


def test_exactly_two_payload_versions_are_supported():
    assert PAYLOAD_VERSIONS == (0, 1)
    assert DEFAULT_PAYLOAD_VERSION == 0
    assert [PAYLOAD_VERSION_VALIDATOR(version) for version in (0, 1)] == [0, 1]
    for unsupported in (-1, 2, 3):
        with pytest.raises(Exception):
            PAYLOAD_VERSION_VALIDATOR(unsupported)


async def test_options_flow_rejects_other_versions(hass, no_reader):
    entry = MockConfigEntry(domain=DOMAIN, data=TCP_DATA, version=2)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {"payload_version": 2}
        )


def test_reader_keeps_the_configured_version_after_the_warning(caplog):
    """A frame that only fits the other version is warned about, not switched to."""
    reader = InverterReader(
        host="192.168.0.50", port=502, serial_port=None, baudrate=9600, payload_version=1
    )
    payloads = []
    reader.on_payload = payloads.append

    reader._handle_frame(build_frame(0))
    reader._handle_frame(build_frame(0))

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "Change the payload version" in warnings[0].getMessage()
    assert reader._payload_version == 1
    # Both frames are still decoded with the configured version (shifted values).
    assert len(payloads) == 2
    assert all(payload["grid_frequency_R"] != 60.04 for payload in payloads)

"""Tests for the device, entity names, unique IDs and default-disabled entities."""
import json
from pathlib import Path

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.foxess_tseries.const import DOMAIN
from custom_components.foxess_tseries.helpers.inverter_payload import fault_keys
from custom_components.foxess_tseries.sensor import (
    SENSOR_DESCRIPTIONS,
    FoxESSTSeriesSensorEntity,
)

from .fixture_frames import load_frame
from .test_inverter_payload import build_frame

TCP_DATA = {"connection_type": "tcp", "ip_address": "192.168.0.50", "port": 502, "payload_version": 0}
COMPONENT = Path(__file__).parent.parent / "custom_components" / "foxess_tseries"

# The sensor keys of version 1.2.0, in their original spelling. Unique IDs are
# built from them, so this list must not change.
ORIGINAL_SENSOR_KEYS = [
    "grid_power", "gen_power", "load_power",
    "grid_voltage_R", "grid_current_R", "grid_frequency_R", "grid_power_R",
    "grid_voltage_S", "grid_current_S", "grid_frequency_S", "grid_power_S",
    "grid_voltage_T", "grid_current_T", "grid_frequency_T", "grid_power_T",
    "PV1_voltage", "PV1_current", "PV1_power",
    "PV2_voltage", "PV2_current", "PV2_power",
    "PV3_voltage", "PV3_current", "PV3_power",
    "PV4_voltage", "PV4_current", "PV4_power",
    "boost_temperature", "inverter_temperature", "ambient_temperature",
    "todays_yield", "total_yield",
    "inverter_status",
    "fault_1", "fault_2", "fault_3", "fault_4", "fault_5", "fault_6", "fault_7", "fault_8",
]
PV34_KEYS = [key for key in ORIGINAL_SENSOR_KEYS if key.startswith(("PV3", "PV4"))]


async def setup_entry(hass, existing=(), **kwargs):
    """Set up an entry. Keys in existing are registered first, like an older install."""
    entry = MockConfigEntry(domain=DOMAIN, data=TCP_DATA, version=2, **kwargs)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for key in existing:
        registry.async_get_or_create(
            "sensor", DOMAIN, f"{entry.entry_id}_{key}", config_entry=entry,
            suggested_object_id=key.lower(),
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_sensor_keys_are_unchanged():
    assert [d.key for d in SENSOR_DESCRIPTIONS] + ["inverter_status"] + fault_keys == ORIGINAL_SENSOR_KEYS


async def test_unique_ids_are_unchanged(hass, no_reader):
    entry = await setup_entry(hass)
    registered = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert sorted(e.unique_id for e in registered) == sorted(
        f"{entry.entry_id}_{key}" for key in ORIGINAL_SENSOR_KEYS
    )


async def test_all_entities_belong_to_one_device(hass, no_reader):
    entry = await setup_entry(hass)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    device = devices[0]
    assert device.manufacturer == "FoxESS"
    assert device.name == "FoxESS T Series"
    assert device.identifiers == {(DOMAIN, entry.entry_id)}

    registered = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert len(registered) == 41
    assert {e.device_id for e in registered} == {device.id}


async def test_each_config_entry_gets_its_own_device(hass, no_reader):
    first = await setup_entry(hass)
    second = MockConfigEntry(domain=DOMAIN, data={**TCP_DATA, "ip_address": "192.168.0.51"}, version=2)
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    registry = dr.async_get(hass)
    first_device = dr.async_entries_for_config_entry(registry, first.entry_id)
    second_device = dr.async_entries_for_config_entry(registry, second.entry_id)
    assert len(first_device) == len(second_device) == 1
    assert first_device[0].id != second_device[0].id


@pytest.mark.parametrize(
    ("key", "name"),
    [
        ("pv1_voltage", "PV1 voltage"),
        ("grid_power", "Grid power"),
        ("total_yield", "Total yield"),
        ("yield_today", "Yield today"),
        ("grid_voltage_r", "Grid voltage R"),
        ("generation_power", "Generation power"),
        ("inverter_status", "Inverter status"),
    ],
)
async def test_entity_names_come_from_translations(hass, no_reader, key, name):
    await setup_entry(hass)
    state = hass.states.get(f"sensor.foxess_t_series_{key}")
    assert state.attributes["friendly_name"] == f"FoxESS T Series {name}"


@pytest.mark.parametrize("filename", ["strings.json", "translations/en.json"])
def test_every_entity_has_a_translated_name(filename):
    names = json.loads((COMPONENT / filename).read_text())["entity"]["sensor"]
    assert sorted(names) == sorted(key.lower() for key in ORIGINAL_SENSOR_KEYS)
    assert all(entry["name"] for entry in names.values())


async def test_existing_entities_keep_their_entity_ids(hass, no_reader):
    """Entities registered by an older version keep entity ID and history."""
    entry = await setup_entry(hass, existing=["grid_power", "grid_voltage_R", "total_yield"])
    registry = er.async_get(hass)
    for key, entity_id in (
        ("grid_power", "sensor.grid_power"),
        ("grid_voltage_R", "sensor.grid_voltage_r"),
        ("total_yield", "sensor.total_yield"),
    ):
        assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}") == entity_id
        assert registry.async_get(entity_id).device_id is not None

    hass.data[DOMAIN][entry.entry_id]._handle_frame(build_frame(0))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.grid_voltage_r").state == "240.1"
    assert hass.states.get("sensor.grid_voltage_r").attributes["friendly_name"] == "FoxESS T Series Grid voltage R"
    # Entities that did not exist before get the new style of entity ID.
    assert hass.states.get("sensor.foxess_t_series_generation_power").state == "495"


def test_native_values_are_numbers():
    description = next(d for d in SENSOR_DESCRIPTIONS if d.key == "grid_voltage_R")
    sensor = FoxESSTSeriesSensorEntity("entry", description)
    assert sensor.native_value is None
    sensor.received_message(240.1)
    assert sensor.native_value == 240.1 and isinstance(sensor.native_value, float)
    sensor.received_message(0)
    assert sensor.native_value == 0 and isinstance(sensor.native_value, int)


async def test_states_from_a_real_frame(hass, no_reader):
    entry = await setup_entry(hass)
    hass.data[DOMAIN][entry.entry_id]._handle_frame(load_frame("t10-g3-original.hex"))
    await hass.async_block_till_done()
    expected = {
        "grid_voltage_r": "239.5", "grid_current_r": "8.5", "grid_frequency_r": "49.99",
        "grid_power_r": "2033", "generation_power": "6120", "pv1_power": "5124.48",
        "inverter_temperature": "44", "yield_today": "13.0", "total_yield": "2185.0",
        "inverter_status": "online",
    }
    for key, value in expected.items():
        assert hass.states.get(f"sensor.foxess_t_series_{key}").state == value


async def test_pv3_and_pv4_are_disabled_on_new_installs(hass, no_reader):
    entry = await setup_entry(hass)
    registry = er.async_get(hass)
    for key in ORIGINAL_SENSOR_KEYS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        disabled = registry.async_get(entity_id).disabled_by
        if key in PV34_KEYS or key.startswith("fault_"):
            assert disabled is er.RegistryEntryDisabler.INTEGRATION, key
        else:
            assert disabled is None, key

    # Frames are handled without the disabled entities.
    hass.data[DOMAIN][entry.entry_id]._handle_frame(build_frame(0))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.foxess_t_series_pv2_voltage").state == "273.7"
    assert hass.states.get("sensor.foxess_t_series_pv3_voltage") is None


async def test_pv3_and_pv4_stay_enabled_for_existing_users(hass, no_reader):
    entry = await setup_entry(hass, existing=PV34_KEYS)
    registry = er.async_get(hass)
    for key in PV34_KEYS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        assert entity_id == f"sensor.{key.lower()}"
        assert registry.async_get(entity_id).disabled_by is None

    hass.data[DOMAIN][entry.entry_id]._handle_frame(build_frame(0))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.pv3_voltage").state == "0.0"
    assert hass.states.get("sensor.pv4_power").state == "0.0"

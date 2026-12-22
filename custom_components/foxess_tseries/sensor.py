"""FoxESS T Series sensor platform."""
from __future__ import annotations

from dataclasses import dataclass
import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
)

from .const import CONF_UNAVAILABLE_WHEN_ASLEEP, DEFAULT_UNAVAILABLE_WHEN_ASLEEP, DOMAIN
from .device import build_device_info
from .helpers.inverter_payload import fault_keys

_LOGGER = logging.getLogger(__name__)

STATUS_WAITING = "waiting"
STATUS_ONLINE = "online"
STATUS_OFFLINE = "offline"
STATUS_ERROR = "error"


@dataclass(frozen=True, kw_only=True)
class FoxESSTSeriesSensorDescription(SensorEntityDescription):
    """Describes a sensor fed by one key of the parsed payload.

    The key is also the suffix of the unique ID, so it must never change: the
    entity registry uses it to keep a user's entity IDs and history.
    """

    # Live values are zeroed (or made unavailable) when the inverter sleeps.
    # Temperatures and yields are not live and keep their last value.
    live: bool = True


def _power(key: str, **kwargs) -> FoxESSTSeriesSensorDescription:
    return FoxESSTSeriesSensorDescription(
        key=key,
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        **kwargs,
    )


def _voltage(key: str, **kwargs) -> FoxESSTSeriesSensorDescription:
    return FoxESSTSeriesSensorDescription(
        key=key,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        **kwargs,
    )


def _current(key: str, **kwargs) -> FoxESSTSeriesSensorDescription:
    return FoxESSTSeriesSensorDescription(
        key=key,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        **kwargs,
    )


def _frequency(key: str) -> FoxESSTSeriesSensorDescription:
    return FoxESSTSeriesSensorDescription(
        key=key,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
    )


def _temperature(key: str) -> FoxESSTSeriesSensorDescription:
    return FoxESSTSeriesSensorDescription(
        key=key,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        live=False,
    )


def _energy(key: str) -> FoxESSTSeriesSensorDescription:
    return FoxESSTSeriesSensorDescription(
        key=key,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        live=False,
    )


# Most installations only use PV1 and PV2, so the PV3 and PV4 entities are
# disabled by default. That default only applies when an entity is first
# registered: entities that already exist keep their current state.
_UNUSED_BY_DEFAULT = {"entity_registry_enabled_default": False}

SENSOR_DESCRIPTIONS: tuple[FoxESSTSeriesSensorDescription, ...] = (
    _power("grid_power"),
    _power("gen_power"),
    _power("load_power"),
    *(
        description
        for phase in ("R", "S", "T")
        for description in (
            _voltage(f"grid_voltage_{phase}"),
            _current(f"grid_current_{phase}"),
            _frequency(f"grid_frequency_{phase}"),
            _power(f"grid_power_{phase}"),
        )
    ),
    *(
        description
        for string, defaults in (("PV1", {}), ("PV2", {}), ("PV3", _UNUSED_BY_DEFAULT), ("PV4", _UNUSED_BY_DEFAULT))
        for description in (
            _voltage(f"{string}_voltage", **defaults),
            _current(f"{string}_current", **defaults),
            _power(f"{string}_power", **defaults),
        )
    ),
    _temperature("boost_temperature"),
    _temperature("inverter_temperature"),
    _temperature("ambient_temperature"),
    _energy("todays_yield"),
    _energy("total_yield"),
)


async def async_setup_entry(
    hass,
    config_entry,
    async_add_entities,
):
    entry_id = config_entry.entry_id
    inverter_sensors = {
        description.key: FoxESSTSeriesSensorEntity(entry_id, description)
        for description in SENSOR_DESCRIPTIONS
    }
    live_sensors = [sensor for sensor in inverter_sensors.values() if sensor.entity_description.live]
    status_sensor = FoxESSTSeriesStatusSensorEntity(entry_id)
    fault_sensors = {
        fault_key: FoxESSTSeriesFaultSensorEntity(entry_id, fault_key)
        for fault_key in fault_keys
    }

    reader = hass.data[DOMAIN][entry_id]
    unavailable_when_asleep = config_entry.options.get(
        CONF_UNAVAILABLE_WHEN_ASLEEP, DEFAULT_UNAVAILABLE_WHEN_ASLEEP
    )

    def on_payload(parsed_payload):
        for (sensor_key, sensor) in inverter_sensors.items():
            sensor.received_message(parsed_payload[sensor_key])
        for (fault_key, sensor) in fault_sensors.items():
            sensor.received_message(parsed_payload[fault_key])
        has_fault = any(parsed_payload[fault_key] for fault_key in fault_keys)
        status_sensor.received_message(STATUS_ERROR if has_fault else STATUS_ONLINE)

    def on_lost():
        if unavailable_when_asleep:
            _LOGGER.debug("Marking %s live sensors unavailable after loss of data", len(live_sensors))
            for sensor in live_sensors:
                sensor.set_unavailable()
        else:
            _LOGGER.debug("Zeroing %s live sensors after loss of data", len(live_sensors))
            for sensor in live_sensors:
                sensor.received_message(0)
        status_sensor.received_message(STATUS_OFFLINE)

    reader.on_payload = on_payload
    reader.on_lost = on_lost

    entities = [*inverter_sensors.values(), status_sensor, *fault_sensors.values()]
    _LOGGER.debug("Adding %s FoxESS T Series sensors to Home Assistant", len(entities))
    async_add_entities(entities)


def sensor_unique_id(entry_id: str, sensor_key: str) -> str:
    """Unique ID of a sensor, scoped to its config entry."""
    return f"{entry_id}_{sensor_key}"


class FoxESSTSeriesSensorEntity(SensorEntity):
    """Representation of a FoxESS T Series sensor."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry_id: str, description: SensorEntityDescription) -> None:
        self.entity_description = description
        self._attr_unique_id = sensor_unique_id(entry_id, description.key)
        # Translation keys must be lower case; the payload keys are not.
        self._attr_translation_key = description.key.lower()
        self._attr_device_info = build_device_info(entry_id)
        self._attr_native_value = None

    def received_message(self, val) -> None:
        """Handle a new value. Called from the event loop."""
        _LOGGER.debug("Received %s state: %s", self.entity_description.key, val)
        self._attr_native_value = val
        self._attr_available = True
        if self.hass is not None:
            self.async_write_ha_state()

    def set_unavailable(self) -> None:
        """Mark the sensor unavailable until the next value. Called from the event loop."""
        self._attr_available = False
        if self.hass is not None:
            self.async_write_ha_state()


class FoxESSTSeriesStatusSensorEntity(FoxESSTSeriesSensorEntity):
    """Whether the inverter is sending data and whether it reports a fault.

    waiting: no frame received yet since the integration started.
    online: frames arrive and all fault words are zero.
    error: frames arrive and at least one fault word is non-zero.
    offline: no valid frame within the no-data timeout (the inverter sleeps at night).
    """

    def __init__(self, entry_id: str) -> None:
        super().__init__(
            entry_id,
            SensorEntityDescription(
                key="inverter_status",
                device_class=SensorDeviceClass.ENUM,
                options=[STATUS_WAITING, STATUS_ONLINE, STATUS_OFFLINE, STATUS_ERROR],
            ),
        )
        self._attr_native_value = STATUS_WAITING


class FoxESSTSeriesFaultSensorEntity(FoxESSTSeriesSensorEntity):
    """One of the inverter's eight raw fault words, for reporting fault codes."""

    def __init__(self, entry_id: str, fault_key: str) -> None:
        super().__init__(
            entry_id,
            SensorEntityDescription(
                key=fault_key,
                entity_category=EntityCategory.DIAGNOSTIC,
                entity_registry_enabled_default=False,
            ),
        )

    @property
    def extra_state_attributes(self):
        """The fault word as hexadecimal, which is how fault codes are usually written."""
        if self._attr_native_value is None:
            return None
        return {"hex": f"0x{self._attr_native_value:08X}"}

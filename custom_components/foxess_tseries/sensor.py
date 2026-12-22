"""FoxESS T Series sensor platform."""
import logging
from typing import Optional
from .const import CONF_UNAVAILABLE_WHEN_ASLEEP, DEFAULT_UNAVAILABLE_WHEN_ASLEEP, DOMAIN
from .helpers.inverter_payload import fault_keys
from homeassistant.const import EntityCategory
from homeassistant.components.sensor import (
    SensorEntity,
    SensorDeviceClass,
    SensorStateClass
)

_LOGGER = logging.getLogger(__name__)

async def async_setup_entry(
    hass,
    config_entry,
    async_add_entities,
):
    def make_sensor(id, unit, device_class=None, state_class=None):
        return FoxESSTSeriesSensorEntity(config_entry.entry_id, id, unit, device_class, state_class)

    inverter_sensors = {
        'grid_power': make_sensor('grid_power', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'gen_power': make_sensor('gen_power', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'load_power': make_sensor('load_power', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'grid_voltage_R': make_sensor('grid_voltage_R', 'V', SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT),
        'grid_current_R': make_sensor('grid_current_R', 'A', SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT),
        'grid_frequency_R': make_sensor('grid_frequency_R', 'Hz', SensorDeviceClass.FREQUENCY, SensorStateClass.MEASUREMENT),
        'grid_power_R': make_sensor('grid_power_R', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'grid_voltage_S': make_sensor('grid_voltage_S', 'V', SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT),
        'grid_current_S': make_sensor('grid_current_S', 'A', SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT),
        'grid_frequency_S': make_sensor('grid_frequency_S', 'Hz', SensorDeviceClass.FREQUENCY, SensorStateClass.MEASUREMENT),
        'grid_power_S': make_sensor('grid_power_S', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'grid_voltage_T': make_sensor('grid_voltage_T', 'V', SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT),
        'grid_current_T': make_sensor('grid_current_T', 'A', SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT),
        'grid_frequency_T': make_sensor('grid_frequency_T', 'Hz', SensorDeviceClass.FREQUENCY, SensorStateClass.MEASUREMENT),
        'grid_power_T': make_sensor('grid_power_T', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'PV1_voltage': make_sensor('PV1_voltage', 'V', SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT),
        'PV1_current': make_sensor('PV1_current', 'A', SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT),
        'PV1_power': make_sensor('PV1_power', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'PV2_voltage': make_sensor('PV2_voltage', 'V', SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT),
        'PV2_current': make_sensor('PV2_current', 'A', SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT),
        'PV2_power': make_sensor('PV2_power', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'PV3_voltage': make_sensor('PV3_voltage', 'V', SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT),
        'PV3_current': make_sensor('PV3_current', 'A', SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT),
        'PV3_power': make_sensor('PV3_power', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'PV4_voltage': make_sensor('PV4_voltage', 'V', SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT),
        'PV4_current': make_sensor('PV4_current', 'A', SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT),
        'PV4_power': make_sensor('PV4_power', 'W', SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
        'boost_temperature': make_sensor('boost_temperature', '°C', SensorDeviceClass.TEMPERATURE, SensorStateClass.MEASUREMENT),
        'inverter_temperature': make_sensor('inverter_temperature', '°C', SensorDeviceClass.TEMPERATURE, SensorStateClass.MEASUREMENT),
        'ambient_temperature': make_sensor('ambient_temperature', '°C', SensorDeviceClass.TEMPERATURE, SensorStateClass.MEASUREMENT),
        'todays_yield': make_sensor('todays_yield', 'kWh', SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING),
        'total_yield': make_sensor('total_yield', 'kWh', SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING)
    }

    sensors_to_zero_on_lost = [
        'grid_power',
        'gen_power',
        'load_power',
        'grid_voltage_R',
        'grid_current_R',
        'grid_frequency_R',
        'grid_power_R',
        'grid_voltage_S',
        'grid_current_S',
        'grid_frequency_S',
        'grid_power_S',
        'grid_voltage_T',
        'grid_current_T',
        'grid_frequency_T',
        'grid_power_T',
        'PV1_voltage',
        'PV1_current',
        'PV1_power',
        'PV2_voltage',
        'PV2_current',
        'PV2_power',
        'PV3_voltage',
        'PV3_current',
        'PV3_power',
        'PV4_voltage',
        'PV4_current',
        'PV4_power'
    ]

    status_sensor = FoxESSTSeriesStatusSensorEntity(config_entry.entry_id)
    fault_sensors = {
        fault_key: FoxESSTSeriesFaultSensorEntity(config_entry.entry_id, fault_key)
        for fault_key in fault_keys
    }

    reader = hass.data[DOMAIN][config_entry.entry_id]

    def on_payload(parsed_payload):
        for (sensor_key, sensor) in inverter_sensors.items():
            sensor.received_message(parsed_payload[sensor_key])
        for (fault_key, sensor) in fault_sensors.items():
            sensor.received_message(parsed_payload[fault_key])
        has_fault = any(parsed_payload[fault_key] for fault_key in fault_keys)
        status_sensor.set_status(STATUS_ERROR if has_fault else STATUS_ONLINE)

    unavailable_when_asleep = config_entry.options.get(
        CONF_UNAVAILABLE_WHEN_ASLEEP, DEFAULT_UNAVAILABLE_WHEN_ASLEEP
    )

    def on_lost():
        # Temperatures and yields are not in this list and keep their last value.
        if unavailable_when_asleep:
            _LOGGER.debug("Marking %s live sensors unavailable after loss of data", len(sensors_to_zero_on_lost))
            for sensor_key in sensors_to_zero_on_lost:
                inverter_sensors[sensor_key].set_unavailable()
        else:
            _LOGGER.debug("Zeroing %s live sensors after loss of data", len(sensors_to_zero_on_lost))
            for sensor_key in sensors_to_zero_on_lost:
                inverter_sensors[sensor_key].received_message(0)
        status_sensor.set_status(STATUS_OFFLINE)

    reader.on_payload = on_payload
    reader.on_lost = on_lost

    entities = [*inverter_sensors.values(), status_sensor, *fault_sensors.values()]
    _LOGGER.debug("Adding %s FoxESS T Series sensors to Home Assistant", len(entities))
    async_add_entities(entities, update_before_add=True)

def sensor_unique_id(entry_id: str, sensor_key: str) -> str:
    """Unique ID of a sensor, scoped to its config entry."""
    return f"{entry_id}_{sensor_key}"


class FoxESSTSeriesSensorEntity(SensorEntity):
    """Representation of a FoxESS T Series sensor."""

    def __init__(self, entry_id, id, unit, device_class = None, state_class = None):
        super().__init__()
        self.id = id
        self._attr_unique_id = sensor_unique_id(entry_id, id)
        self._name = ' '.join([part.title() for part in id.split('_')])
        self._state = None
        self._available = True
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class

    @property
    def name(self) -> str:
        """Return the name of the entity."""
        return self._name

    @property
    def state(self) -> Optional[str]:
        return self._state
    
    @property
    def available(self) -> bool:
        return self._available

    @property
    def should_poll(self):
        return False
    
    def update(self):
        return self._state
    
    def received_message(self, val):
        """Handle a new value. Called from the event loop."""
        _LOGGER.debug(f'Received {self.id} state: {str(val)}')
        self._state = str(val)
        self._available = True
        if self.hass is not None:
            self.async_write_ha_state()

    def set_unavailable(self):
        """Mark the sensor unavailable until the next value. Called from the event loop."""
        self._available = False
        if self.hass is not None:
            self.async_write_ha_state()


STATUS_WAITING = "waiting"
STATUS_ONLINE = "online"
STATUS_OFFLINE = "offline"
STATUS_ERROR = "error"


class FoxESSTSeriesStatusSensorEntity(SensorEntity):
    """Whether the inverter is sending data and whether it reports a fault.

    waiting: no frame received yet since the integration started.
    online: frames arrive and all fault words are zero.
    error: frames arrive and at least one fault word is non-zero.
    offline: no valid frame within the no-data timeout (the inverter sleeps at night).
    """

    _attr_should_poll = False
    _attr_name = "Inverter Status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [STATUS_WAITING, STATUS_ONLINE, STATUS_OFFLINE, STATUS_ERROR]
    _attr_translation_key = "inverter_status"

    def __init__(self, entry_id):
        super().__init__()
        self._attr_unique_id = sensor_unique_id(entry_id, "inverter_status")
        self._attr_native_value = STATUS_WAITING

    def set_status(self, status):
        """Handle a new status. Called from the event loop."""
        if status == self._attr_native_value:
            return
        _LOGGER.debug("Inverter status changed from %s to %s", self._attr_native_value, status)
        self._attr_native_value = status
        if self.hass is not None:
            self.async_write_ha_state()


class FoxESSTSeriesFaultSensorEntity(SensorEntity):
    """One of the inverter's eight raw fault words, for reporting fault codes."""

    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, entry_id, fault_key):
        super().__init__()
        self.id = fault_key
        self._attr_unique_id = sensor_unique_id(entry_id, fault_key)
        self._attr_name = ' '.join([part.title() for part in fault_key.split('_')])
        self._attr_native_value = None

    @property
    def extra_state_attributes(self):
        """The fault word as hexadecimal, which is how fault codes are usually written."""
        if self._attr_native_value is None:
            return None
        return {"hex": f"0x{self._attr_native_value:08X}"}

    def received_message(self, val):
        """Handle a new value. Called from the event loop."""
        self._attr_native_value = val
        if self.hass is not None:
            self.async_write_ha_state()

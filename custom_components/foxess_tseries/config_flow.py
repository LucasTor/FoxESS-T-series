"""Config flow for the FoxESS T Series integration."""
from __future__ import annotations

import logging
import socket
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SerialPortSelector,
)

from .const import (
    CONF_BAUDRATE,
    CONF_CONNECTION_TYPE,
    CONF_FUNCTION_CODE,
    CONF_IP_ADDRESS,
    CONF_MODBUS_TRANSPORT,
    CONF_PAYLOAD_VERSION,
    CONF_POLL_INTERVAL,
    CONF_PORT,
    CONF_REGISTER_COUNT,
    CONF_REGISTER_START,
    CONF_SERIAL_PORT,
    CONF_SLAVE_ID,
    CONNECTION_TYPE_MODBUS,
    CONNECTION_TYPE_SERIAL,
    CONNECTION_TYPE_TCP,
    DEFAULT_BAUDRATE,
    DEFAULT_FUNCTION_CODE,
    DEFAULT_IP_ADDRESS,
    DEFAULT_PAYLOAD_VERSION,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_REGISTER_COUNT,
    DEFAULT_REGISTER_START,
    DEFAULT_SLAVE_ID,
    DOMAIN,
)
from .helpers.modbus import READ_FUNCTION_CODES
from .reader import InverterReader

_LOGGER = logging.getLogger(__name__)

CONNECTION_TYPE_SCHEMA = vol.Schema({
    vol.Required(CONF_CONNECTION_TYPE, default=CONNECTION_TYPE_TCP): SelectSelector(
        SelectSelectorConfig(
            options=[CONNECTION_TYPE_TCP, CONNECTION_TYPE_SERIAL, CONNECTION_TYPE_MODBUS],
            translation_key="connection_type",
        )
    ),
})

# 0: older firmwares, 1: newer firmwares with 6 extra bytes after the header.
PAYLOAD_VERSION_VALIDATOR = vol.All(vol.Coerce(int), vol.Range(min=0, max=1))

TCP_SCHEMA = vol.Schema({
    vol.Required(CONF_IP_ADDRESS, default=DEFAULT_IP_ADDRESS): str,
    vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
    vol.Optional(CONF_PAYLOAD_VERSION, default=DEFAULT_PAYLOAD_VERSION): PAYLOAD_VERSION_VALIDATOR,
})

# The serial port selector lists local USB adapters and ESPHome serial proxies
# (https://esphome.io/components/serial_proxy/) side by side.
SERIAL_SCHEMA = vol.Schema({
    vol.Required(CONF_SERIAL_PORT): SerialPortSelector(),
    vol.Optional(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): vol.All(vol.Coerce(int), vol.Range(min=1)),
    vol.Optional(CONF_PAYLOAD_VERSION, default=DEFAULT_PAYLOAD_VERSION): PAYLOAD_VERSION_VALIDATOR,
})

# Experimental Modbus polling: first pick the transport, then its settings
# together with what to poll.
MODBUS_TRANSPORT_SCHEMA = vol.Schema({
    vol.Required(CONF_MODBUS_TRANSPORT, default=CONNECTION_TYPE_TCP): SelectSelector(
        SelectSelectorConfig(
            options=[CONNECTION_TYPE_TCP, CONNECTION_TYPE_SERIAL],
            translation_key="modbus_transport",
        )
    ),
})

MODBUS_POLL_FIELDS = {
    vol.Optional(CONF_SLAVE_ID, default=DEFAULT_SLAVE_ID): vol.All(vol.Coerce(int), vol.Range(min=1, max=247)),
    vol.Optional(CONF_FUNCTION_CODE, default=DEFAULT_FUNCTION_CODE): vol.All(
        vol.Coerce(int), vol.In(READ_FUNCTION_CODES)
    ),
    vol.Optional(CONF_REGISTER_START, default=DEFAULT_REGISTER_START): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=65535)
    ),
    vol.Optional(CONF_REGISTER_COUNT, default=DEFAULT_REGISTER_COUNT): vol.All(
        vol.Coerce(int), vol.Range(min=1, max=1000)
    ),
    vol.Optional(CONF_POLL_INTERVAL, default=DEFAULT_POLL_INTERVAL): vol.All(
        vol.Coerce(int), vol.Range(min=1, max=3600)
    ),
}

MODBUS_TCP_SCHEMA = vol.Schema({
    vol.Required(CONF_IP_ADDRESS, default=DEFAULT_IP_ADDRESS): str,
    vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
    **MODBUS_POLL_FIELDS,
})

MODBUS_SERIAL_SCHEMA = vol.Schema({
    vol.Required(CONF_SERIAL_PORT): SerialPortSelector(),
    vol.Optional(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): vol.All(vol.Coerce(int), vol.Range(min=1)),
    **MODBUS_POLL_FIELDS,
})


def register_range_is_valid(user_input: dict[str, Any]) -> bool:
    """The last register polled must still be a valid 16-bit address."""
    return user_input[CONF_REGISTER_START] + user_input[CONF_REGISTER_COUNT] <= 0x10000


def ping_server(server: str, port: int, timeout=3):
    """Check the inverter is reachable. Blocking, run in an executor."""
    try:
        s = socket.create_connection((server, port), timeout=timeout)
    except OSError as error:
        _LOGGER.debug("TCP check to %s:%s failed: %s", server, port, error)
        return False
    else:
        _LOGGER.debug("TCP check to %s:%s succeeded", server, port)
        s.close()
        return True


async def validate_serial_port(serial_port: str, baudrate: int) -> str | None:
    """Try opening the serial port. Returns an error key or None when it works."""
    _LOGGER.debug("Validating serial port %s at %s baud", serial_port, baudrate)
    reader = InverterReader(
        host=None,
        port=None,
        serial_port=serial_port,
        baudrate=baudrate,
        payload_version=DEFAULT_PAYLOAD_VERSION,
    )
    try:
        await reader.async_connect()
    except ConfigEntryNotReady as error:
        # Raised by the ESPHome serial proxy stub while ESPHome is still loading.
        _LOGGER.debug("Serial port %s belongs to an ESPHome device that is not ready: %s", serial_port, error)
        return "esphome_not_ready"
    except Exception as error:  # noqa: BLE001
        _LOGGER.debug("Unable to open serial port %s: %s: %s", serial_port, type(error).__name__, error, exc_info=True)
        return "cannot_connect"
    finally:
        await reader.async_disconnect()
    _LOGGER.debug("Serial port %s opened successfully", serial_port)
    return None


class CustomFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    # Version 2 scopes sensor unique IDs to the config entry (see async_migrate_entry).
    VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlowHandler()

    def _already_configured(self, *, serial_port: str | None = None, host: str | None = None, port: int | None = None) -> bool:
        """Return True when an entry already reads from the same connection.

        Two entries on one connection would both decode every frame, and only
        one of them can own the sensors.
        """
        for entry in self._async_current_entries(include_ignore=False):
            entry_serial = entry.data.get(CONF_SERIAL_PORT) or None
            if serial_port is not None:
                if entry_serial == serial_port:
                    return True
            elif entry_serial is None and (
                entry.data.get(CONF_IP_ADDRESS) == host and entry.data.get(CONF_PORT) == port
            ):
                return True
        return False

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is None:
            return self.async_show_form(step_id="user", data_schema=CONNECTION_TYPE_SCHEMA)

        _LOGGER.debug("Connection type selected: %s", user_input[CONF_CONNECTION_TYPE])
        if user_input[CONF_CONNECTION_TYPE] == CONNECTION_TYPE_SERIAL:
            return await self.async_step_serial()
        if user_input[CONF_CONNECTION_TYPE] == CONNECTION_TYPE_MODBUS:
            return await self.async_step_modbus()
        return await self.async_step_tcp()

    async def async_step_modbus(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Experimental Modbus polling: choose the transport."""
        if user_input is None:
            return self.async_show_form(step_id="modbus", data_schema=MODBUS_TRANSPORT_SCHEMA)

        _LOGGER.debug("Modbus transport selected: %s", user_input[CONF_MODBUS_TRANSPORT])
        if user_input[CONF_MODBUS_TRANSPORT] == CONNECTION_TYPE_SERIAL:
            return await self.async_step_modbus_serial()
        return await self.async_step_modbus_tcp()

    async def async_step_modbus_tcp(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            _LOGGER.debug("Modbus TCP step submitted: %s", user_input)
            if self._already_configured(host=user_input[CONF_IP_ADDRESS], port=user_input[CONF_PORT]):
                return self.async_abort(reason="already_configured")
            if not register_range_is_valid(user_input):
                errors["base"] = "invalid_register_range"
            elif await self.hass.async_add_executor_job(
                ping_server, user_input[CONF_IP_ADDRESS], user_input[CONF_PORT]
            ):
                return self.async_create_entry(
                    title="FoxESS T Series (Modbus polling)",
                    data={
                        CONF_CONNECTION_TYPE: CONNECTION_TYPE_MODBUS,
                        CONF_MODBUS_TRANSPORT: CONNECTION_TYPE_TCP,
                        **user_input,
                    },
                )
            else:
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="modbus_tcp",
            data_schema=self.add_suggested_values_to_schema(MODBUS_TCP_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_modbus_serial(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            _LOGGER.debug("Modbus serial step submitted: %s", user_input)
            if self._already_configured(serial_port=user_input[CONF_SERIAL_PORT]):
                return self.async_abort(reason="already_configured")
            if not register_range_is_valid(user_input):
                errors["base"] = "invalid_register_range"
            else:
                error = await validate_serial_port(user_input[CONF_SERIAL_PORT], user_input[CONF_BAUDRATE])
                if error is None:
                    return self.async_create_entry(
                        title="FoxESS T Series (Modbus polling)",
                        data={
                            CONF_CONNECTION_TYPE: CONNECTION_TYPE_MODBUS,
                            CONF_MODBUS_TRANSPORT: CONNECTION_TYPE_SERIAL,
                            **user_input,
                        },
                    )
                errors["base"] = error

        return self.async_show_form(
            step_id="modbus_serial",
            data_schema=self.add_suggested_values_to_schema(MODBUS_SERIAL_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_tcp(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            _LOGGER.debug("TCP step submitted: %s", user_input)
            if self._already_configured(host=user_input[CONF_IP_ADDRESS], port=user_input[CONF_PORT]):
                return self.async_abort(reason="already_configured")
            reachable = await self.hass.async_add_executor_job(
                ping_server, user_input[CONF_IP_ADDRESS], user_input[CONF_PORT]
            )
            if reachable:
                return self.async_create_entry(
                    title="FoxESS T Series",
                    data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP, **user_input},
                )
            errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="tcp",
            data_schema=self.add_suggested_values_to_schema(TCP_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_serial(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            _LOGGER.debug("Serial step submitted: %s", user_input)
            if self._already_configured(serial_port=user_input[CONF_SERIAL_PORT]):
                return self.async_abort(reason="already_configured")
            error = await validate_serial_port(user_input[CONF_SERIAL_PORT], user_input[CONF_BAUDRATE])
            if error is None:
                return self.async_create_entry(
                    title="FoxESS T Series",
                    data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL, **user_input},
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="serial",
            data_schema=self.add_suggested_values_to_schema(SERIAL_SCHEMA, user_input),
            errors=errors,
        )


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Change the payload version without removing the integration."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            _LOGGER.debug("Options submitted for entry %s: %s", self.config_entry.entry_id, user_input)
            return self.async_create_entry(data=user_input)

        current = self.config_entry.options.get(
            CONF_PAYLOAD_VERSION,
            self.config_entry.data.get(CONF_PAYLOAD_VERSION, DEFAULT_PAYLOAD_VERSION),
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_PAYLOAD_VERSION, default=int(current)): PAYLOAD_VERSION_VALIDATOR,
            }),
        )

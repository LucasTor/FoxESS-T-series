"""The Home Assistant device that groups the entities of one config entry."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

MANUFACTURER = "FoxESS"
DEVICE_NAME = "FoxESS T Series"


def device_identifier(entry_id: str) -> tuple[str, str]:
    """Identifier of the device of a config entry."""
    return (DOMAIN, entry_id)


def build_device_info(entry_id: str) -> DeviceInfo:
    """Device info shared by all entities of a config entry."""
    return DeviceInfo(
        identifiers={device_identifier(entry_id)},
        manufacturer=MANUFACTURER,
        name=DEVICE_NAME,
    )


def format_sw_version(attributes: dict[str, Any]) -> str | None:
    """Firmware versions from a device attribute frame as one line."""
    parts = [
        f"{label} {attributes[key]}"
        for label, key in (
            ("Master", "master_version"),
            ("Slave", "slave_version"),
            ("Manager", "manager_version"),
        )
        if attributes.get(key)
    ]
    return ", ".join(parts) or None


@callback
def async_update_device_from_attributes(
    hass: HomeAssistant, entry_id: str, attributes: dict[str, Any]
) -> None:
    """Fill in the model and firmware version reported by the inverter."""
    registry = dr.async_get(hass)
    identifier = device_identifier(entry_id)
    device = next(
        (
            candidate
            for candidate in dr.async_entries_for_config_entry(registry, entry_id)
            if identifier in candidate.identifiers
        ),
        None,
    )
    if device is None:
        _LOGGER.debug("No device registered yet for entry %s, ignoring %s", entry_id, attributes)
        return

    # Keep what is already known when a frame could not be decoded fully.
    model = attributes.get("model") or device.model
    sw_version = format_sw_version(attributes) or device.sw_version
    if model == device.model and sw_version == device.sw_version:
        return

    _LOGGER.info(
        "Inverter reports model %s, firmware %s (decoded device attributes: %s)",
        model, sw_version, attributes,
    )
    registry.async_update_device(device.id, model=model, sw_version=sw_version)

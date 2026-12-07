"""Support for Ecoforest sensors."""

from __future__ import annotations

import logging
from functools import cached_property

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ALIAS, Platform
from homeassistant.helpers.typing import StateType

from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import EcoforestCoordinator
from .entity import EcoforestEntity, EcoforestSensorEntityDescription
from .overrides.device import EcoGeoDevice
from .overrides.api import MAPPING
from .entity import SENSOR_TYPES

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Ecoforest sensor platform."""
    coordinator: EcoforestCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    device_alias = config_entry.data[CONF_ALIAS] if CONF_ALIAS in config_entry.data else None
    entities = [
        EcoforestSensor(coordinator, key, definition, device_alias) for key, definition in MAPPING.items() if definition["entity_type"] in SENSOR_TYPES.keys() and not definition.get("writable")
    ]
    for entity in entities:
        # read-only twins of the original numbers (setpoint ACS...): kept for compatibility, created disabled
        if entity._definition.get("is_number"):
            entity._attr_entity_registry_enabled_default = False

    async_add_entities(entities)


class EcoforestSensor(SensorEntity, EcoforestEntity):
    """Representation of an Ecoforest sensor."""

    _platform_domain = Platform.SENSOR
    entity_description: EcoforestSensorEntityDescription

    @property
    def native_value(self) -> StateType:
        """Return the state of the sensor."""
        if self.entity_description.value_fn is not None:
            return self.entity_description.value_fn(self.data)

        return self.data.state[self.entity_description.key]

    @property
    def extra_state_attributes(self) -> dict | None:
        """Monthly history (energy / PF sensors), None for the others."""
        return self.data.attributes.get(self.entity_description.key) or None

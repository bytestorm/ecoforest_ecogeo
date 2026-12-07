"""Binary sensor platform for Ecoforest (group outputs driven by the controller)."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ALIAS, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import EcoforestCoordinator
from .entity import EcoforestEntity
from .overrides.api import MAPPING


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Ecoforest binary sensor platform."""
    coordinator: EcoforestCoordinator = hass.data[DOMAIN][config_entry.entry_id]
    device_alias = config_entry.data[CONF_ALIAS] if CONF_ALIAS in config_entry.data else None
    async_add_entities(
        EcoforestBinarySensor(coordinator, key, definition, device_alias)
        for key, definition in MAPPING.items()
        if definition["entity_type"] == "binary"
    )


class EcoforestBinarySensor(EcoforestEntity, BinarySensorEntity):
    """An output of the heat pump (on while the controller drives it)."""

    _platform_domain = Platform.BINARY_SENSOR

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    @property
    def is_on(self) -> bool | None:
        return self.data.state.get(self.entity_description.key)

"""Time platform for Ecoforest (night band start / end)."""

from __future__ import annotations

import datetime

from homeassistant.components.time import TimeEntity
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
    """Set up Ecoforest time platform."""
    coordinator: EcoforestCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    device_alias = config_entry.data[CONF_ALIAS] if CONF_ALIAS in config_entry.data else None
    async_add_entities(
        EcoforestTimeEntity(coordinator, key, definition, device_alias)
        for key, definition in MAPPING.items()
        if definition["entity_type"] == "time"
    )


class EcoforestTimeEntity(EcoforestEntity, TimeEntity):
    """A time of day kept in two registers (hour, minute)."""

    _platform_domain = Platform.TIME

    @property
    def native_value(self) -> datetime.time | None:
        return self.data.state.get(self.entity_description.key)

    async def async_set_value(self, value: datetime.time) -> None:
        # the API re-reads the device after a write: show the new value at once
        self.coordinator.async_set_updated_data(await self.coordinator.api.set_time(self.entity_description.key, value.hour, value.minute))

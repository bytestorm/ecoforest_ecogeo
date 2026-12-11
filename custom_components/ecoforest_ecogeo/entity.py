"""Base Entity for Ecoforest."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass, SensorEntityDescription, SensorStateClass
from homeassistant.const import PERCENTAGE, REVOLUTIONS_PER_MINUTE, EntityCategory, Platform, UnitOfEnergy, UnitOfTemperature, UnitOfPower, UnitOfPressure, UnitOfTime
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription, generate_entity_id
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.typing import StateType
from homeassistant.util import slugify

from pyecoforest.exceptions import EcoforestError

from .const import DOMAIN, MANUFACTURER
from .coordinator import EcoforestCoordinator
from .overrides.api import RereadError
from .overrides.device import EcoGeoDevice

_LOGGER = logging.getLogger(__name__)


SENSOR_TYPES = {
    "temperature": {"class": SensorDeviceClass.TEMPERATURE, "unit": UnitOfTemperature.CELSIUS, "state_class": SensorStateClass.MEASUREMENT},
    "pressure": {"class": SensorDeviceClass.PRESSURE, "unit": UnitOfPressure.BAR, "state_class": SensorStateClass.MEASUREMENT},
    "power": {"class": SensorDeviceClass.POWER, "unit": UnitOfPower.WATT, "state_class": SensorStateClass.MEASUREMENT},
    "energy": {"class": SensorDeviceClass.ENERGY, "unit": UnitOfEnergy.KILO_WATT_HOUR},
    "energy_total": {"class": SensorDeviceClass.ENERGY, "unit": UnitOfEnergy.KILO_WATT_HOUR, "state_class": SensorStateClass.TOTAL_INCREASING},
    "kelvin": {"class": SensorDeviceClass.TEMPERATURE_DELTA, "unit": UnitOfTemperature.KELVIN, "state_class": SensorStateClass.MEASUREMENT},
    "power_kw": {"class": SensorDeviceClass.POWER, "unit": UnitOfPower.KILO_WATT, "state_class": SensorStateClass.MEASUREMENT},
    "percentage": {"unit": PERCENTAGE, "state_class": SensorStateClass.MEASUREMENT},
    "rpm": {"unit": REVOLUTIONS_PER_MINUTE, "state_class": SensorStateClass.MEASUREMENT},
    "counter": {"state_class": SensorStateClass.TOTAL_INCREASING},
    "minutes": {"class": SensorDeviceClass.DURATION, "unit": UnitOfTime.MINUTES, "state_class": SensorStateClass.MEASUREMENT},
    "seconds": {"class": SensorDeviceClass.DURATION, "unit": UnitOfTime.SECONDS, "state_class": SensorStateClass.MEASUREMENT},
    "hours": {"class": SensorDeviceClass.DURATION, "unit": UnitOfTime.HOURS},
    "hours_total": {"class": SensorDeviceClass.DURATION, "unit": UnitOfTime.HOURS, "state_class": SensorStateClass.TOTAL_INCREASING},
    "raw": {},
    "text": {},
    "measurement": {"state_class": SensorStateClass.MEASUREMENT},
    "enum": {"class": SensorDeviceClass.ENUM}
}


@dataclass(frozen=True, kw_only=True)
class EcoforestSensorEntityDescription(SensorEntityDescription):
    """Describes Ecoforest sensor entity."""

    value_fn: Callable[[EcoGeoDevice], StateType] | None = None

class EcoforestEntity(CoordinatorEntity[EcoforestCoordinator]):
    """Common Ecoforest entity using CoordinatorEntity."""

    _attr_has_entity_name = True

    # Each platform class sets its own domain, so that the entity ID gets the right prefix.
    _platform_domain: Platform

    def __init__(
        self,
        coordinator: EcoforestCoordinator,
        key: str,
        definition: dict[str, str],
        device_alias: str
    ) -> None:
        """Initialize device information."""

        if definition["entity_type"] == "text" and "options" in definition:
            self.entity_description = EcoforestSensorEntityDescription(
                key=key,
                translation_key=key,
                device_class=SensorDeviceClass.ENUM,
                options=list(definition["options"].values()),
            )
        elif definition["entity_type"] in SENSOR_TYPES.keys():
            self.entity_description = EcoforestSensorEntityDescription(
                key=key,
                translation_key=key,
                native_unit_of_measurement = SENSOR_TYPES[definition["entity_type"]]["unit"] if "unit" in SENSOR_TYPES[definition["entity_type"]].keys() else None,
                device_class = SENSOR_TYPES[definition["entity_type"]]["class"] if "class" in SENSOR_TYPES[definition["entity_type"]].keys() else None,
                state_class=SENSOR_TYPES[definition["entity_type"]]["state_class"] if "state_class" in SENSOR_TYPES[definition["entity_type"]].keys() else None
            )
        else:
            self.entity_description = EcoforestSensorEntityDescription(
                key=key,
                translation_key=key
            )

        self._definition = definition
        self._attr_entity_registry_enabled_default = definition.get("enabled_default", True)
        # "category": "config" forces the configuration section, "primary" keeps a writable entity on the
        # main card (e.g. the heat pump on/off); otherwise writable non-switch entities are configuration
        category = definition.get("category")
        if definition.get("diagnostic"):
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        elif self._platform_domain != Platform.SENSOR and (category == "config" or (
            category is None and definition.get("writable") and definition["entity_type"] != "switch"
        )):  # a sensor cannot be a configuration entity (read-only twins of the DHW numbers)
            self._attr_entity_category = EntityCategory.CONFIG

        device_id = coordinator.data.model_name if device_alias is None else device_alias
        device_name = MANUFACTURER if device_alias is None else device_alias

        id = f"{device_id}_{key}".lower()
        self._attr_unique_id = id
        # Keep the entity ID as <domain>.<model or alias>_<key>.
        # Without it, Home Assistant makes the ID from the device name and the translated name.
        self.entity_id = f"{self._platform_domain}.{slugify(id)}"

        super().__init__(coordinator)


        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device_name,
            model=coordinator.data.model_name,
            manufacturer=MANUFACTURER,
        )

    @property
    def data(self) -> EcoGeoDevice:
        """Return ecoforest data."""
        assert self.coordinator.data
        return self.coordinator.data

    @property
    def available(self) -> bool:
        """Unavailable while the registers of this entity cannot be read (optional blocks)."""
        return super().available and self.entity_description.key not in self.data.unavailable

    async def _async_write(self, write: Callable[..., Awaitable[EcoGeoDevice]], *args) -> None:
        """Write through the API, which re-reads the device: show the new value at once."""
        try:
            device = await write(self.entity_description.key, *args)
        except RereadError as err:
            # the value was written: only the re-read failed, the next poll will show it
            _LOGGER.debug("%s: %s", self.entity_id, err)
            await self.coordinator.async_request_refresh()
            return
        except ValueError as err:  # out of range, read-only, option that can only be read
            raise ServiceValidationError(str(err)) from err
        except EcoforestError as err:
            raise HomeAssistantError(f"Write to the heat pump failed: {err}") from err
        self.coordinator.async_set_updated_data(device)

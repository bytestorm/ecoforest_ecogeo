import asyncio
import glob
import json
import logging
import os

import voluptuous as vol
from homeassistant.util import dt as dt_util

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.const import CONF_ALIAS, CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.exceptions import ConfigEntryNotReady
from pyecoforest.exceptions import EcoforestAuthenticationRequired, EcoforestConnectionError

from .const import DOMAIN
from .coordinator import EcoforestCoordinator
from homeassistant.helpers import entity_registry as er

from .overrides.api import (
    DEFAULTS_VERSION, EcoGeoApi, is_stale_registry_entry, key_of_unique_id, keys_to_disable_on_upgrade,
)

PLATFORMS = [Platform.SENSOR, Platform.SWITCH, Platform.NUMBER, Platform.BUTTON, Platform.SELECT, Platform.TIME]


_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Ecoforest from a config entry."""

    api = EcoGeoApi(entry.data[CONF_HOST], entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])

    try:
        device = await api.get()
        _LOGGER.debug("Ecoforest: %s", device)
    except EcoforestAuthenticationRequired:
        _LOGGER.error("Authentication on device")
        return False
    except EcoforestConnectionError as err:
        _LOGGER.error("Error communicating with device")
        raise ConfigEntryNotReady from err

    coordinator = EcoforestCoordinator(hass, entry, api)

    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    device_id = entry.data.get(CONF_ALIAS) or device.model_name
    _remove_stale_entities(hass, entry, device_id)
    if (stored_version := entry.data.get("defaults_version", 0)) < DEFAULTS_VERSION:
        _disable_new_defaults(hass, entry, device_id, stored_version)
        # before the update listener is added: this data change must not reload the entry
        hass.config_entries.async_update_entry(entry, data={**entry.data, "defaults_version": DEFAULTS_VERSION})
    _register_services(hass)
    entry.async_on_unload(entry.add_update_listener(_reload_on_options))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def _reload_on_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


MAX_DUMP_FILES = 100
DUMP_FOLDER = "ecoforest_dumps"


def _write_and_prune(dump_dir: str, path: str, content: str) -> None:
    os.makedirs(dump_dir, exist_ok=True)
    with open(path, "w") as handle:
        handle.write(content)
    files = sorted(glob.glob(os.path.join(dump_dir, "ecoforest_dump_*.json")))
    for old in files[:-MAX_DUMP_FILES]:
        os.remove(old)


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "dump_registers"):
        return

    dump_lock = asyncio.Lock()

    async def dump_registers(call: ServiceCall) -> dict:
        """Read-only scan of the heat pump registers, written to /config/ecoforest_dumps/ecoforest_dump_<date>.json."""
        if dump_lock.locked():
            _LOGGER.info("A register dump is already running, skipping this one")
            return {"skipped": True}
        async with dump_lock:
            now = dt_util.now()
            out = {"time": now.isoformat(), "note": call.data.get("note", ""), "devices": {}}
            for coordinator in hass.data.get(DOMAIN, {}).values():
                device = await coordinator.api.dump()
                # what the integration itself shows at that moment: rpm, powers, temperatures, state...
                device["entities"] = dict(coordinator.data.state or {})
                out["devices"][coordinator.data.model_name] = device
        dump_dir = hass.config.path(DUMP_FOLDER)
        path = os.path.join(dump_dir, f"ecoforest_dump_{now:%Y%m%d_%H%M%S}.json")
        await hass.async_add_executor_job(_write_and_prune, dump_dir, path, json.dumps(out, indent=1, default=str))
        _LOGGER.info("Register dump written to %s", path)
        return {
            "file": path,
            "devices": {
                # G1: coils and registers; G2 (EGW24): pages and probes
                k: {name: len(v[name]) for name in ("coils", "registers", "pages", "probes") if name in v}
                | {"errors": v["errors"]}
                for k, v in out["devices"].items()
            },
        }

    hass.services.async_register(
        DOMAIN,
        "dump_registers",
        dump_registers,
        schema=vol.Schema({vol.Optional("note", default=""): str}),
        supports_response=SupportsResponse.OPTIONAL,
    )


def _disable_new_defaults(hass: HomeAssistant, entry: ConfigEntry, device_id: str, stored_version: int) -> None:
    """Once per DEFAULTS_VERSION: disable entities that became disabled by default after `stored_version`
    (HA applies the default only when an entity is first created, so upgraded installs would keep them
    enabled). Entities disabled in earlier versions are left alone: a user may have re-enabled them."""
    registry = er.async_get(hass)
    targets = keys_to_disable_on_upgrade(stored_version)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        key = key_of_unique_id(entity.unique_id, device_id)
        if (entity.domain, key) in targets and entity.disabled_by is None:
            _LOGGER.info("Disabling %s (now disabled by default)", entity.entity_id)
            registry.async_update_entity(entity.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)


def _remove_stale_entities(hass: HomeAssistant, entry: ConfigEntry, device_id: str) -> None:
    """Drop registry entries that no code creates any more (e.g. nameless sensor twins of numbers)."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if is_stale_registry_entry(entity.domain, entity.unique_id, device_id):
            _LOGGER.info("Removing stale entity %s", entity.entity_id)
            registry.async_remove(entity.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, "dump_registers")

    return unload_ok

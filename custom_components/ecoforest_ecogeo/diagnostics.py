"""Diagnostics download: request and failure counters per block (#34), with host and credentials redacted."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import EcoforestCoordinator
from .overrides.api import MAX_OPTIONAL_FAILURES, MAX_STALE_POLLS, REQUESTS
from .overrides.registers import OPTIONAL_REQUESTS
from .overrides.stats import block_name

TO_REDACT = {CONF_HOST, CONF_USERNAME, CONF_PASSWORD}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Return the diagnostics of a config entry."""
    coordinator: EcoforestCoordinator = hass.data[DOMAIN][entry.entry_id]
    api = coordinator.api
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "model": coordinator.data.model_name if coordinator.data else None,
        "protocol": api.protocol,  # g1: older gateways, g2: Easynet G2 (EGW24 firmware)
        # G2 only: failures in a row per page (P2148...)
        "pages_failing_in_a_row": {f"P{op}": count for op, count in api._page_failures.items() if count},
        "pages_stale_in_a_row": {f"P{op}": count for op, count in api._page_stale.items() if count},
        "poll": {
            "update_interval": coordinator.update_interval.total_seconds() if coordinator.update_interval else None,
            "slow_every": api.slow_every,
            "cycle": api._cycle,
            "last_update_success": coordinator.last_update_success,
        },
        "stats": api.stats.as_dict(),
        # current state of the failure handling: optional blocks failing in a row (given up at
        # MAX_OPTIONAL_FAILURES), required blocks kept on their last values (error after MAX_STALE_POLLS)
        "optional_failures_in_a_row": {
            block_name(dt, address, _length(dt, address)): count
            for (dt, address), count in api._failures.items() if count
        },
        "required_stale_in_a_row": {
            block_name(dt, address, _length(dt, address)): count
            for (dt, address), count in api._stale.items() if count
        },
        "limits": {"max_optional_failures": MAX_OPTIONAL_FAILURES, "max_stale_polls": MAX_STALE_POLLS},
        "enabled_keys": sorted(api.wanted) if api.wanted is not None else None,
    }


def _length(dt: int, address: int) -> int:
    for request in REQUESTS[dt] + OPTIONAL_REQUESTS[dt]:
        if request["address"] == address:
            return request["length"]
    return 0

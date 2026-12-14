import asyncio, re, string, logging
from dataclasses import dataclass

import httpx
from pyecoforest.api import EcoforestApi
from pyecoforest.const import URL_CGI

from pyecoforest.exceptions import EcoforestAuthenticationRequired, EcoforestConnectionError, EcoforestError

from .device import EcoGeoDevice
from .api_types import DataTypes, Operations
from .registers import (
    EXTRA_MAPPING,
    OPTIONAL_REQUESTS,
    SLOW_EVERY,
    addresses_of,
)
from .stats import PollStats, block_name
from . import g2
from .g2 import G2_ONLY_MAPPING, G2_SOURCES, G2ReplyError, Page


class NotWritableError(ValueError):
    """The entity is read only (a ValueError: Home Assistant shows it as an invalid action)."""


class RereadError(EcoforestError):
    """The write went through, but the device could not be read back right after it."""

_LOGGER = logging.getLogger(__name__)
_HEX = re.compile(r"[0-9a-fA-F]{1,4}")
_G2_HEADER = re.compile(r"error_\d+")  # G2 replies to op 2001 with error_2001=..., G1 with error_geo_get_bit=...

PROTOCOL_G1 = "g1"  # older gateways: generic reads of Modbus addresses (op 2001 / 2002)
PROTOCOL_G2 = "g2"  # Easynet G2 (EGW24 firmware): page reads (op 2148...), see g2.py

MODEL_ADDRESS = 5323
MODEL_LENGTH = 6
MAX_OPTIONAL_FAILURES = 3  # after this many failed polls in a row an optional block's values are dropped

# ranges scanned by the dump_registers service (read only)
DUMP_RANGES = {
    DataTypes.Coil: [(1, 300)],
    DataTypes.Register: [(1, 300), (2000, 40), (5000, 330), (7000, 10)],
}
RETRY_PAUSE = 0.3
RETRIES = 3  # -4 / -5 = gateway busy: wait a bit longer at every attempt
MAX_STALE_POLLS = 3  # a required block may fail this many polls in a row: last values are kept
# the gateway sometimes answers a register block with all zeros (seen as a 0 °C DHW spike): for the required
# blocks (probes, setpoints: never all zero for real) all zeros after a reading with real values is treated like
# a "busy" answer
ZERO_BLOCK_MIN_LENGTH = 8

OP_TYPE_GET_SWITCH = 2001
OP_TYPE_SET_SWITCH = 2011
OP_TYPE_GET_REGISTER = 2002
OP_TYPE_SET_REGISTER = 2012

REQUESTS = {
    DataTypes.Coil : [
        {"address": 1, "length": 41},
        {"address": 57, "length": 27},
        {"address": 105, "length": 3},
        {"address": 212, "length": 15},
    ],

    DataTypes.Register: [
        {"address": 1, "length": 31},
        {"address": 59, "length": 1},
        {"address": 194, "length": 8},
        {"address": 5066, "length": 18},
        {"address": 5185, "length": 1},

        {"address": MODEL_ADDRESS, "length": MODEL_LENGTH, "op": OP_TYPE_GET_REGISTER},
    ]
}

MAPPING = {
    "t_heating": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 200,
        "entity_type": "temperature"
    },
    "t_cooling": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 201,
        "entity_type": "temperature"
    },
    "t_dhw": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 8,
        "entity_type": "temperature"
    },
    "t_dg1_h": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 3,
        "entity_type": "temperature"
    },
    "t_dg1_c": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 197,
        "entity_type": "temperature"
    },
    "t_sg2": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 194,
        "entity_type": "temperature"
    },
    "t_sg3": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 195,
        "entity_type": "temperature",
        "enabled_default": False,  # SG3/SG4 not present on most installations
    },
    "t_sg4": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 196,
        "entity_type": "temperature",
        "enabled_default": False,  # SG3/SG4 not present on most installations
    },
    "t_outdoor": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 11,
        "entity_type": "temperature"
    },
    "power_heating": {
        "data_type": DataTypes.Register,
        "type": "int",
        "address": 5083,
        "entity_type": "power"
    },
    "power_cooling": {
        "data_type": DataTypes.Register,
        "type": "int",
        "address": 5185,
        "entity_type": "power"
    },
    "power_electric": {
        "data_type": DataTypes.Register,
        "type": "int",
        "address": 5082,
        "entity_type": "power"
    },
    "power_output": {
        "data_type": DataTypes.Register,
        "type": "custom",
        "entity_type": "power",
        "reads": (DataTypes.Coil, (127, 128)),
        "value_fn": lambda data, raw: _useful_power(data, raw)
    },
    "t_brine_in": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 2,
        "entity_type": "temperature"
    },
    "t_brine_out": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 1,
        "entity_type": "temperature"
    },
    "p_brine": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 13,
        "entity_type": "pressure"
    },
    "p_output": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 14,
        "entity_type": "pressure"
    },
    "cop": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 30,
        "entity_type": "measurement"
    },
    "pf": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 31,
        "entity_type": "measurement"
    },
    "switch_heating": {
        "data_type": DataTypes.Coil,
        "type": "boolean",
        "address": 105,
        "entity_type": "switch"
    },
    "switch_cooling": {
        "data_type": DataTypes.Coil,
        "type": "boolean",
        "address": 107,
        "entity_type": "switch"
    },
    "switch_dhw": {
        "data_type": DataTypes.Coil,
        "type": "boolean",
        "address": 106,
        "entity_type": "switch"
    },
    "switch_dg1_output": {
        "data_type": DataTypes.Coil,
        "type": "boolean",
        "address": 60,
        "entity_type": "switch"
    },
    "switch_sg2_output": {
        "data_type": DataTypes.Coil,
        "type": "boolean",
        "address": 57,
        "entity_type": "switch"
    },
    "switch_pool_output": {
        "data_type": DataTypes.Coil,
        "type": "boolean",
        "address": 65,
        "entity_type": "switch",
        "enabled_default": False,  # pool: not present on most installations
    },
    "switch_pool_device_output": {
        "data_type": DataTypes.Coil,
        "type": "boolean",
        "address": 61,
        "entity_type": "switch"
    },
    "button_reset_alarms": {
        "data_type": DataTypes.Coil,
        "type": "boolean",
        "address": 83,
        "entity_type": "button"
    },
    "number_dhw_setpoint": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 17,
        "entity_type": "temperature",
        "is_number": True,
        "min": 0,
        "max": 65,
        "step": 0.1,
        "category": "config"
    },
    "number_dhw_dt_start": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 15,
        "entity_type": "temperature",
        "is_number": True,
        "min": 2,
        "max": 25,
        "step": 0.1,
        "category": "config"
    },
    "number_dhw_htr_set": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 59,
        "entity_type": "temperature",
        "is_number": True,
        "min": 0,
        "max": 70,
        "step": 0.1,
        "category": "config"
    },
    "alarm": {
        "data_type": DataTypes.Coil,
        "type": "custom",
        "entity_type": "enum",
        "value_fn": lambda data, raw_data: EcoGeoApi.get_alarm(raw_data)
    }
}

MAPPING.update(EXTRA_MAPPING)
MAPPING.update(G2_ONLY_MAPPING)

# entities of each kind of gateway: G1 creates everything but the G2-only keys; G2 creates the keys it has a source
# for (with the G2 limits and write addresses) and the diagnostic counters
G1_MAPPING = {key: d for key, d in MAPPING.items() if not d.get("g2_only")}
G2_MAPPING = {
    **{key: {**MAPPING[key], **src["meta"], "g2_write": src.get("write")} for key, src in G2_SOURCES.items()},
    **{key: d for key, d in MAPPING.items() if "stat" in d},
}


def _useful_power(data, raw):
    """Thermal power delivered to the building.

    Base value: condensation capacity in winter/unknown, evaporation capacity in summer. With HTR heat
    recovery the unit also delivers the recovered heat (DHW) or both cooling and heating at once; the
    manufacturer's PF is "thermal power delivered / electric power" and includes it, so when PF x electric
    power clearly exceeds the base value (3 %, PF has 0.1 resolution) that is used instead.
    """
    base = data["power_cooling"] if _season_of(raw) == "summer" else data["power_heating"]
    pf, p_el = data.get("pf"), data.get("power_electric")
    if pf and p_el:
        total = round(pf * p_el)
        if total > base * 1.03:
            return total
    return base


def _season_of(raw) -> str | None:
    coils = raw[DataTypes.Coil]
    if coils.get(127) == "1":
        return "summer"
    if coils.get(128) == "1":
        return "winter"
    return None


def key_of_unique_id(unique_id: str, device_id: str | None = None) -> str | None:
    """Entity unique ids are '<device>_<key>'.

    With the device id the key is what follows it; without it (or for ids of another device) the longest key
    the id ends with wins (select_hp_state rather than a shorter key it ends with).
    """
    prefix = f"{device_id}_".lower() if device_id else None
    if prefix and unique_id.startswith(prefix):
        key = unique_id[len(prefix):]
        return key if key in MAPPING else None
    best = None
    for key in MAPPING:
        if unique_id.endswith(f"_{key}") and (best is None or len(key) > len(best)):
            best = key
    return best


def _domains_of(definition: dict) -> set[str]:
    """Home Assistant domains in which the integration creates an entity for this definition."""
    if definition.get("is_number"):
        # the three original numbers keep a read-only sensor twin (historical behaviour)
        return {"number"} if definition.get("writable") else {"number", "sensor"}
    kind = definition["entity_type"]
    return {kind} if kind in ("select", "switch", "button", "time") else {"sensor"}


def is_stale_registry_entry(domain: str, unique_id: str, device_id: str | None = None) -> bool:
    """Registry leftovers of earlier builds (unknown or removed keys, nameless sensor twins, wrong domain)."""
    key = key_of_unique_id(unique_id, device_id)
    return key is None or domain not in _domains_of(MAPPING[key])


# Entities that became "disabled by default" after an install was created are disabled once on upgrade.
# Version 4: pool, SG3/SG4, legionella day switches, scroll/air unit temperatures, unused regulations, read-only
# twins of the original numbers (no "disabled_since" in MAPPING). Version 5: device clock (#35).
# When an entity becomes disabled by default, bump DEFAULTS_VERSION and set "disabled_since" to the new value
# in its MAPPING entry: only entities newer than the stored version are disabled, so what a user re-enabled
# after an earlier upgrade stays enabled.
DEFAULTS_VERSION = 5
_LEGACY_DISABLED_SINCE = 4


def keys_to_disable_on_upgrade(since_version: int = 0) -> set[tuple[str, str]]:
    """(domain, key) of the entities an install at defaults version `since_version` should disable once."""
    out = set()
    for key, definition in MAPPING.items():
        if definition.get("disabled_since", _LEGACY_DISABLED_SINCE) <= since_version:
            continue
        domains = _domains_of(definition)
        if not definition.get("enabled_default", True):
            out.update((d, key) for d in domains)
        elif definition.get("is_number") and "sensor" in domains:
            out.add(("sensor", key))  # read-only twin of an original number
    return out


def g2_page_name(op: int) -> str:
    """P2148 for page 2148 (diagnostics, next to the G1 block names R5058/8 and C50/4)."""
    return f"P{op}"


class EcoGeoApi(EcoforestApi):
    def __init__(
        self,
        host: str,
        user: str,
        password: str
    ) -> None:
        super().__init__(host, httpx.BasicAuth(user, password))
        self._state = {DataTypes.Coil: {}, DataTypes.Register: {}}
        self._cycle = 0
        self._failures: dict[tuple[int, int], int] = {}
        self._stale: dict[tuple[int, int], int] = {}
        # keys of the entities that are enabled (set by the coordinator); None = read everything
        self.wanted: set[str] | None = None
        self.slow_every = SLOW_EVERY
        self._lock = asyncio.Lock()  # never two requests at the same time to the (fragile) gateway
        # a whole poll, or a write and its re-read, at a time: a poll that started before a write cannot
        # finish after it and show the old value again
        self._poll_lock = asyncio.Lock()
        self._written: set[tuple[int, int]] = set()  # (data type, address) written since the last read
        self.stats = PollStats()  # requests and failures, for the diagnostic entities (#34)
        self.protocol: str | None = None  # PROTOCOL_G1 / PROTOCOL_G2, found by the first poll
        # G2: last pages read, failures in a row per page (optional / required), pages to re-read after a write
        self._pages: dict[int, Page] = {}
        self._page_failures: dict[int, int] = {}
        self._page_stale: dict[int, int] = {}
        self._pages_written: set[int] = set()

    def mapping(self) -> dict[str, dict]:
        """Entity definitions of this gateway (G1 until the first poll found a G2 gateway)."""
        return G2_MAPPING if self.protocol == PROTOCOL_G2 else G1_MAPPING

    async def _request(self, data=None):
        async with self._lock:
            try:
                return await super()._request(data)
            except AttributeError as err:
                # pyecoforest 0.4.0 reads error.response for every httpx.HTTPError, and a ConnectError (gateway
                # unreachable) has none (pjanuario/pyecoforest#16): raise the error it meant to raise (#40)
                if isinstance(err.__context__, httpx.HTTPError) and not isinstance(
                    err.__context__, httpx.HTTPStatusError
                ):
                    raise EcoforestConnectionError(
                        "Error occurred while communicating with device."
                    ) from err.__context__
                raise

    def _block_wanted(self, dt: int, request: dict) -> bool:
        if self.wanted is None:
            return True
        span = set(range(request["address"], request["address"] + request["length"]))
        for key in self.wanted:
            for needs_dt, needs in addresses_of(MAPPING.get(key, {})):
                if needs_dt == dt and needs & span:
                    return True
        return False

    def _check_zero_block(self, dt: int, address: int, length: int, values: dict[int, str]) -> None:
        """Raise if a long register block comes back all zeros while the last reading had real values."""
        if dt != DataTypes.Register or length < ZERO_BLOCK_MIN_LENGTH:
            return
        if any(int(v, 16) for v in values.values()):
            return
        previous = [self._state[dt].get(a) for a in range(address, address + length)]
        if any(p is not None and int(p, 16) for p in previous):
            raise EcoforestError(f"block {address}/{length} read as all zeros, ignored")

    async def get(self) -> EcoGeoDevice:
        async with self._poll_lock:
            self.stats.poll_started()
            try:
                return await self._get(poll=True)
            except EcoforestError:
                self.stats.poll_failed()
                raise

    async def _get(self, poll: bool = False) -> EcoGeoDevice:
        """Read the device. `poll`: a scheduled poll (not the re-read after a write).

        Until a poll succeeds the kind of gateway is not known: the G1 read is tried, and a G2 reply to its first
        request (header error_2001=... instead of error_geo_get_bit=...) switches to the G2 pages for good.
        """
        if self.protocol == PROTOCOL_G2:
            return await self._get_g2(poll)
        try:
            device = await self._get_g1(poll)
        except G2ReplyError:
            _LOGGER.info("Easynet G2 gateway (EGW24 firmware) found: reading its pages")
            self.protocol = PROTOCOL_G2
            return await self._get_g2(poll)
        self.protocol = PROTOCOL_G1
        return device

    async def _get_g1(self, poll: bool = False) -> EcoGeoDevice:
        """Read the G1 blocks and build the device."""
        state = self._state

        # required blocks: an isolated failure (gateway busy) keeps the last values,
        # only MAX_STALE_POLLS failures in a row (or no previous values) are an error
        for dt in [DataTypes.Coil, DataTypes.Register]:
            for request in REQUESTS[dt]:
                key = (dt, request["address"])
                block = self.stats.block(dt, request["address"], request["length"])
                try:
                    values = await self._load_data(request["address"], request["length"], Operations.Get[dt], block)
                    self._check_zero_block(dt, request["address"], request["length"], values)
                    state[dt].update(values)
                    block.ok()
                    self._stale[key] = 0
                    self._written.difference_update(
                        (dt, a) for a in range(request["address"], request["address"] + request["length"]))
                except EcoforestConnectionError as err:
                    block.failed(err)  # gateway unreachable: counted, then the poll fails (#40)
                    raise
                except EcoforestError as err:
                    block.failed(err)
                    span = range(request["address"], request["address"] + request["length"])
                    self._stale[key] = self._stale.get(key, 0) + 1
                    if self._stale[key] > MAX_STALE_POLLS or not all(a in state[dt] for a in span):
                        raise
                    _LOGGER.debug(
                        "block %s/%s/%s not read (%s), keeping last values (%s/%s)",
                        dt, request["address"], request["length"], err, self._stale[key], MAX_STALE_POLLS,
                    )

        # optional blocks: only if an enabled entity needs them; tolerated on failure;
        # "slow" ones are refreshed every SLOW_EVERY polls. A block that failed MAX_OPTIONAL_FAILURES polls in a
        # row loses its values (its entities go unavailable) and is tried again only with the slow blocks
        # (older firmware may not have it at all), until it can be read again.
        refresh_slow = self._cycle % self.slow_every == 0
        self._cycle += 1
        for dt in [DataTypes.Coil, DataTypes.Register]:
            for request in OPTIONAL_REQUESTS[dt]:
                key = (dt, request["address"])
                span = range(request["address"], request["address"] + request["length"])
                just_written = any((dt, a) in self._written for a in span)
                if self._failures.get(key, 0) >= MAX_OPTIONAL_FAILURES and not refresh_slow and not just_written:
                    continue
                if request["group"] == "slow" and not refresh_slow and key in self._failures and not just_written:
                    continue
                if not self._block_wanted(dt, request):
                    continue
                block = self.stats.block(dt, request["address"], request["length"])
                try:
                    # zero-block check only where asked: BMS state/demands/setpoints, pumps... do go back to
                    # all zeros for real, e.g. 5220-5227 after "keyboard" is written
                    values = await self._load_data(request["address"], request["length"], Operations.Get[dt], block)
                    if request.get("zero_check"):
                        self._check_zero_block(dt, request["address"], request["length"], values)
                    state[dt].update(values)
                    block.ok()
                    self._failures[key] = 0
                    self._written.difference_update((dt, a) for a in span)
                except Exception as err:
                    block.failed(err)
                    self._failures[key] = self._failures.get(key, 0) + 1
                    _LOGGER.debug(
                        "optional block %s/%s/%s not readable (%s), attempt %s/%s",
                        dt, request["address"], request["length"], err,
                        self._failures[key], MAX_OPTIONAL_FAILURES,
                    )
                    if self._failures[key] == MAX_OPTIONAL_FAILURES:
                        block.given_up += 1
                    if self._failures[key] >= MAX_OPTIONAL_FAILURES:
                        # the last values are no longer current: drop them instead of showing them forever
                        for a in span:
                            state[dt].pop(a, None)

        if poll:
            self.stats.poll_read()

        device_info = {}
        attributes: dict[str, dict] = {}
        # optional entities with a register or coil that was never read or was dropped: shown as unavailable
        unavailable = {
            name for name, definition in G1_MAPPING.items()
            if definition.get("optional")
            and not all(a in state[dt] for dt, addrs in addresses_of(definition) for a in addrs)
        }
        for name, definition in G1_MAPPING.items():
            if definition["type"] == "custom":
                continue

            raw = state[definition["data_type"]].get(definition["address"])
            if raw is None:
                if not definition.get("optional"):
                    raise EcoforestError(f"missing value for {name}")
                device_info[name] = None
                continue

            match definition["type"]:
                case "int":
                    value = self.parse_ecoforest_int(raw)
                case "float":
                    value = self.parse_ecoforest_float(raw)
                case "boolean":
                    value = self.parse_ecoforest_bool(raw)
                case "bool_register":
                    value = self.parse_ecoforest_int(raw) != 0
                case _:
                    _LOGGER.error("unknown entity type for %s", name)
                    continue

            if definition["entity_type"] == "text" and "options" in definition:
                value = definition["options"].get(value)  # unknown raw value -> None (enum sensors reject strangers)

            device_info[name] = value

        for name, definition in G1_MAPPING.items():
            if definition["entity_type"] == "temperature":
                if device_info.get(name) == -999.9:
                    device_info[name] = None

            if definition["type"] != "custom":
                continue
            if "stat" in definition:
                device_info[name], attrs = self._stat(definition["stat"])
                if attrs is not None:
                    attributes[name] = attrs
                continue
            try:
                device_info[name] = definition["value_fn"](device_info, state)
            except (KeyError, TypeError, ValueError):
                if not definition.get("optional"):
                    raise
                device_info[name] = None
            if "attrs_fn" in definition:
                try:
                    attributes[name] = definition["attrs_fn"](device_info, state)
                except (KeyError, TypeError, ValueError):
                    attributes[name] = {}

        _LOGGER.debug(device_info)
        _LOGGER.debug(state)
        return EcoGeoDevice.build(self.parse_model_name(state), device_info, attributes, unavailable)

    def _stat(self, stat: str) -> tuple[float | int | None, dict | None]:
        """Value (and attributes) of a diagnostic entity."""
        stats = self.stats
        match stat:
            case "poll_duration":
                return stats.last_poll_duration, None
            case "poll_requests":
                return stats.last_poll_requests, None
            case "requests_total":
                return stats.requests, None
            case "read_failures":
                return stats.failures, None
            case "read_retries":
                return stats.retries, None
            case "failed_polls":
                return stats.failed_polls, None
            case "blocks_unavailable":
                if self.protocol == PROTOCOL_G2:
                    names = [g2_page_name(op) for op in g2.OPTIONAL_OPS
                             if self._page_failures.get(op, 0) >= MAX_OPTIONAL_FAILURES]
                else:
                    names = [block_name(dt, r["address"], r["length"])
                             for dt in (DataTypes.Coil, DataTypes.Register) for r in OPTIONAL_REQUESTS[dt]
                             if self._failures.get((dt, r["address"]), 0) >= MAX_OPTIONAL_FAILURES]
                return len(names), {"blocks": names}
        raise KeyError(stat)

    async def _load_data(self, address, length, op_type, block=None) -> dict[int, str]:
        """Read a block; `block` (BlockStats) counts the retries."""
        last_error: Exception | None = None
        for attempt in range(RETRIES):  # the gateway answers -4 / -5 / garbage when busy
            self.stats.requests += 1
            try:
                response = await self._request(
                    data={"idOperacion": op_type, "dir": address, "num": length}
                )
                values = response[-length:]
                if len(response) < length or not all(_HEX.fullmatch(v) for v in values):
                    raise EcoforestError(f"unexpected reply for {address}/{length}: {response}")
                return dict(zip(range(address, address + length), values))
            except EcoforestConnectionError as err:
                raise err
            except EcoforestError as err:
                last_error = err
                _LOGGER.debug("read %s/%s failed (%s), attempt %s", address, length, err, attempt + 1)
                if attempt + 1 < RETRIES:
                    if block is not None:
                        block.retries += 1
                    await asyncio.sleep(RETRY_PAUSE * (attempt + 1))
        raise last_error

    # ---- Easynet G2 (EGW24 firmware): page reads, see g2.py ----

    async def _post(self, body: str) -> str:
        """POST a body exactly as the gateway's web UI does (a write ends with a bare value: "...&num=1&1")."""
        async with self._lock:
            try:
                response = await self._client.post(
                    URL_CGI,
                    auth=self._auth,
                    timeout=self._timeout,
                    content=body,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                response.raise_for_status()
            except httpx.TimeoutException as err:
                raise EcoforestConnectionError("Timeout occurred while connecting to the device.") from err
            except httpx.HTTPStatusError as err:
                if err.response.status_code in (401, 403):
                    raise EcoforestAuthenticationRequired(err.response.status_code) from err
                raise EcoforestConnectionError(f"HTTP {err.response.status_code} from the device.") from err
            except httpx.HTTPError as err:
                raise EcoforestConnectionError("Error occurred while communicating with device.") from err
            return response.text

    async def _read_page(self, op: int, block=None) -> Page:
        """Read one page; retried like a G1 block when the gateway is busy (non-zero code or garbage)."""
        last_error: Exception | None = None
        for attempt in range(RETRIES):
            self.stats.requests += 1
            try:
                text = await self._post(f"idOperacion={op}")
                name, code, lines = g2.parse_page(text)
                if not name.startswith("error_") or code != "0" or not lines:
                    raise EcoforestError(f"unexpected reply to page {op}: {text.strip()[:200]!r}")
                return Page.build(lines)
            except (EcoforestConnectionError, EcoforestAuthenticationRequired):
                raise
            except EcoforestError as err:
                last_error = err
                _LOGGER.debug("page %s failed (%s), attempt %s", op, err, attempt + 1)
                if attempt + 1 < RETRIES:
                    if block is not None:
                        block.retries += 1
                    await asyncio.sleep(RETRY_PAUSE * (attempt + 1))
        raise last_error

    def _page_wanted(self, op: int) -> bool:
        if self.wanted is None:
            return True
        return any(op in G2_SOURCES[key]["ops"] for key in self.wanted if key in G2_SOURCES)

    async def _get_g2(self, poll: bool = False) -> EcoGeoDevice:
        pages = self._pages

        # required pages: like the G1 required blocks, an isolated failure keeps the last values
        for op in g2.REQUIRED_OPS:
            block = self.stats.page(op)
            try:
                pages[op] = await self._read_page(op, block)
                block.ok()
                self._page_stale[op] = 0
                self._pages_written.discard(op)
            except EcoforestConnectionError as err:
                block.failed(err)
                raise
            except EcoforestError as err:
                block.failed(err)
                self._page_stale[op] = self._page_stale.get(op, 0) + 1
                if self._page_stale[op] > MAX_STALE_POLLS or op not in pages:
                    raise
                _LOGGER.debug("page %s not read (%s), keeping last values (%s/%s)",
                              op, err, self._page_stale[op], MAX_STALE_POLLS)

        # optional pages: same rules as the G1 optional blocks
        refresh_slow = self._cycle % self.slow_every == 0
        self._cycle += 1
        for op, group in g2.OPTIONAL_OPS.items():
            just_written = op in self._pages_written
            failures = self._page_failures.get(op, 0)
            if failures >= MAX_OPTIONAL_FAILURES and not refresh_slow and not just_written:
                continue
            if group == "slow" and not refresh_slow and op in self._page_failures and not just_written:
                continue
            if not self._page_wanted(op) and not just_written:
                continue
            block = self.stats.page(op)
            try:
                pages[op] = await self._read_page(op, block)
                block.ok()
                self._page_failures[op] = 0
                self._pages_written.discard(op)
            except (EcoforestConnectionError, EcoforestAuthenticationRequired) as err:
                block.failed(err)
                raise
            except EcoforestError as err:
                block.failed(err)
                self._page_failures[op] = failures + 1
                _LOGGER.debug("optional page %s not readable (%s), attempt %s/%s",
                              op, err, self._page_failures[op], MAX_OPTIONAL_FAILURES)
                if self._page_failures[op] == MAX_OPTIONAL_FAILURES:
                    block.given_up += 1
                if self._page_failures[op] >= MAX_OPTIONAL_FAILURES:
                    pages.pop(op, None)

        if poll:
            self.stats.poll_read()

        device_info: dict = {}
        attributes: dict[str, dict] = {}
        unavailable: set[str] = set()
        for name, src in G2_SOURCES.items():
            if any(op not in pages for op in src["ops"]):
                device_info[name] = None
                unavailable.add(name)
                continue
            try:
                device_info[name] = src["fn"](pages)
            except (KeyError, IndexError, TypeError, ValueError) as err:
                # a field this firmware does not have, or a value that is not hex
                _LOGGER.debug("%s not decoded: %r", name, err)
                device_info[name] = None
                unavailable.add(name)
                continue
            if "attrs" in src:
                try:
                    attributes[name] = src["attrs"](pages)
                except (KeyError, IndexError, TypeError, ValueError):
                    attributes[name] = {}
        for name, definition in MAPPING.items():
            if "stat" in definition:
                device_info[name], attrs = self._stat(definition["stat"])
                if attrs is not None:
                    attributes[name] = attrs

        _LOGGER.debug(device_info)
        return EcoGeoDevice.build(g2.MODEL_NAME, device_info, attributes, unavailable)

    async def _write_g2(self, name: str, value: int) -> None:
        data_type, address = G2_SOURCES[name]["write"]
        # the re-read after the write must include the pages of this entity even if they are "slow"
        self._pages_written.update(G2_SOURCES[name]["ops"])
        self.stats.writes += 1
        self.stats.requests += 1
        if data_type == DataTypes.Coil:
            body = f"idOperacion={OP_TYPE_SET_SWITCH}&dir={address}&num=1&{int(bool(value))}"
        else:
            body = f"idOperacion={OP_TYPE_SET_REGISTER}&dir={address}&num=1&{self.convert_raw_to_ecoforest(value)}"
        text = await self._post(body)
        _, code, _ = g2.parse_page(text)
        if code != "0":
            raise EcoforestError(f"write of {name} refused: {text.strip()[:200]!r}")

    async def _dump_g2(self, pause: float) -> dict:
        """Read-only: the raw lines of every known page, and generic reads at a few G2 addresses."""
        result: dict = {"protocol": PROTOCOL_G2, "pages": {}, "probes": {}, "errors": []}
        for op in g2.DUMP_OPS:
            self.stats.requests += 1
            try:
                text = await self._post(f"idOperacion={op}")
            except EcoforestConnectionError as err:
                result["errors"].append(f"page {op}: {err}")
            else:
                name, code, lines = g2.parse_page(text)
                result["pages"][op] = {"header": f"{name}={code}", "lines": lines}
            await asyncio.sleep(pause)
        for dt, address, length in g2.DUMP_PROBES:
            op = Operations.Get[dt]
            self.stats.requests += 1
            try:
                text = await self._post(f"idOperacion={op}&dir={address}&num={length}")
            except EcoforestConnectionError as err:
                result["errors"].append(f"probe {op} {address}/{length}: {err}")
            else:
                result["probes"][f"{op} {address}/{length}"] = text.strip()[:300]
            await asyncio.sleep(pause)
        return result

    async def dump(self, ranges: dict[int, list[tuple[int, int]]] | None = None, chunk: int = 30, pause: float = 0.3) -> dict:
        """Read-only scan of address ranges, to discover registers that nobody documented.

        Returns {"coils": {addr: "0"/"1"}, "registers": {addr: {"hex": .., "value": signed int}}, "errors": [...]}.
        """
        if self.protocol == PROTOCOL_G2:
            return await self._dump_g2(pause)
        ranges = ranges or DUMP_RANGES
        result: dict = {"coils": {}, "registers": {}, "errors": []}
        for dt, spans in ranges.items():
            for start, length in spans:
                for address in range(start, start + length, chunk):
                    num = min(chunk, start + length - address)
                    try:
                        values = await self._load_data(address, num, Operations.Get[dt])
                    except EcoforestError as err:
                        result["errors"].append(f"{'coil' if dt == DataTypes.Coil else 'reg'} {address}/{num}: {err}")
                        await asyncio.sleep(pause)
                        continue
                    for a_, v in values.items():
                        if dt == DataTypes.Coil:
                            result["coils"][a_] = v
                        else:
                            result["registers"][a_] = {"hex": v, "value": self.parse_ecoforest_int(v)}
                    await asyncio.sleep(pause)
        return result

    def _writable(self, name) -> dict:
        definition = self.mapping().get(name)
        if definition is None or not definition.get("writable", definition["entity_type"] in ("switch", "button") or definition.get("is_number", False)):
            raise NotWritableError(f"{name} is not writable")
        if self.protocol == PROTOCOL_G2 and not definition.get("g2_write"):
            raise NotWritableError(f"{name} is not writable on this gateway")
        return definition

    async def _write_entity(self, name: str, definition: dict, value: int) -> None:
        """Write the value of one entity: its G1 register / coil, or its G2 address."""
        if self.protocol == PROTOCOL_G2:
            await self._write_g2(name, value)
        else:
            await self._write(definition["data_type"], definition["address"], value)

    async def _reread(self) -> EcoGeoDevice:
        """Read the device right after a write (the caller holds the poll lock)."""
        try:
            return await self._get()
        except EcoforestError as err:
            raise RereadError(f"written, but not read back: {err}") from err

    async def _write(self, data_type: int, address: int, value: int) -> None:
        # the re-read after a write must include the block of this address even if it is "slow"
        self._written.add((data_type, address))
        self.stats.writes += 1
        self.stats.requests += 1
        if data_type == DataTypes.Coil:
            await self._request(
                data={"idOperacion": OP_TYPE_SET_SWITCH, "dir": address, "num": 1, int(bool(value)): int(bool(value))}
            )
        else:
            raw = self.convert_raw_to_ecoforest(value)
            await self._request(
                data={"idOperacion": OP_TYPE_SET_REGISTER, "dir": address, "num": 1, raw: raw}
            )

    async def turn_switch(self, name, on: bool | None = False) -> EcoGeoDevice:
        definition = self._writable(name)
        async with self._poll_lock:
            await self._write_entity(name, definition, 1 if on else 0)
            return await self._reread()

    async def set_numeric_value(self, name, value: float) -> EcoGeoDevice:
        definition = self._writable(name)
        if "min" in definition and not definition["min"] <= value <= definition["max"]:
            raise ValueError(f"{value} out of range [{definition['min']}, {definition['max']}] for {name}")

        raw = round(value) if definition.get("type") == "int" else round(value * 10)
        async with self._poll_lock:
            await self._write_entity(name, {**definition, "data_type": DataTypes.Register}, raw)
            return await self._reread()

    async def set_raw_value(self, name, value: int | bool) -> EcoGeoDevice:
        """Write an integer register (no /10 scaling) or a coil (selects backed by a coil) as is."""
        definition = self._writable(name)
        if "options" in definition and value not in definition["options"]:
            raise ValueError(f"{value} is not a valid option for {name}")

        if "day_coils" in definition and value not in range(0, 9):  # one select over several coils
            raise ValueError(f"{value} can only be read for {name}")
        async with self._poll_lock:
            if "day_coils" in definition:  # legionella days
                for i, address in enumerate(definition["day_coils"]):
                    wanted = value == 8 or value == i + 1
                    if self._state[DataTypes.Coil].get(address) != ("1" if wanted else "0"):
                        await self._write(DataTypes.Coil, address, wanted)
            else:
                await self._write_entity(name, definition, int(value))
            return await self._reread()

    async def set_time(self, name, hour: int, minute: int) -> EcoGeoDevice:
        """Write a time kept in two integer registers (hour, minute), like the night band."""
        definition = self._writable(name)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"{hour}:{minute} is not a valid time for {name}")
        hour_address, minute_address = definition["time_addresses"]
        async with self._poll_lock:
            await self._write(DataTypes.Register, hour_address, hour)
            await self._write(DataTypes.Register, minute_address, minute)
            return await self._reread()

    def _parse(self, response: str) -> list[str]:
        lines = response.split('\n')

        a, _, b = lines[0].strip().partition('=')
        if self.protocol != PROTOCOL_G1 and _G2_HEADER.fullmatch(a):
            raise G2ReplyError(response.strip()[:200])
        if a not in ["error_geo_get_reg", "error_geo_get_bit", "error_geo_set_reg", "error_geo_set_bit"] or b.strip() != "0":
            raise EcoforestError("bad response: {}".format(response.strip()))

        # header fields vary (dir=..&num=..), callers take the last `length` values
        return lines[1].strip().split('&') if len(lines) > 1 else []

    def parse_model_name(self, data):
        model_dictionary = ["--"] + [*string.digits] + [*string.ascii_uppercase]

        result = ''
        for address in range(MODEL_ADDRESS, MODEL_ADDRESS + MODEL_LENGTH):
            result += model_dictionary[self.parse_ecoforest_int(data[DataTypes.Register][address])]

        return result

    def convert_to_ecoforest_int(self, value):
        return self.convert_raw_to_ecoforest(round(value * 10))

    def convert_raw_to_ecoforest(self, value: int) -> str:
        """16 bit two's complement as 4 hex digits."""
        return f"{int(value) & 0xFFFF:04x}"

    def parse_ecoforest_int(self, value):
        result = int(value, 16)
        return result if result < 32768 else result - 65536

    def parse_ecoforest_bool(self, value):
        return bool(int(value))

    def parse_ecoforest_float(self, value):
        return self.parse_ecoforest_int(value) / 10

    def get_alarm(data):
        alarm_registers = [
            1,	#Clock Board fault or not connected
            2,	#Extended memory fault
            3,	#Low outdoor temp. & Low ground temp.
            7,	#AI3 Probe failure. Compressor discharge pressure
            8,	#AI4 Probe failure. Brine outlet temperature
            9,	#AI5 Probe failure. Brine return temperature
            10,	#AI6 Probe failure. Brine circuit pressure
            11,	#AI7 Probe failure. Heating outlet temperature
            12,	#AI8 Probe failure. Heating inlet temperature
            13,	#AI9 Probe failure. Heating circuit pressure
            14,	#AI10 Probe failure. Tank temperature 1 (DHW)
            15,	#AI11 Probe failure. Outdoor temperature probe
            16,	#AI12 Probe fault
            17,	#Low brine inlet temperature
            18,	#High discharge pressure
            19,	#High discharge temperature
            20,	#Inverter temperature
            21,	#Low brine outlet temperature
            24,	#Ecogeo internal probes fault
            25,	#Low pressure brine circuit
            26,	#Low pressure Heating circuit
            33,	#Evaporation temperature
            34,	#Low suction pressure
            36,	#AI2 Probe failure Compressor suction Pressure
            37,	#AI1 Probe failure. Compressor suction temperature
            38,	#Low superheat (lowSH)
            39,	#Low evaporation temperature (LOP)
            40,	#High evaporation temperature (MOP)
            41,	#Low suction temperature
            212,	#Inverter comms fault
            213,	#High brine temperature
            214,	#pCOe number:AI13 Analog input probe on channel 1 disconnected or broken
            215,	#pCOe number:AI14 Analog input probe on channel 2 disconnected or broken
            216,	#pCOe number:AI15 Analog input probe on channel 3 disconnected or broken
            217,	#pCOe number:AI16 Analog input probe on channel 4 disconnected or broken
            218,	#pCOe number: pCOe offline
            219,	#th-T 1 Error (thermostat for DG1) **
            220,	#th-T 1 offline (thermostat for DG1) **
            221,	#th-T 2 Error (thermostat for SG2) **
            222,	#th-T 2 offline (thermostat for SG2) **
            223,	#th-T 3 Error (thermostat for SG3) **
            224,	#th-T 3 offline (thermostat for SG3) **
            225,	#th-T 4 Error (thermostat for SG4) **
            226,	#th-T 4 offline (thermostat for SG4) **
        ]

        for address in alarm_registers:
            if data[DataTypes.Coil][address] == "0":
                continue
            return address

        return 0

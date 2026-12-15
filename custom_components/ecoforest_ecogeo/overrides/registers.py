"""Extra registers of the ecoGEO domestic BMS/Modbus table (guide 2023, v02, pages 8-10), of the gateway's
own web pages (installer and user areas) and of register dumps of a 1-9 HTR B3 (firmware 0.4.18).

The original entities of ``api.MAPPING`` keep their keys and unique ids (the group-output switches DG1 / SG2 /
pool device, coils 60/57/61, stay writable: they are used to override the controller); removed keys are dropped
from the entity registry by ``is_stale_registry_entry``.

Entry format (same shape as ``api.MAPPING``) plus:

* ``enabled_default``: ``False`` -> entity is created disabled (SG3/SG4, pool, legionella day switches...)
* ``writable``: entity may write to the device (numbers / selects / switches / times)
* ``options``: for selects/text sensors, ``{raw value: option key}``
* ``diagnostic``: entity category diagnostic; ``category``: "config" / "primary" overrides the default
* ``reads`` / ``value_fn`` / ``attrs_fn``: custom entities computed from several registers or coils

Limits (min/max) marked ``# inferred`` are not in the Modbus guide or the gateway pages: they come from the
installer-menu ranges listed in ``docs/Registers.csv`` or are conservative guesses.
"""

from __future__ import annotations

from typing import Any

from .api_types import DataTypes

SLOW_EVERY = 10  # slow groups are read every 10th poll (~5 min with a 30 s interval)

# Optional request blocks: failures are tolerated (older firmware may not expose them).
# "fast" = live values, read every poll; "slow" = settings and counters, read every SLOW_EVERY polls (and at
# once after a write to one of their addresses). "zero_check": a block that comes back all zeros while it held
# real values is a gateway glitch and is ignored (settings / counters are never all zero; BMS blocks are).
OPTIONAL_REQUESTS: dict[int, list[dict[str, Any]]] = {
    DataTypes.Coil: [
        {"address": 50, "length": 4, "group": "fast"},     # 50 alarm, 51-52, 53 BMS on/off
        {"address": 104, "length": 1, "group": "fast"},    # night band enabled (prog_horaria.js)
        {"address": 127, "length": 3, "group": "fast"},    # 127 summer, 128 winter, 129 HTR heat recovery active
        {"address": 42, "length": 1, "group": "slow"},     # SG4 cooling curve type
        {"address": 108, "length": 18, "group": "slow"},   # legionella days, curve types DG1/SG2
    ],
    DataTypes.Register: [
        # live values
        {"address": 94, "length": 1, "group": "fast"},     # condensation T
        {"address": 132, "length": 12, "group": "fast"},   # superheat, expansion valve, BUS setpoints
        {"address": 176, "length": 4, "group": "fast"},    # BUS thermostat setpoints
        {"address": 202, "length": 2, "group": "fast"},    # EER, compressor discharge T
        {"address": 5002, "length": 4, "group": "fast"},   # rpm, scroll, inverter
        {"address": 97, "length": 3, "group": "fast"},     # group setpoints in force (follow BUS setpoints at once)
        {"address": 5024, "length": 1, "group": "fast"},   # program mode (winter/summer/auto/mixed/remote)
        {"address": 5033, "length": 2, "group": "fast"},   # brine / production pump (per mille)
        {"address": 5058, "length": 8, "group": "fast"},   # main state, legionella hour, compressor state, charge stop T
        {"address": 5138, "length": 4, "group": "fast"},   # status bits, legionella minute, heating offsets DG1/SG2
        {"address": 5210, "length": 1, "group": "fast"},   # SG2 regulation (per mille)
        {"address": 5220, "length": 8, "group": "fast"},   # BMS state, program, demands
        {"address": 5280, "length": 8, "group": "fast", "zero_check": True},  # pause, starts, software version
        {"address": 5296, "length": 1, "group": "fast"},   # ground share (geothermal ratio)
        # settings and counters
        {"address": 34, "length": 40, "group": "slow", "zero_check": True},  # curves, DTs, legionella T
        {"address": 74, "length": 8, "group": "slow", "zero_check": True},   # power limitation per service
        {"address": 93, "length": 16, "group": "slow", "zero_check": True},  # season change-over, group setpoints
        {"address": 109, "length": 15, "group": "slow"},   # SG3/SG4 cooling only: not read while they are disabled
        {"address": 125, "length": 1, "group": "slow"},    # cooling stop outdoor T
        {"address": 154, "length": 4, "group": "slow"},    # heating / cooling DT and flow DT
        {"address": 175, "length": 1, "group": "slow"},    # night power limitation
        {"address": 186, "length": 8, "group": "fast"},    # BUS thermostat temperatures (live values)
        {"address": 214, "length": 7, "group": "fast"},    # DHW setpoint in force, buffer setpoints, DHW DT, regulation
        {"address": 5093, "length": 5, "group": "slow"},   # device clock
        {"address": 5127, "length": 4, "group": "fast"},   # night band start / end (prog_horaria.js), with C104
        {"address": 5144, "length": 36, "group": "slow", "zero_check": True},  # monthly energy counters
        {"address": 5180, "length": 1, "group": "slow"},   # season change time
        {"address": 5212, "length": 8, "group": "slow", "zero_check": True},  # offsets SG3/SG4, cooling offsets
    ],
}

# Merged reads (#32): one request covers several neighbouring blocks of REQUESTS / OPTIONAL_REQUESTS (the
# "parts"), gaps included. A merged read is made when at least one of its parts is due; it refreshes every
# part, so settings that share a span with live values are read every poll at no extra cost (#31). On the
# gateway the cost of a read is the request, not its length (~160 ms per request, 1 or 42 registers).
# If a merged read fails, its parts are read one by one in the same poll (nothing is lost). The failure counts
# towards a split only if those reads work (if they fail too, the gateway is busy); after MAX_MERGED_FAILURES
# such failures in a row the span is split, and it is tried again on slow polls (older firmware may lack an
# address in a gap). An all-zero answer to a span (gateway glitch) is checked on the whole span: its parts are
# read one by one, and all zeros are accepted after MAX_STALE_POLLS answers in a row.
# Spans are at most 42 registers: the Easynet V1 answered -5 to 34/48 (no gaps), while 42 worked.
# Settings-only blocks (34-73, 74-81) and the monthly energy counters (5144-5179, with the slow device clock)
# are not merged with required blocks, so they stay in the slow queue.
MERGED_READS: dict[int, list[tuple[int, int]]] = {
    DataTypes.Coil: [
        (1, 42),      # required 1-41 + SG4 cooling curve type (42)
        (50, 34),     # alarm, BMS on/off (50-53) + required 57-83
        (104, 26),    # night band (104) + required 105-107 + legionella days, curve types (108-125) + season (127-129)
    ],
    DataTypes.Register: [
        (93, 33),     # season change-over, condensation T, setpoints in force, SG3/SG4 cooling (93-125)
        (132, 26),    # superheat, valve, BUS setpoints (132-143) + heating/cooling DTs (154-157)
        (175, 19),    # night power limitation, BUS thermostat setpoints and temperatures (175-193)
        (194, 27),    # required 194-201 + EER, discharge T (202-203) + DHW / buffer setpoints (214-220)
        (5002, 33),   # rpm, scroll, inverter (5002-5005) + program mode (5024) + pumps (5033-5034)
        (5058, 26),   # main state, legionella hour (5058-5065) + required 5066-5083
        (5127, 15),   # night band times (5127-5130) + status bits, offsets DG1/SG2 (5138-5141)
        (5210, 18),   # SG2 regulation (5210) + offsets (5212-5219) + BMS (5220-5227)
        (5280, 17),   # pause, starts, software version (5280-5287) + ground share (5296)
    ],
}
MAX_MERGED_FAILURES = 3

R = DataTypes.Register
C = DataTypes.Coil

HP_STATE = {0: "keyboard", 1: "off", 2: "on", 3: "emergency"}
# checked at the monitor (08/12/2026): 0 keyboard, 1 winter, 2 summer. 3, 4 and 5 all showed winter, so
# mixed / auto could not be told apart: they are not offered.
BUS_PROGRAM = {0: "keyboard", 1: "winter", 2: "summer"}
SEASON = {0: "none", 1: "winter", 2: "summer"}
# 5024 is NOT in the official domestic table: it comes from docs/Registers.csv (community list) -> inferred
PROGRAM_MODE = {0: "winter", 1: "summer", 2: "auto", 3: "mixed", 4: "remote"}
DEMAND_ONOFF = {0: "none", 1: "demand"}
DEMAND_HEAT_COOL = {0: "none", 1: "heating", 2: "cooling"}

MONTHS = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"]


def _ro(address, entity_type, *, type="float", enabled=True, data_type=R, **extra):
    d = {
        "data_type": data_type,
        "type": type,
        "address": address,
        "entity_type": entity_type,
        "optional": True,
        "enabled_default": enabled,
    }
    d.update(extra)
    return d


EXTRA_MAPPING: dict[str, dict[str, Any]] = {
    # ---- ANALOG, read only (value / 10) -------------------------------------------
    "t_production_in": _ro(4, "temperature"),
    "t_compressor_suction": _ro(5, "temperature"),
    "p_compressor_suction": _ro(6, "pressure"),
    "p_compressor_discharge": _ro(7, "pressure"),
    "t_airunit_out": _ro(29, "temperature", enabled=False),   # air unit: always 0 without it
    "t_condensation": _ro(94, "temperature"),
    "superheat": _ro(132, "kelvin"),
    "expansion_valve": _ro(133, "percentage"),
    "t_dhw_start": _ro(198, "temperature"),
    "t_evaporation": _ro(199, "temperature"),
    "eer": _ro(202, "measurement", enabled=True),
    "t_compressor_discharge": _ro(203, "temperature"),
    "t_bus_thermostat_dg1": _ro(186, "temperature", enabled=False),   # 0 without BUS thermostats
    "t_bus_thermostat_sg2": _ro(187, "temperature", enabled=False),   # 0 without BUS thermostats
    "t_bus_thermostat_sg3": _ro(188, "temperature", enabled=False),   # 0 without BUS thermostats
    "t_bus_thermostat_sg4": _ro(189, "temperature", enabled=False),   # 0 without BUS thermostats
    # ---- INTEGER, read only -------------------------------------------------------
    "compressor_rpm": _ro(5002, "rpm", type="int", enabled=True),
    "t_scroll": _ro(5004, "temperature", type="int", enabled=False),        # always 0 on brine units
    "t_inverter": _ro(5005, "temperature", type="int"),
    # ---- found with dump_registers; names checked against the gateway installer pages ----
    "t_buffer_heating_stop": _ro(5065, "temperature"),        # buffer setpoint + flow DT (inferred)
    "t_buffer_heating_setpoint": _ro(215, "temperature"),     # set_inercia_heat
    "t_dg1_heating_setpoint": _ro(97, "temperature"),         # set_th1
    "t_sg2_heating_setpoint": _ro(5066, "temperature"),       # set_th2
    "sg2_regulation": _ro(5210, "percentage"),                # reg_th2 (per mille)
    "t_dhw_setpoint_effective": _ro(214, "temperature"),      # consigna_acs
    # 5033 = production pump, 5034 = brine pump: gateway user web page and pump behaviour (only the production
    # side circulates with the compressor off, user 29/11/2026), against the service guide's AO1/AO2 order
    "pump_production": _ro(5033, "percentage"),
    "pump_brine": _ro(5034, "percentage"),
    "startup_countdown": _ro(5280, "minutes", type="int", diagnostic=True),
    "ground_ratio": _ro(5296, "percentage", type="int", diagnostic=True),  # ratio_tierra
    # ---- COILS, read only -----------------------------------------------------------
    # coil 50: 1 = no alarm, 0 = active alarm (the "alarm" sensor reports which one, from the coil list)
    "alarm_status": _ro(50, "text", type="boolean", data_type=C, options={True: "ok", False: "alarm"}),
    # coil 129: 1 while the HTR heat recovery also heats the DHW tank (monitor shows "HTR", dumps 29/11/2026).
    # The working mode shows it only in heating ("heating_htr"); this sensor also covers cooling.
    "htr_active": _ro(129, "text", type="boolean", data_type=C, options={True: "on", False: "off"}),
    "season_mode": {
        "data_type": R,
        "type": "custom",
        "entity_type": "text",
        "optional": True,
        "enabled_default": True,
        "reads": (C, (127, 128)),
        "options": SEASON,
        "value_fn": lambda data, raw: _season(raw),
    },
    "device_clock": {
        "data_type": R,
        "type": "custom",
        "entity_type": "text",
        "optional": True,
        # changes every minute and floods the logbook (#35); the energy sensors still read 5096/5097
        "enabled_default": False,
        "disabled_since": 5,
        "diagnostic": True,
        "reads": (R, tuple(range(5093, 5098))),
        "value_fn": lambda data, raw: _clock(raw),
    },
    # ---- diagnostics (#34): requests to the gateway and failures, counted by the integration (no register).
    # Cumulative values count since Home Assistant started. Per-block details: "Download diagnostics".
    **{
        key: {
            "data_type": R,
            "type": "custom",
            "entity_type": entity_type,
            "optional": True,
            "enabled_default": False,
            "diagnostic": True,
            "stat": stat,
        }
        for key, stat, entity_type in (
            ("diag_poll_duration", "poll_duration", "seconds"),        # last poll
            ("diag_poll_requests", "poll_requests", "measurement"),    # last poll, retries included
            ("diag_requests_total", "requests_total", "counter"),      # reads, retries and writes
            ("diag_read_failures", "read_failures", "counter"),        # block reads that failed after every retry
            ("diag_read_retries", "read_retries", "counter"),          # extra attempts: gateway busy or bad reply
            ("diag_failed_polls", "failed_polls", "counter"),          # polls that failed (e.g. gateway unreachable)
            ("diag_blocks_unavailable", "blocks_unavailable", "measurement"),  # optional blocks given up
        )
    },
    # ---- BMS remote control (BUS): only has an effect with "BMS remote control" enabled on the monitor, so
    # every BUS entity is created disabled. Tested on a 1-9 HTR B3 (29/11 and 08/12/2026): on/off, state,
    # program, DHW / DG1 / SG2 demands and heating setpoints. SG3 / SG4, pool and cooling are the same registers
    # for the other groups and services but could not be tested: available for whoever has them. -----
    "switch_bms_onoff": {
        "data_type": C, "type": "boolean", "address": 53, "entity_type": "switch",
        "optional": True, "enabled_default": False, "writable": True,
    },
    "select_hp_state": {
        "data_type": R, "type": "int", "address": 5220, "entity_type": "select",
        "optional": True, "enabled_default": False, "writable": True,
        "options": HP_STATE,
    },
    # read only: what the keyboard/monitor program is set to (5024, inferred, not in the official guide). It does
    # not follow the BUS program (checked 08/12/2026).
    "program_mode": _ro(5024, "text", type="int", diagnostic=True, options=PROGRAM_MODE),
    "select_bus_program": {
        "data_type": R, "type": "int", "address": 5221, "entity_type": "select",
        "optional": True, "enabled_default": False, "writable": True,
        "options": BUS_PROGRAM,
    },
    "select_demand_dhw": {
        "data_type": R, "type": "int", "address": 5222, "entity_type": "select",
        "optional": True, "enabled_default": False, "writable": True,
        "options": DEMAND_ONOFF,
    },
    "select_demand_pool": {  # not tested
        "data_type": R, "type": "int", "address": 5223, "entity_type": "select",
        "optional": True, "enabled_default": False, "writable": True,
        "options": DEMAND_ONOFF,
    },
    **{
        f"select_demand_{z.lower()}": {  # DG1 / SG2 tested, SG3 / SG4 not tested
            "data_type": R, "type": "int", "address": 5224 + i, "entity_type": "select",
            "optional": True, "enabled_default": False, "writable": True,
            "options": DEMAND_HEAT_COOL,
        }
        for i, z in enumerate(["dg1", "sg2", "sg3", "sg4"])
    },
}


def _number(address, entity_type, lo, hi, step=0.1, **extra):
    d = {
        "data_type": R, "type": "float", "address": address, "entity_type": entity_type,
        "is_number": True, "min": lo, "max": hi, "step": step,
        "optional": True, "enabled_default": True, "writable": True,
    }
    d.update(extra)
    return d


# ---- ANALOG read/write (BUS setpoints). Remember: demand AND setpoint must be sent. 0 = no BUS value (the
# controller keeps its own setpoint), so 0 is always allowed. All disabled by default, like the demands. ----
# Surplus / consumption limit (7002/7003, 2000/2001) are not mapped: they had no effect without an e-manager
# (08/12/2026, 0.9 kW exported for 3 min / 1.2 kW limit): the e-manager measures the grid, not the heat pump.
def _bus_setpoint(address, hi):
    return _number(address, "temperature", 0, hi, enabled_default=False)


EXTRA_MAPPING.update({
    "number_bus_dhw_setpoint": _bus_setpoint(134, 65),                # tested
    "number_bus_heating_dg1_setpoint": _bus_setpoint(135, 55),        # tested
    "number_bus_heating_sg2_setpoint": _bus_setpoint(136, 55),        # tested
    "number_bus_heating_sg3_setpoint": _bus_setpoint(137, 55),        # not tested
    "number_bus_heating_sg4_setpoint": _bus_setpoint(138, 55),        # not tested
    "number_bus_cooling_dg1_setpoint": _bus_setpoint(139, 55),        # not tested (summer)
    "number_bus_cooling_sg2_setpoint": _bus_setpoint(140, 55),        # not tested (summer)
    "number_bus_cooling_sg3_setpoint": _bus_setpoint(141, 55),        # not tested
    "number_bus_cooling_sg4_setpoint": _bus_setpoint(142, 55),        # not tested
    "number_bus_pool_setpoint": _bus_setpoint(143, 55),               # not tested; pool
    "number_bus_thermostat_dg1_setpoint": _bus_setpoint(176, 30),     # not tested; Th-Tune thermostats only
    "number_bus_thermostat_sg2_setpoint": _bus_setpoint(177, 30),     # not tested; Th-Tune thermostats only
    "number_bus_thermostat_sg3_setpoint": _bus_setpoint(178, 30),     # not tested; Th-Tune thermostats only
    "number_bus_thermostat_sg4_setpoint": _bus_setpoint(179, 30),     # not tested; Th-Tune thermostats only
    # compressor capacity limits in % (docs/Registers.csv / community, not in the official guide) -> inferred
    "number_compressor_dhw_min": _number(74, "percentage", 25, 100, 1),
    "number_compressor_dhw_max": _number(75, "percentage", 25, 100, 1),
    "number_compressor_heating_min": _number(76, "percentage", 25, 100, 1),
    "number_compressor_heating_max": _number(77, "percentage", 25, 100, 1),
    "number_compressor_cooling_min": _number(78, "percentage", 25, 100, 1),
    "number_compressor_cooling_max": _number(79, "percentage", 25, 100, 1),
    "number_compressor_pool_min": _number(80, "percentage", 25, 100, 1, enabled_default=False),  # pool
    "number_compressor_pool_max": _number(81, "percentage", 25, 100, 1, enabled_default=False),  # pool
    "number_night_compressor_limit": _number(175, "percentage", 25, 100, 1),
})

def _season(raw: dict) -> str | None:
    coils = raw[C]
    summer, winter = coils.get(127), coils.get(128)
    if summer is None or winter is None:
        return None
    if summer == "1":
        return "summer"
    if winter == "1":
        return "winter"
    return "none"


def _clock(raw: dict) -> str | None:
    regs = raw[R]
    try:
        h, mi, d, mo, y = (int(regs[a], 16) for a in range(5093, 5098))
    except (KeyError, ValueError):
        return None
    return f"20{y:02d}-{mo:02d}-{d:02d} {h:02d}:{mi:02d}"


def addresses_of(definition: dict) -> list[tuple[int, frozenset[int]]]:
    """[(data type, addresses)] a definition reads; "reads" may be one (dt, addrs) pair or a list of them."""
    if "address" in definition:
        return [(definition["data_type"], frozenset({definition["address"]}))]
    reads = definition.get("reads")
    if not reads:
        return []
    if isinstance(reads, tuple):
        reads = [reads]
    return [(dt, frozenset(addrs)) for dt, addrs in reads]


# ---- monthly counters 5144-5179 (kWh, Jan..Dec; official page informacion_k.js) ----
# The current month comes from the device clock (5096, year 5097). Months after the current one still
# hold last year's values, so the 12 registers are always "the last 12 months".
_COUNTER_BASE = {"heating": 5144, "cooling": 5156, "electric": 5168}


def _counter(raw, kind, month):
    return int(raw[R][_COUNTER_BASE[kind] + month - 1], 16)


def _month(raw):
    month = int(raw[R][5096], 16)
    return month if 1 <= month <= 12 else None


def _current(kind):
    def fn(data, raw):
        m = _month(raw)
        return None if m is None else _counter(raw, kind, m)
    return fn


def _history(kind):
    """{"YYYY-MM": kWh} for the last 12 months, oldest first (sensor attributes)."""
    def fn(data, raw):
        m = _month(raw)
        if m is None:
            return {}
        year = 2000 + int(raw[R][5097], 16)
        out = {}
        for k in range(m + 1, m + 13):
            month = (k - 1) % 12 + 1
            out[f"{year - 1 if month > m else year}-{month:02d}"] = _counter(raw, kind, month)
        return out
    return fn


def _year(kind):
    def fn(data, raw):
        return sum(_counter(raw, kind, m) for m in range(1, 13))
    return fn


def _pf(heat, cool, el):
    return round((heat + cool) / el, 1) if el else None


def _pf_year(data, raw):
    return _pf(*(_year(k)(data, raw) for k in ("heating", "cooling", "electric")))


def _pf_month(data, raw):
    if _month(raw) is None:
        return None
    return _pf(*(_current(k)(data, raw) for k in ("heating", "cooling", "electric")))


def _pf_history(data, raw):
    h, c, e = (_history(k)(data, raw) for k in ("heating", "cooling", "electric"))
    return {month: _pf(h[month], c[month], e[month]) for month in h}


_READS = (R, (5096, 5097, *range(5144, 5180)))
for _kind in _COUNTER_BASE:
    EXTRA_MAPPING[f"energy_{_kind}_month"] = {
        "data_type": R, "type": "custom", "entity_type": "energy_total", "optional": True,
        "enabled_default": True, "reads": _READS, "value_fn": _current(_kind),
        "attrs_fn": _history(_kind),
    }
    # rolling 12 months: drops when a month rolls over, so no state class (with "total" the long-term statistics
    # would record the drop as negative energy)
    EXTRA_MAPPING[f"energy_{_kind}_year"] = {
        "data_type": R, "type": "custom", "entity_type": "energy", "optional": True,
        "enabled_default": True, "reads": _READS, "value_fn": _year(_kind),
    }
EXTRA_MAPPING["pf_year"] = {
    "data_type": R, "type": "custom", "entity_type": "measurement", "optional": True,
    "enabled_default": True, "reads": _READS, "value_fn": _pf_year,
}
EXTRA_MAPPING["pf_month"] = {  # the monitor calls it SPF (monthly screen)
    "data_type": R, "type": "custom", "entity_type": "measurement", "optional": True,
    "enabled_default": True, "reads": _READS, "value_fn": _pf_month,
    "attrs_fn": _pf_history,
}


# ---- night band (prog_horaria.js): coil 104 enabled, 5127:5128 start, 5129:5130 end, 175 compressor % ----
def _night_band(data, raw):
    enabled = raw[C].get(104)
    if enabled is None:
        return None
    if enabled == "0":
        return "off"
    h1, m1, h2, m2 = (int(raw[R][a], 16) for a in range(5127, 5131))
    return f"{h1:02d}:{m1:02d}-{h2:02d}:{m2:02d}"


EXTRA_MAPPING["night_band"] = {
    "data_type": R, "type": "custom", "entity_type": "text", "optional": True,
    "enabled_default": True,
    "reads": [(C, (104,)), (R, tuple(range(5127, 5131)))], "value_fn": _night_band,
}


# ---- working mode: compressor state 5062 + DHW coil 58 (1 only while making DHW, dump 2026-11-27)
# + season coils 127/128 ----
WORKING_MODE = {
    "off": "off", "starting": "starting", "heating": "heating", "heating_htr": "heating_htr",
    "dhw": "dhw", "cooling": "cooling",
}


def _working_mode(data, raw):
    state = raw[R].get(5062)
    if state is None:
        return None
    state = int(state, 16)
    if state == 0:
        return "off"
    if state == 1:
        return "starting"
    if raw[C].get(58) == "1":
        return "dhw"
    if raw[C].get(127) == "1":
        return "cooling"
    # coil 129 = HTR: the hot gas also heats the DHW tank while heating (more electric power)
    return "heating_htr" if raw[C].get(129) == "1" else "heating"


# 5138 bits seen in the dumps (meaning inferred, 25-29/11/2026): 0x8000 compressor cycle, 0x0800 always on
# (except a glitch), 0x0100 DHW, 0x0040 heating demand, 0x0020 HTR, 0x3400 DG1 group active.
_STATUS_BITS = {
    "compressor_cycle": 0x8000, "dhw": 0x0100, "heating_demand": 0x0040, "htr": 0x0020, "dg1_active": 0x3400,
}


def _status_attrs(data, raw):
    value = raw[R].get(5138)
    if value is None:
        return {}
    bits = int(value, 16)
    out = {"status_bits_5138": f"0x{bits:04X}"}
    out.update({name: (bits & mask) == mask for name, mask in _STATUS_BITS.items()})
    return out


EXTRA_MAPPING["working_mode"] = {
    "data_type": R, "type": "custom", "entity_type": "text", "optional": True,
    "enabled_default": True, "options": WORKING_MODE,
    "reads": [(R, (5062, 5138)), (C, (58, 127, 128, 129))], "value_fn": _working_mode,
    "attrs_fn": _status_attrs,
}


# ---- night band settings, writable (same registers as the monitor / prog_horaria.js page) ----
def _band_time(hour_address, minute_address=None):
    minute_address = hour_address + 1 if minute_address is None else minute_address

    def fn(data, raw):
        import datetime
        h, m = int(raw[R][hour_address], 16), int(raw[R][minute_address], 16)
        return datetime.time(h, m) if 0 <= h <= 23 and 0 <= m <= 59 else None
    return fn


EXTRA_MAPPING["switch_night_band"] = {
    "data_type": C, "type": "boolean", "address": 104, "entity_type": "switch",
    "optional": True, "enabled_default": True, "writable": True, "category": "config",
}
for _key, _hour in (("time_night_band_start", 5127), ("time_night_band_end", 5129)):
    EXTRA_MAPPING[_key] = {
        "data_type": R, "type": "custom", "entity_type": "time", "optional": True,
        "enabled_default": True, "writable": True,
        "time_addresses": (_hour, _hour + 1),
        "reads": (R, (_hour, _hour + 1)), "value_fn": _band_time(_hour),
    }



# ---- curves, ±4 selectors and user settings (gateway pages hc1 / f1 / on-off / calefaccion /
# frio_pasivo / acs-legionela, read 29/11/2026; ranges from the pages' set_reg limits) ----
# SG3/SG4 are created disabled: most installations have only DG1 (buffer) and SG2 (mixed circuit).
CURVE_TYPE = {True: "curve", False: "fixed"}
OFFSET = {0: "minus_4", 1: "minus_2", 2: "zero", 3: "plus_2", 4: "plus_4"}
MAIN_STATE = {0: "off", 1: "on", 2: "emergency"}
_GROUPS = ("dg1", "sg2", "sg3", "sg4")
_ENABLED = {"dg1": True, "sg2": True, "sg3": False, "sg4": False}


def _setting(data_type, address, entity_type, **extra):
    d = {
        "data_type": data_type, "address": address, "entity_type": entity_type,
        "optional": True, "enabled_default": True, "writable": True,
    }
    d.update(extra)
    return d


def _curve_number(address, lo, hi, group, **extra):
    return _number(address, "temperature", lo, hi, enabled_default=_ENABLED[group], **extra)


_HEATING_CURVES = {  # group: (type coil, flow @ design outdoor T, design outdoor T, room T, fixed flow)
    "dg1": (118, 36, 35, 34, 73),
    "sg2": (125, 37, 61, 62, 60),
    "sg3": (29, 93, 103, 102, 105),
    "sg4": (30, 107, 109, 108, 106),
}
_COOLING_CURVES = {  # group: (type coil, fixed flow, flow @ low outdoor T, flow @ high outdoor T, low T, high T)
    "dg1": (119, 54, 63, 64, 65, 66),
    "sg2": (120, 68, 67, 69, 70, 71),
    "sg3": (31, 119, 113, 114, 111, 112),
    "sg4": (42, 122, 117, 118, 115, 116),
}
for _g in _GROUPS:
    _coil, _flow, _ext, _room, _fixed = _HEATING_CURVES[_g]
    EXTRA_MAPPING[f"select_heating_curve_type_{_g}"] = _setting(
        C, _coil, "select", type="boolean", options=CURVE_TYPE, enabled_default=_ENABLED[_g])
    EXTRA_MAPPING[f"number_heating_curve_flow_{_g}"] = _curve_number(_flow, 20, 60, _g)
    EXTRA_MAPPING[f"number_heating_curve_outdoor_{_g}"] = _curve_number(_ext, -30, 20, _g)   # page ±99.9; narrowed
    EXTRA_MAPPING[f"number_heating_curve_room_{_g}"] = _curve_number(_room, 15, 30, _g)      # inferred
    EXTRA_MAPPING[f"number_heating_fixed_flow_{_g}"] = _curve_number(_fixed, 20, 60, _g)
    _coil, _fixed, _flow_low, _flow_high, _t_low, _t_high = _COOLING_CURVES[_g]
    EXTRA_MAPPING[f"select_cooling_curve_type_{_g}"] = _setting(
        C, _coil, "select", type="boolean", options=CURVE_TYPE, enabled_default=_ENABLED[_g])
    EXTRA_MAPPING[f"number_cooling_fixed_flow_{_g}"] = _curve_number(_fixed, 7, 55, _g)
    EXTRA_MAPPING[f"number_cooling_curve_flow_low_outdoor_{_g}"] = _curve_number(_flow_low, 7, 55, _g)
    EXTRA_MAPPING[f"number_cooling_curve_flow_high_outdoor_{_g}"] = _curve_number(_flow_high, 7, 55, _g)
    EXTRA_MAPPING[f"number_cooling_curve_outdoor_low_{_g}"] = _curve_number(_t_low, 10, 45, _g)    # inferred
    EXTRA_MAPPING[f"number_cooling_curve_outdoor_high_{_g}"] = _curve_number(_t_high, 10, 45, _g)  # inferred

# user menu "−4 … +4" selectors (calefaccion / frio_pasivo pages, select "boost"): 0..4, 2 = 0 °C
for _i, _g in enumerate(_GROUPS):
    EXTRA_MAPPING[f"select_heating_offset_{_g}"] = _setting(
        R, (5140, 5141, 5212, 5213)[_i], "select", type="int", options=OFFSET, enabled_default=_ENABLED[_g])
    EXTRA_MAPPING[f"select_cooling_offset_{_g}"] = _setting(
        R, 5216 + _i, "select", type="int", options=OFFSET, enabled_default=_ENABLED[_g])

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# 0 no day, 1..7 monday..sunday, 8 every day, 9 any other combination (read only)
LEGIONELLA_DAY = {0: "none", **{i + 1: d for i, d in enumerate(_DAYS)}, 8: "every_day", 9: "custom"}


def _legionella_day(data, raw):
    days = [raw[C][a] == "1" for a in range(108, 115)]
    if not any(days):
        return 0
    if all(days):
        return 8
    if sum(days) == 1:
        return days.index(True) + 1
    return 9


# main on/off of the heat pump (user page on-off = monitor on/off), season change-over, heating stop
EXTRA_MAPPING.update({
    "select_main_state": _setting(R, 5058, "select", type="int", options=MAIN_STATE, category="primary"),
    "number_season_winter_temperature": _number(95, "temperature", -20, 40),   # inferred
    "number_season_summer_temperature": _number(96, "temperature", -20, 40),   # inferred
    "number_season_change_time": _number(5180, "hours", 0, 10, 1, type="int"),
    "number_heating_stop_temperature": _number(22, "temperature", 10, 30),     # inferred
    # legionella (acs-legionela page): enable, days, start time, temperature
    "switch_legionella": _setting(C, 76, "switch", type="boolean", category="config"),
    "number_legionella_temperature": _number(72, "temperature", 60, 75),
    "time_legionella": {
        "data_type": R, "type": "custom", "entity_type": "time", "optional": True,
        "enabled_default": True, "writable": True,
        "time_addresses": (5060, 5139),
        "reads": (R, (5060, 5139)), "value_fn": _band_time(5060, 5139),
    },
    # one switch per day (disabled: the "legionella day" select below covers the usual single day)
    **{
        f"switch_legionella_{day}": _setting(C, 108 + i, "switch", type="boolean", enabled_default=False,
                                             category="config")
        for i, day in enumerate(_DAYS)
    },
    "select_legionella_day": {
        "data_type": C, "type": "custom", "entity_type": "select", "optional": True,
        "enabled_default": True, "writable": True,
        "options": LEGIONELLA_DAY, "day_coils": tuple(range(108, 115)),
        "reads": (C, tuple(range(108, 115))), "value_fn": _legionella_day,
    },
    "number_cooling_stop_temperature": _number(125, "temperature", 5, 35),  # inferred range
    # read only (informacion_installer_b.js)
    "t_dg1_cooling_setpoint": _ro(98, "temperature"),                      # set_th1_1
    "t_sg2_cooling_setpoint": _ro(99, "temperature"),                      # set_th2_1
    "t_sg3_cooling_setpoint": _ro(120, "temperature", enabled=False),                   # set_th3_1
    "t_sg4_cooling_setpoint": _ro(123, "temperature", enabled=False),                   # set_th4_1
    "t_buffer_cooling_setpoint": _ro(216, "temperature"),                  # set_inercia_cool
    # always 0 in 71 dumps and unchanged with a +2 correction (30/11/2026): not used on a geothermal-only unit
    # (probably the regulation of an external heater / air unit)
    "heating_regulation": _ro(219, "measurement", diagnostic=True, enabled=False),     # regulacion_calor
    "cooling_regulation": _ro(220, "measurement", diagnostic=True, enabled=False),     # regulacion_frio
})

# ---- merged counters (monitor 29/11/2026: hours 016207 = 16*1000 + 207, starts 22985 = 2*10000 + 2985,
# starts/hour 1.418 = starts / hours; software 0.4.18 = BC15_HP_V04_B18) and read-only group outputs ----
def _working_hours(data, raw):
    return int(raw[R][5081], 16) * 1000 + int(raw[R][5080], 16)


def _compressor_starts(data, raw):
    return int(raw[R][5282], 16) * 10000 + int(raw[R][5281], 16)


def _starts_per_hour(data, raw):
    hours = _working_hours(data, raw)
    return round(_compressor_starts(data, raw) / hours, 3) if hours else None


def _software_version(data, raw):
    return ".".join(str(int(raw[R][a], 16)) for a in (5285, 5286, 5287))


_COUNTER_READS = (R, (5080, 5081, 5281, 5282))
EXTRA_MAPPING.update({
    "working_hours": {
        "data_type": R, "type": "custom", "entity_type": "hours_total", "optional": True,
        "enabled_default": True, "diagnostic": True, "reads": (R, (5080, 5081)), "value_fn": _working_hours,
    },
    "compressor_starts": {
        "data_type": R, "type": "custom", "entity_type": "counter", "optional": True,
        "enabled_default": True, "diagnostic": True, "reads": (R, (5281, 5282)), "value_fn": _compressor_starts,
    },
    "starts_per_hour": {
        "data_type": R, "type": "custom", "entity_type": "measurement", "optional": True,
        "enabled_default": True, "diagnostic": True, "reads": _COUNTER_READS, "value_fn": _starts_per_hour,
    },
    "software_version": {
        "data_type": R, "type": "custom", "entity_type": "text", "optional": True,
        "enabled_default": True, "diagnostic": True, "reads": (R, (5285, 5286, 5287)), "value_fn": _software_version,
    },
})


# ---- differentials (user heating/cooling menus and installer hc1 / f1 / dhw pages; ranges from the pages,
# narrowed where they allow ±99.9 -> inferred) ----
EXTRA_MAPPING.update({
    "number_buffer_heating_start_dt": _number(58, "kelvin", 0.5, 10),   # offset_inercia_heat, inferred
    "number_buffer_cooling_start_dt": _number(55, "kelvin", 0.5, 10),   # frio_pasivo DT inizio, inferred
    "number_heating_dt": _number(154, "kelvin", 0, 15),                # hc1 dif_temp_hc
    "number_heating_flow_dt": _number(155, "kelvin", 0, 15),           # hc1 dif_temp_int
    "number_cooling_dt": _number(156, "kelvin", 1, 15),                # f1 dif_temp_refri
    "number_cooling_flow_dt": _number(157, "kelvin", 0, 15),           # f1 dif_temp_int
    "number_dew_point_dt": _number(50, "kelvin", -10, 10),             # f1 dif_temp_rocio
    # installer DHW DT (dhw.js dt_acs): NOT the DHW start threshold, which uses the user ΔT (R15)
    "number_dhw_dt_installer": _number(217, "kelvin", 0, 20),
})

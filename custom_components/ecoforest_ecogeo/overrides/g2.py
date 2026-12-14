"""Easynet G2 gateway (EGW24 firmware, "HP24_Gateway" API) of the 2024 ecoGEO heat pumps.

The G2 gateway does not use the register map of the older gateways (G1, see ``api.MAPPING``): the generic reads
2001/2002 of G1 addresses fail (``error_2002=-5`` on EGW24_v01.01, ``-4`` on V01.12). Its own web pages read whole
"pages" instead: ``idOperacion=2148`` answers ``error_2148=0``, one value per line, and a last line ``0``. Some
pages have keyed lines (``MH=0258``).

Sources of the page layout (none of it is checked on a G2 heat pump by the maintainers yet):

* PR #21 (bhamiltoncx): ecoGEO, WWD24_HP_V02X00 / EGW24_v01.05;
* mcalvete/easynet-web (MIT): ecoGEO, "EasyNet 2024" firmware, reads and writes (settings whitelist);
* arnkit/ecoforest_ecoair_egw24 (Apache 2.0): ecoAIR, EGW24_V01.12, read-only, indexes from the web UI script
  ``informacion_1_instalador.js``.

Entity keys are the keys of ``api.MAPPING`` where the meaning is the same as on G1 (same entity, same unique id
pattern); keys that exist only on G2 are in ``G2_ONLY_MAPPING`` (``"g2_only": True``: never created on G1).
Each entry of ``G2_SOURCES`` says which pages a key needs (``ops``), how its value is decoded (``fn(pages)``) and,
for writable entities, where it is written (``write``: data type and address for op 2011 / 2012).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .api_types import DataTypes
from .registers import PROGRAM_MODE

R = DataTypes.Register
C = DataTypes.Coil

MODEL_NAME = "EGW24"  # G2 has no model register: device id (and entity id prefix) unless an alias is set

# pages
OP_MAIN = 2148      # installer information: modes, circuit temperatures and pressures, pumps
OP_POWER = 2149     # powers, demands, refrigerant circuit
OP_TANKS = 2151     # group setpoints, buffer and DHW temperatures and setpoints
OP_ALARMS = 1079    # get_alarmas=N (no alarm) or the alarm code
OP_TODAY = 2137     # energy today (keyed)
OP_MONTH = 2140     # energy this month (keyed)
OP_DHW = 2103       # DHW settings (keyed): AS setpoint, AO DT, ATSH HTR setpoint
OP_DHW_FLAGS = 2104  # DHW switches (keyed): AEU DHW on, LE legionella on
OP_HEATING_CURVE = 2107  # TCC heating cut-off outdoor T (keyed)
OP_HEATING = 2108   # ECU heating on (keyed)
OP_SYSTEM = 2110    # KO heat pump state, OPK program (keyed)
OP_COOLING = 2113   # ERU cooling on (keyed); fails on a unit without cooling

REQUIRED_OPS = (OP_MAIN, OP_POWER, OP_TANKS)
# optional pages: failures are tolerated (entities unavailable); "slow" = every SLOW_EVERY polls (and at once
# after a write to one of their entities)
OPTIONAL_OPS: dict[int, str] = {
    OP_ALARMS: "fast",
    OP_TODAY: "slow",
    OP_MONTH: "slow",
    OP_DHW: "slow",
    OP_DHW_FLAGS: "slow",
    OP_HEATING_CURVE: "slow",
    OP_HEATING: "slow",
    OP_SYSTEM: "slow",
    OP_COOLING: "slow",
}

# read only: pages the dump service saves (with their raw lines) so that new fields can be found
DUMP_OPS = (1079, *range(2101, 2117), 2126, 2135, *range(2137, 2146), *range(2148, 2155))
# read only: generic reads at G2 addresses (easynet-web reads them; they fail on some firmware)
DUMP_PROBES = ((C, 1524, 1), (C, 1552, 1), (C, 1568, 1), (R, 6100, 2), (R, 6104, 3))

ALARM_RESET_REGISTER = 6755  # write 1 (easynet-web)

# absent probes read -999.9, -996.9, -99.9...: no temperature the unit measures is that low
PROBE_MISSING = -90.0


@dataclass
class Page:
    """Lines of one page reply, between the header and the final "0"."""

    lines: list[str]
    keyed: dict[str, str] = field(default_factory=dict)

    @classmethod
    def build(cls, lines: list[str]) -> "Page":
        keyed = {}
        for line in lines:
            key, sep, value = line.partition("=")
            if sep:
                keyed[key.strip()] = value.strip()
        return cls(lines, keyed)


Pages = dict[int, Page]


class G2ReplyError(Exception):
    """A G2 reply where a G1 reply was expected (header error_<op> instead of error_geo_...).

    Not an EcoforestError on purpose: the G1 read must stop at once (no retries) so that the G2 path is used.
    """


def parse_page(response: str) -> tuple[str, str, list[str]]:
    """(header name, error code, lines between the header and the final "0")."""
    lines = [line.strip() for line in response.replace("\r", "").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        return "", "", []
    name, _, code = lines[0].partition("=")
    body = lines[1:]
    if body and body[-1] == "0":
        body = body[:-1]
    return name.strip(), code.strip(), body


# ---- decoders ----

def int16(raw: str) -> int:
    value = int(raw, 16)
    return value - 65536 if value >= 32768 else value


def tenths(raw: str) -> float:
    return round(int16(raw) / 10, 1)


def temperature(raw: str) -> float | None:
    value = tenths(raw)
    return None if value <= PROBE_MISSING else value


def flag(raw: str) -> bool:
    return int(raw, 16) != 0


def at(op: int, index: int, decode: Callable[[str], Any] = temperature):
    def fn(pages: Pages):
        return decode(pages[op].lines[index])
    return fn


def keyed(op: int, key: str, decode: Callable[[str], Any] = tenths):
    def fn(pages: Pages):
        return decode(pages[op].keyed[key])
    return fn


# ---- power (op 2149): index 0 is the unit, in tenths: 10 = W, 20 = 0.1 kW, 30 = 0.1 MW (web UI script) ----
_POWER_FACTOR = {1: 1, 2: 100, 3: 100_000}


def _power_factor(pages: Pages) -> int:
    unit = round(tenths(pages[OP_POWER].lines[0]))
    if unit not in _POWER_FACTOR:
        raise ValueError(f"unknown power unit {unit}")
    return _POWER_FACTOR[unit]


def _include_pumps(pages: Pages) -> bool:
    """Op 2149 index 31: the controller counts the circulation pumps as electric consumption (as the web UI)."""
    lines = pages[OP_POWER].lines
    return len(lines) > 31 and int16(lines[31]) == 1


def _power(index: int):
    def fn(pages: Pages):
        return int16(pages[OP_POWER].lines[index]) * _power_factor(pages)
    return fn


def _electric_power(pages: Pages):
    lines = pages[OP_POWER].lines
    raw = int16(lines[3])
    if _include_pumps(pages):
        raw += int16(lines[30])
    return raw * _power_factor(pages)


def _ratio(output: Callable[[Pages], float], pages: Pages):
    """Output / electric power; None without output (no heating COP while cooling, rather than 0)."""
    out, electric = output(pages), _electric_power(pages)
    return round(out / electric, 2) if out and electric else None


def _power_output(pages: Pages):
    return _power(1)(pages) + _power(2)(pages)


# ---- energy (ops 2137 today / 2140 month, keyed). Unit flags DAU / MAU in tenths: 0 or 10 = Wh, 20 = kWh,
# 30 = MWh (easynet-web; arnkit has no 0); values are in tenths of that unit ----
_ENERGY_TO_KWH = {0: 0.001, 1: 0.001, 2: 1, 3: 1000}


def _energy(op: int, prefix: str, *names: str, pumps: bool = False):
    def fn(pages: Pages):
        page = pages[op].keyed
        factor = _ENERGY_TO_KWH[round(tenths(page[f"{prefix}AU"]))]
        total = sum(tenths(page[f"{prefix}{name}"]) for name in names)
        if pumps and _include_pumps(pages):
            total += tenths(page[f"{prefix}CI"])
        return round(total * factor, 3)
    return fn


def _spf_month(pages: Pages):
    produced = _energy(OP_MONTH, "M", "H", "D", "P", "AC", "PC")(pages)
    electric = _energy(OP_MONTH, "M", "E", pumps=True)(pages)
    return round(produced / electric, 1) if electric else None


# ---- what the unit is doing (op 2148): 25 DHW, 26 heating, 27 active cooling (PR #21) / 28 cooling
# (easynet-web), 29 pool; 0 idle, 1 producing, 2 screed drying (heating) or legionella (DHW), 4 defrost ----
def _working_mode(pages: Pages):
    lines = pages[OP_MAIN].lines
    dhw, heating, cooling_a, cooling_b = (int16(lines[i]) for i in (25, 26, 27, 28))
    if dhw in (1, 2, 4):
        return "dhw"
    if cooling_a == 1 or cooling_b == 1:
        return "cooling"
    if heating in (1, 2, 4):
        return "heating"
    return "off"


_DEMANDS = {"dhw": 6, "heating": 7, "active_cooling": 4, "cooling": 9, "pool": 10}


def _working_mode_attrs(pages: Pages) -> dict:
    main, power = pages[OP_MAIN].lines, pages[OP_POWER].lines
    out = {f"flag_{i}": int16(main[i]) for i in range(25, 30) if i < len(main)}
    out.update({f"demand_{name}": int16(power[i]) != 0 for name, i in _DEMANDS.items() if i < len(power)})
    return out


def _alarm_code(pages: Pages):
    code = pages[OP_ALARMS].keyed["get_alarmas"]
    return None if code in ("", "N") else code


def _alarm_status(pages: Pages):
    return "ok" if _alarm_code(pages) is None else "alarm"


# ---- the map ----

def _src(ops, fn, write=None, attrs=None, **meta) -> dict:
    """ops: pages the value needs; fn(pages): the value; write: (data type, address) for op 2011 / 2012;
    attrs(pages): extra state attributes; meta: entity metadata that differs from api.MAPPING (min, max...)."""
    entry = {"ops": tuple(ops), "fn": fn, "meta": meta}
    if write is not None:
        entry["write"] = write
    if attrs is not None:
        entry["attrs"] = attrs
    return entry


def _live(op, index, decode=temperature, write=None, **meta):
    return _src((op,), at(op, index, decode), write=write, **meta)


def _setting(op, key, decode=tenths, write=None, **meta):
    return _src((op,), keyed(op, key, decode), write=write, **meta)


_POWER_OPS = (OP_POWER,)

G2_SOURCES: dict[str, dict] = {
    # op 2148
    "t_outdoor": _live(OP_MAIN, 21),
    "t_production_in": _live(OP_MAIN, 19),         # TRC: production water back from the building
    "t_production_out": _live(OP_MAIN, 22),        # TIC: production water to the building
    "t_brine_out": _live(OP_MAIN, 23),             # TIP: brine to the ground loop (G1: "Brine supply temperature")
    "t_brine_in": _live(OP_MAIN, 24),              # TRP: brine back from the ground loop ("Brine return temperature")
    "p_output": _live(OP_MAIN, 18, tenths),        # PCC: production circuit pressure
    "p_brine": _live(OP_MAIN, 20, tenths),         # PCP: brine circuit pressure
    "pump_production": _live(OP_MAIN, 16, tenths),  # per mille in tenths -> %; ecoAIR web UI: circuit pump
    "pump_brine": _live(OP_MAIN, 17, tenths),      # not in any source: next to the production pump in PR #21 data
    "working_mode": _src((OP_MAIN, OP_POWER), _working_mode, attrs=_working_mode_attrs),
    # op 2149
    "power_heating": _src(_POWER_OPS, _power(1)),
    "power_cooling": _src(_POWER_OPS, _power(2)),
    "power_electric": _src(_POWER_OPS, _electric_power),
    "power_output": _src(_POWER_OPS, _power_output),
    "cop": _src(_POWER_OPS, lambda pages: _ratio(_power(1), pages)),
    "eer": _src(_POWER_OPS, lambda pages: _ratio(_power(2), pages)),
    "pf": _src(_POWER_OPS, lambda pages: _ratio(_power_output, pages)),
    # op 2151
    "t_dg1_heating_setpoint": _live(OP_TANKS, 0),
    "t_sg2_heating_setpoint": _live(OP_TANKS, 1),
    "t_sg3_heating_setpoint": _live(OP_TANKS, 2),
    "t_sg4_heating_setpoint": _live(OP_TANKS, 3),
    "t_sg5_heating_setpoint": _live(OP_TANKS, 4),
    "t_dg1_cooling_setpoint": _live(OP_TANKS, 15),
    "t_sg2_cooling_setpoint": _live(OP_TANKS, 16),
    "t_sg3_cooling_setpoint": _live(OP_TANKS, 17),
    "t_sg4_cooling_setpoint": _live(OP_TANKS, 18),
    "t_sg5_cooling_setpoint": _live(OP_TANKS, 19),
    "t_heating": _live(OP_TANKS, 20),              # heating buffer tank
    "t_buffer_heating_setpoint": _live(OP_TANKS, 21),
    "number_buffer_heating_start_dt": _live(OP_TANKS, 22, tenths, write=(R, 6148), min=0.5, max=10),  # OIC
    "t_cooling": _live(OP_TANKS, 23),              # cooling buffer tank
    "t_buffer_cooling_setpoint": _live(OP_TANKS, 24),
    "number_buffer_cooling_start_dt": _live(OP_TANKS, 25, tenths, write=(R, 6208), min=0.5, max=10),  # OIF
    "number_dhw_setpoint": _live(OP_TANKS, 26, temperature, write=(R, 6106), min=25, max=80),
    "number_dhw_dt_start": _live(OP_TANKS, 27, tenths, write=(R, 6105), min=2, max=20),
    "t_dhw": _live(OP_TANKS, 28),
    # op 1079
    "alarm_code": _src((OP_ALARMS,), _alarm_code),
    "alarm_status": _src((OP_ALARMS,), _alarm_status),
    # energy
    "energy_heating_today": _src((OP_TODAY,), _energy(OP_TODAY, "D", "H")),
    "energy_cooling_today": _src((OP_TODAY,), _energy(OP_TODAY, "D", "AC", "PC")),
    "energy_dhw_today": _src((OP_TODAY,), _energy(OP_TODAY, "D", "D")),
    "energy_electric_today": _src((OP_TODAY, OP_POWER), _energy(OP_TODAY, "D", "E", pumps=True)),
    "energy_heating_month": _src((OP_MONTH,), _energy(OP_MONTH, "M", "H")),
    "energy_cooling_month": _src((OP_MONTH,), _energy(OP_MONTH, "M", "AC", "PC")),
    "energy_dhw_month": _src((OP_MONTH,), _energy(OP_MONTH, "M", "D")),
    "energy_electric_month": _src((OP_MONTH, OP_POWER), _energy(OP_MONTH, "M", "E", pumps=True)),
    "pf_month": _src((OP_MONTH, OP_POWER), _spf_month),
    # settings pages (written with the addresses of easynet-web)
    "number_dhw_htr_set": _setting(OP_DHW, "ATSH", temperature, write=(R, 6104), min=0, max=70),
    "switch_dhw": _setting(OP_DHW_FLAGS, "AEU", flag, write=(C, 1524)),
    "switch_legionella": _setting(OP_DHW_FLAGS, "LE", flag, write=(C, 1527)),
    "number_heating_stop_temperature": _setting(OP_HEATING_CURVE, "TCC", write=(R, 6159), min=-20, max=40),
    "switch_heating": _setting(OP_HEATING, "ECU", flag, write=(C, 1552)),
    "switch_cooling": _setting(OP_COOLING, "ERU", flag, write=(C, 1568)),
    "select_main_state": _setting(OP_SYSTEM, "KO", int16, write=(R, 6100)),
    "program_mode": _setting(OP_SYSTEM, "OPK", lambda raw: PROGRAM_MODE.get(int16(raw))),
    "button_reset_alarms": _src((), lambda pages: None, write=(R, ALARM_RESET_REGISTER)),
}

_T = {"data_type": R, "type": "custom", "g2_only": True, "optional": True}

# keys that only G2 has (metadata as in api.MAPPING; never created on G1)
G2_ONLY_MAPPING: dict[str, dict] = {
    "t_production_out": {**_T, "entity_type": "temperature"},
    "t_sg5_heating_setpoint": {**_T, "entity_type": "temperature", "enabled_default": False},
    "t_sg5_cooling_setpoint": {**_T, "entity_type": "temperature", "enabled_default": False},
    "t_sg3_heating_setpoint": {**_T, "entity_type": "temperature", "enabled_default": False},
    "t_sg4_heating_setpoint": {**_T, "entity_type": "temperature", "enabled_default": False},
    "alarm_code": {**_T, "entity_type": "text"},
    "energy_heating_today": {**_T, "entity_type": "energy_total"},
    "energy_cooling_today": {**_T, "entity_type": "energy_total"},
    "energy_dhw_today": {**_T, "entity_type": "energy_total"},
    "energy_electric_today": {**_T, "entity_type": "energy_total"},
    "energy_dhw_month": {**_T, "entity_type": "energy_total"},
}

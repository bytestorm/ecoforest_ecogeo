import json
import re
from pathlib import Path

import pytest
from pyecoforest.exceptions import EcoforestConnectionError, EcoforestError

from custom_components.ecoforest_ecogeo.overrides import api as api_mod
from custom_components.ecoforest_ecogeo.overrides.api import EcoGeoApi, MAPPING
from custom_components.ecoforest_ecogeo.overrides.api_types import DataTypes, Operations
from custom_components.ecoforest_ecogeo.overrides.registers import OPTIONAL_REQUESTS, addresses_of

BASE = Path(__file__).resolve().parents[1] / "custom_components" / "ecoforest_ecogeo"


class FakeApi(EcoGeoApi):
    """EcoGeoApi with the HTTP layer replaced by a dict of registers/coils."""

    def __init__(self, registers=None, coils=None, fail=()):
        super().__init__("http://x/", "u", "p")
        self.registers = registers or {}
        self.coils = coils or {}
        self.fail = set(fail)
        self.writes = []
        self.reads = []
        self.spans = []  # (op, address, length) of every read

    def covering(self, address, op=2002):
        """How many reads covered `address`."""
        return sum(1 for o, a, n in self.spans if o == op and a <= address < a + n)

    async def _request(self, data=None):
        op, addr, num = data["idOperacion"], data["dir"], data["num"]
        if op in (Operations.Get[DataTypes.Coil], Operations.Get[DataTypes.Register]):
            if self.fail & set(range(addr, addr + num)):
                raise EcoforestError("-5")  # like a firmware without one of the addresses: the whole read fails
            self.reads.append((op, addr))
            self.spans.append((op, addr, num))
            src, default = (self.coils, "0") if op == 2001 else (self.registers, "0000")
            return [src.get(a, default) for a in range(addr, addr + num)]
        self.writes.append(data)
        return []


@pytest.fixture(autouse=True)
def _no_retry_pause(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)


def regs(**kw):
    r = {5323 + i: f"{v:04x}" for i, v in enumerate([2, 3, 4, 5, 6, 7])}
    r.update({k: v for k, v in kw.items()})
    return r


@pytest.mark.asyncio
async def test_existing_entities_unchanged():
    api = FakeApi(registers={**regs(), 200: "0160", 5082: "0258"})
    dev = await api.get()
    assert dev.state["t_heating"] == 35.2
    assert dev.state["power_electric"] == 600


@pytest.mark.asyncio
async def test_new_registers_and_state_texts():
    api = FakeApi(
        registers={**regs(), 5220: "0002", 5002: "0bb8", 4: "00c8", 5093: "000e", 5094: "001e", 5095: "0018", 5096: "000b", 5097: "001a"},
        coils={128: "1", 127: "0", 53: "1"},
    )
    dev = await api.get()
    assert dev.state["select_hp_state"] == 2
    assert dev.state["compressor_rpm"] == 3000
    assert dev.state["t_production_in"] == 20.0
    assert dev.state["season_mode"] == "winter"
    assert dev.state["switch_bms_onoff"] is True
    assert dev.state["device_clock"] == "2026-11-24 14:30"
    assert dev.state["select_demand_dg1"] == 0


@pytest.mark.asyncio
async def test_unreadable_optional_block_is_skipped_then_given_up():
    api = FakeApi(registers=regs(), fail={5220})
    dev = await api.get()
    assert dev.state["select_hp_state"] is None
    assert dev.state["power_electric"] == 0
    assert "select_hp_state" in dev.unavailable
    for _ in range(5):
        await api.get()
    # tried MAX_OPTIONAL_FAILURES times, then left alone until the next slow poll
    assert api._failures[(DataTypes.Register, 5220)] == api_mod.MAX_OPTIONAL_FAILURES


@pytest.mark.asyncio
async def test_optional_block_that_stops_answering_goes_unavailable_and_comes_back():
    """Review: a block read once and then failing must not freeze its last values until a restart."""
    api = FakeApi(registers={**regs(), 5220: "0002"})
    api.slow_every = 4
    dev = await api.get()                                # cycle 0: read
    assert dev.state["select_hp_state"] == 2 and "select_hp_state" not in dev.unavailable
    api.fail.add(5220)
    for _ in range(api_mod.MAX_OPTIONAL_FAILURES - 1):   # cycles 1, 2: last values kept
        dev = await api.get()
        assert dev.state["select_hp_state"] == 2
    dev = await api.get()                                # cycle 3: third failure -> values dropped
    assert dev.state["select_hp_state"] is None and "select_hp_state" in dev.unavailable
    api.reads.clear()
    await api.get()                                      # cycle 4 = slow poll: tried again
    assert (2002, 5220) not in api.reads                 # still failing (FakeApi raises before logging)
    api.fail.discard(5220)
    for _ in range(api.slow_every):                      # next slow poll reads it again
        dev = await api.get()
    assert dev.state["select_hp_state"] == 2 and "select_hp_state" not in dev.unavailable


@pytest.mark.asyncio
async def test_only_blocks_of_enabled_entities_are_read():
    api = FakeApi(registers=regs())
    api.wanted = {"select_hp_state", "power_electric"}
    await api.get()
    assert api.covering(5220) == 1
    assert api.covering(134) == 0 and api.covering(2000) == 0 and api.covering(7002) == 0
    assert api.covering(5093) == 0  # device clock: nothing wanted there
    # a merged read with a required part is made anyway (5144-5185 holds required 5185): no extra request
    api2 = FakeApi(registers=regs())
    api2.wanted = {"number_bus_pool_setpoint", "season_mode"}
    await api2.get()
    assert api2.covering(134) == 1 and api2.covering(127, op=2001) == 1  # 134 is read in the 132-157 span
    assert api2.covering(5280) == 0 and api2.covering(5002) == 0


def test_parse_variants_and_errors():
    api = FakeApi()
    assert api._parse("error_geo_get_reg=0\ndir=1&num=2&00ff&0100") == ["dir=1", "num=2", "00ff", "0100"]
    assert api._parse("error_geo_get_reg=0\n1&dir=1&num=2&00ff&0100")[-2:] == ["00ff", "0100"]
    with pytest.raises(EcoforestError):
        api._parse("error_geo_get_reg=-4\n-4")


class RawApi(EcoGeoApi):
    """Returns canned raw reply tokens to _load_data."""

    def __init__(self, replies):
        super().__init__("http://x/", "u", "p")
        self.replies = list(replies)

    async def _request(self, data=None):
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.mark.asyncio
async def test_load_data_validates_and_retries(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    ok = await RawApi([EcoforestError("-4"), ["dir=1", "num=2", "0001", "00ff"]])._load_data(1, 2, 2002)
    assert ok == {1: "0001", 2: "00ff"}
    with pytest.raises(EcoforestError):
        await RawApi([["num=2", "0001"]] * 3)._load_data(1, 2, 2002)  # too short / not hex
    with pytest.raises(EcoforestError):
        await RawApi([["x", "zz", "0001"]] * 3)._load_data(1, 2, 2002)
    # -5 (busy) twice, then a good answer: the third attempt wins
    ok = await RawApi([EcoforestError("-5"), EcoforestError("-5"), ["0007"]])._load_data(9, 1, 2002)
    assert ok == {9: "0007"}


@pytest.mark.asyncio
async def test_slow_blocks_polled_every_n_cycles():
    api = FakeApi(registers=regs())
    await api.get()
    first = api.covering(5093)  # device clock: the only slow register block left (#31/#32)
    await api.get()
    assert api.covering(5093) == first == 1


@pytest.mark.asyncio
async def test_missing_probe_stays_none():
    api = FakeApi(registers={**regs(), 11: "f830"})  # -2000/10 -> -200.0? use -9999 -> -999.9
    api.registers[11] = f"{(-9999) & 0xFFFF:04x}"
    dev = await api.get()
    assert dev.state["t_outdoor"] is None


@pytest.mark.asyncio
async def test_writes():
    api = FakeApi(registers=regs())
    await api.turn_switch("switch_bms_onoff", True)
    assert api.writes[-1] == {"idOperacion": 2011, "dir": 53, "num": 1, 1: 1}
    await api.set_numeric_value("number_bus_heating_dg1_setpoint", 35)
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 135, "num": 1, "015e": "015e"}
    await api.set_numeric_value("number_dhw_setpoint", 48.3)  # 48.3*10 = 482.99999 without rounding
    assert api.writes[-1]["dir"] == 17 and "01e3" in api.writes[-1]
    await api.set_raw_value("select_bus_program", 2)
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 5221, "num": 1, "0002": "0002"}


@pytest.mark.asyncio
async def test_write_guards():
    api = FakeApi(registers=regs())
    with pytest.raises(ValueError):
        await api.set_numeric_value("number_bus_heating_dg1_setpoint", 90)
    with pytest.raises(ValueError):
        await api.set_raw_value("select_bus_program", 9)
    with pytest.raises(Exception):
        await api.turn_switch("t_outdoor", True)  # a sensor is not writable
    with pytest.raises(Exception):
        await api.set_numeric_value("season_mode", 1)
    assert api.writes == []


def test_negative_values():
    api = FakeApi()
    assert api.convert_to_ecoforest_int(-5.5) == "ffc9"
    assert api.parse_ecoforest_int("ffc9") == -55
    assert api.parse_ecoforest_int("8000") == -32768


def test_every_key_has_a_translation_and_unique_addresses():
    for lang in ("en", "it"):
        tr = json.loads((BASE / "translations" / f"{lang}.json").read_text())
        have = {k for p in tr["entity"].values() for k in p}
        assert set(MAPPING) <= have, (lang, set(MAPPING) - have)
    # no two read-only sensors on the same register/coil
    seen = {}
    for k, d in MAPPING.items():
        if d["type"] == "custom" or d["entity_type"] in ("switch", "select", "button") or d.get("is_number"):
            continue
        key = (d["data_type"], d["address"])
        assert key not in seen, (k, seen[key])
        seen[key] = k


def test_every_mapped_address_is_covered_by_a_request():
    covered = {DataTypes.Coil: set(), DataTypes.Register: set()}
    for dt in covered:
        for r in api_mod.REQUESTS[dt] + OPTIONAL_REQUESTS[dt]:
            covered[dt].update(range(r["address"], r["address"] + r["length"]))
    for k, d in MAPPING.items():
        if d["type"] != "custom":
            assert d["address"] in covered[d["data_type"]], k


def test_key_of_unique_id():
    from custom_components.ecoforest_ecogeo.overrides.api import key_of_unique_id
    assert key_of_unique_id("ec_b_x_hp_state") is None  # removed: duplicate of select_hp_state
    assert key_of_unique_id("ec_b_x_select_hp_state") == "select_hp_state"
    assert key_of_unique_id("alias_t_dhw") == "t_dhw"
    assert key_of_unique_id("alias_t_dhw_start") == "t_dhw_start"
    assert key_of_unique_id("nonsense") is None


def test_writable_entities_are_not_also_created_as_sensors():
    """Number/switch/select definitions with entity_category config cannot be sensors (HA refuses)."""
    from custom_components.ecoforest_ecogeo import sensor  # noqa: F401  (imports with real HA)
    import inspect
    assert 'not definition.get("writable")' in inspect.getsource(sensor.async_setup_entry)
    # the original three numbers keep their historical read-only sensor twin
    for key in ("number_dhw_setpoint", "number_dhw_dt_start", "number_dhw_htr_set"):
        assert not MAPPING[key].get("writable")


@pytest.mark.asyncio
async def test_power_output_follows_season_and_labels():
    base = {**regs(), 5083: f"{4365:04x}", 5185: f"{3800:04x}"}
    winter = await FakeApi(registers=base, coils={128: "1"}).get()
    assert winter.state["power_heating"] == 4365 and winter.state["power_cooling"] == 3800
    assert winter.state["power_output"] == 4365  # not 8165 anymore
    summer = await FakeApi(registers=base, coils={127: "1"}).get()
    assert summer.state["power_output"] == 3800
    # summer with HTR recovery: PF 12.0 x 480 W = 5760 W > evaporation 3800 W
    htr = await FakeApi(registers={**base, 5082: f"{480:04x}", 31: f"{120:04x}"}, coils={127: "1"}).get()
    assert htr.state["power_output"] == 5760
    # summer without recovery: PF ~ EER, within 3 % -> exact evaporation value
    nohtr = await FakeApi(registers={**base, 5082: f"{480:04x}", 31: f"{80:04x}"}, coils={127: "1"}).get()
    assert nohtr.state["power_output"] == 3800
    # winter with recovery (PF clearly above COP): 9.0 x 480 = 4320 > base 3000
    w_htr = await FakeApi(registers={**base, 5083: f"{3000:04x}", 5082: f"{480:04x}", 31: f"{90:04x}"}, coils={128: "1"}).get()
    assert w_htr.state["power_output"] == 4320
    # winter without recovery: PF x P within 3 % of the exact value -> keep the exact measurement
    w = await FakeApi(registers={**base, 5083: f"{4365:04x}", 5082: f"{480:04x}", 31: f"{91:04x}"}, coils={128: "1"}).get()
    assert w.state["power_output"] == 4365
    unknown = await FakeApi(registers=base).get()
    assert unknown.state["power_output"] == 4365
    assert winter.state["season_mode"] == "winter"


@pytest.mark.asyncio
async def test_program_mode_is_read_only_and_translated():
    api = FakeApi(registers={**regs(), 5024: "0002"})
    dev = await api.get()
    assert dev.state["program_mode"] == "auto"
    with pytest.raises(Exception):
        await api.set_raw_value("program_mode", 1)  # not writable
    assert api.writes == []
    for lang in ("en", "it"):
        tr = json.loads((BASE / "translations" / f"{lang}.json").read_text())
        assert set(tr["entity"]["sensor"]["season_mode"]["state"]) == {"none", "winter", "summer"}
        assert set(tr["entity"]["sensor"]["program_mode"]["state"]) == {"winter", "summer", "auto", "mixed", "remote"}


def test_stale_registry_entries():
    from custom_components.ecoforest_ecogeo.overrides.api import is_stale_registry_entry as stale
    assert stale("sensor", "x_number_bus_pool_setpoint")          # sensor twin of a writable number
    assert stale("sensor", "x_number_surplus_activation_setpoint")
    assert stale("select", "x_select_program_mode")               # key no longer exists
    assert not stale("number", "x_number_bus_pool_setpoint")
    assert not stale("sensor", "x_number_dhw_setpoint")           # original twin is kept
    assert not stale("sensor", "x_t_outdoor")
    assert not stale("select", "x_select_bus_program")
    assert not stale("sensor", "x_program_mode")


@pytest.mark.asyncio
async def test_compressor_limits_and_no_surplus_entities():
    api = FakeApi(registers={**regs(), 175: f"{400:04x}"})
    dev = await api.get()
    assert dev.state["number_night_compressor_limit"] == 40.0
    # no effect without an e-manager (08/12/2026): not mapped, and their blocks are not read any more
    for gone in ("switch_surplus_control", "switch_consumption_limit_control",
                 "number_surplus_activation_setpoint", "number_consumption_limit_setpoint"):
        assert gone not in MAPPING
    assert not {(2002, 2000), (2002, 7002)} & set(api.reads)
    await api.set_numeric_value("number_night_compressor_limit", 45)
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 175, "num": 1, "01c2": "01c2"}
    with pytest.raises(ValueError):
        await api.set_numeric_value("number_night_compressor_limit", 10)


@pytest.mark.asyncio
async def test_monthly_energy_and_year_totals():
    # November (month 11): heating 370, cooling 0, electric 61 kWh; other months heating 100
    r = {**regs(), 5096: f"{11:04x}", 5097: f"{26:04x}"}
    for m in range(12):
        r[5144 + m] = f"{(370 if m == 10 else 100):04x}"
        r[5156 + m] = f"{0:04x}"
        r[5168 + m] = f"{(61 if m == 10 else 20):04x}"
    dev = await FakeApi(registers=r).get()
    assert "energy_condensation_11" not in dev.state  # history is now in the attributes
    assert dev.state["energy_heating_month"] == 370
    assert dev.state["energy_cooling_month"] == 0
    assert dev.state["energy_electric_month"] == 61
    assert dev.state["energy_heating_year"] == 1100 + 370
    assert dev.state["energy_electric_year"] == 61 + 220
    assert dev.state["pf_year"] == round(1470 / 281, 1)
    assert dev.state["pf_month"] == round(370 / 61, 1)
    history = dev.attributes["energy_heating_month"]
    assert list(history)[0] == "2025-12" and list(history)[-1] == "2026-11"
    assert history["2026-11"] == 370 and history["2025-12"] == 100 and len(history) == 12
    assert dev.attributes["energy_electric_month"]["2026-11"] == 61
    assert dev.attributes["pf_month"]["2026-11"] == round(370 / 61, 1)


@pytest.mark.asyncio
async def test_night_band():
    r = {**regs(), 5127: "0017", 5128: "0000", 5129: "0009", 5130: "001e"}
    dev = await FakeApi(registers=r, coils={104: "1"}).get()
    assert dev.state["night_band"] == "23:00-09:30"
    dev = await FakeApi(registers=r, coils={104: "0"}).get()
    assert dev.state["night_band"] == "off"


@pytest.mark.asyncio
async def test_dump_is_read_only_and_tolerates_errors(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    api = FakeApi(registers={**regs(), 175: "0190", 5082: "01e0"}, coils={53: "1"}, fail={31})
    out = await api.dump(ranges={DataTypes.Register: [(1, 60), (175, 1), (5082, 1)], DataTypes.Coil: [(50, 5)]}, chunk=30, pause=0)
    assert out["registers"][175] == {"hex": "0190", "value": 400}
    assert out["registers"][5082]["value"] == 480
    assert out["coils"][53] == "1"
    assert any("reg 31/30" in e for e in out["errors"])
    assert api.writes == []


@pytest.mark.asyncio
async def test_alarm_status_from_coil_50():
    ok = await FakeApi(registers=regs(), coils={50: "1"}).get()
    bad = await FakeApi(registers=regs(), coils={50: "0"}).get()
    assert ok.state["alarm_status"] == "ok" and bad.state["alarm_status"] == "alarm"


@pytest.mark.asyncio
async def test_htr_active_from_coil_129():
    on = await FakeApi(registers=regs(), coils={129: "1"}).get()
    off = await FakeApi(registers=regs(), coils={129: "0"}).get()
    assert on.state["htr_active"] == "on" and off.state["htr_active"] == "off"


def test_whole_domestic_table_is_mapped():
    """Every address of the 2023 domestic table (pp. 8-10) is read by some entity."""
    analog = [*range(1, 9), 11, 13, 14, 15, 29, 30, 31, 94, 132, 133, *range(134, 144), *range(176, 180),
              *range(186, 190), 194, 195, 196, *range(198, 204)]
    # 2000/2001 and 7002/7003 (surplus, consumption limit) left out on purpose: no effect without an e-manager
    integer = [5002, 5004, 5005, *range(5080, 5084), *range(5093, 5098), *range(5144, 5180), 5185,
               *range(5220, 5228), 5281, 5282, 5285, 5286, 5287]
    boolean = [50, 53, 127, 128]
    regs_mapped, coils_mapped = set(), set()
    for d in MAPPING.values():
        for dt, addrs in addresses_of(d):
            (regs_mapped if dt == DataTypes.Register else coils_mapped).update(addrs)
    assert set(analog + integer) <= regs_mapped, sorted(set(analog + integer) - regs_mapped)
    assert set(boolean) <= coils_mapped, sorted(set(boolean) - coils_mapped)


@pytest.mark.asyncio
async def test_slow_blocks_follow_slow_every():
    api = FakeApi(registers=regs())
    api.slow_every = 3
    for _ in range(6):
        await api.get()
    assert api.covering(5093) == 2  # polls 1 and 4


@pytest.mark.asyncio
async def test_live_values_are_read_every_poll():
    api = FakeApi(registers=regs())
    api.slow_every = 100
    for _ in range(3):
        await api.get()
    for addr in (5002, 94, 132, 202, 5220, 186, 120, 5127):  # rpm, condensation T, superheat, EER, state,
        assert api.covering(addr) == 3, addr                   # BUS thermostat T, SG3 setpoint, night band
    assert api.covering(5093) == 1  # device clock: slow


@pytest.mark.asyncio
async def test_requests_to_the_gateway_are_serialized(monkeypatch):
    import asyncio
    from pyecoforest.api import EcoforestApi
    running = {"now": 0, "max": 0}

    async def slow(self, data=None):
        running["now"] += 1
        running["max"] = max(running["max"], running["now"])
        await asyncio.sleep(0.01)
        running["now"] -= 1
        return ["0000"]

    monkeypatch.setattr(EcoforestApi, "_request", slow)
    api = EcoGeoApi("http://x/", "u", "p")
    await asyncio.gather(*(api._request({"a": i}) for i in range(5)))
    assert running["max"] == 1


class BusyApi(FakeApi):
    """FakeApi whose register block at `busy` answers -5 while `busy_left` > 0."""

    def __init__(self, *a, busy=None, **kw):
        super().__init__(*a, **kw)
        self.busy = busy
        self.busy_left = 0

    async def _request(self, data=None):
        if data["dir"] == self.busy and data["idOperacion"] == 2002 and self.busy_left > 0:
            self.busy_left -= 1
            raise EcoforestError("bad response: error_geo_get_reg=-5")
        return await super()._request(data)


@pytest.mark.asyncio
async def test_required_block_busy_keeps_last_values(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    api = BusyApi(registers={**regs(), 200: "0160"}, busy=194)
    assert (await api.get()).state["t_heating"] == 35.2
    api.registers[200] = "0170"
    api.busy_left = api_mod.RETRIES  # the merged read 194-220 fails: its parts are read one by one
    assert (await api.get()).state["t_heating"] == 36.8
    api.registers[200] = "0180"
    api.busy_left = 2 * api_mod.RETRIES  # merged read and fallback fail: one whole poll
    assert (await api.get()).state["t_heating"] == 36.8  # last value kept, no error
    assert (await api.get()).state["t_heating"] == 38.4  # next poll reads again
    api.busy_left = 10_000
    for _ in range(api_mod.MAX_STALE_POLLS):
        await api.get()
    with pytest.raises(EcoforestError):
        await api.get()


@pytest.mark.asyncio
async def test_required_block_busy_without_previous_values_fails(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    api = BusyApi(registers=regs(), busy=194)
    api.busy_left = 2 * api_mod.RETRIES
    with pytest.raises(EcoforestError):
        await api.get()


@pytest.mark.asyncio
async def test_registers_found_with_the_dumps():
    api = FakeApi(registers={
        **regs(), 5062: "0003", 5065: "0136", 5066: "00fd", 214: "01a4", 215: "0105", 58: "0019",
        97: "0105", 5033: "01c4", 5034: "01e2", 5210: "03d4", 5280: "000f", 5296: "0064", 5138: "8840",
    })
    dev = await api.get()
    s = dev.state
    assert s["working_mode"] == "heating"
    assert s["t_buffer_heating_stop"] == 31.0
    assert s["t_buffer_heating_setpoint"] == 26.1
    assert s["number_buffer_heating_start_dt"] == 2.5
    assert s["t_dg1_heating_setpoint"] == 26.1
    assert s["t_sg2_heating_setpoint"] == 25.3
    assert s["sg2_regulation"] == 98.0
    assert s["t_dhw_setpoint_effective"] == 42.0
    # user 29/11 23:45, gateway web page with the compressor off: production pump 30 % = 5033 -> swapped
    assert s["pump_production"] == 45.2
    assert s["pump_brine"] == 48.2
    assert s["startup_countdown"] == 15
    assert s["ground_ratio"] == 100
    assert "status_bits" not in s
    assert dev.attributes["working_mode"]["status_bits_5138"] == "0x8840"
    assert dev.attributes["working_mode"]["heating_demand"] is True and dev.attributes["working_mode"]["htr"] is False
    for key in ("t_buffer_heating_setpoint", "pump_brine", "sg2_regulation"):
        assert MAPPING[key]["enabled_default"] is True


@pytest.mark.asyncio
async def test_working_mode():
    async def mode(state, coils):
        return (await FakeApi(registers={**regs(), 5062: f"{state:04x}"}, coils=coils).get()).state["working_mode"]
    assert await mode(0, {58: "1"}) == "off"
    assert await mode(1, {}) == "starting"
    assert await mode(3, {58: "1", 128: "1"}) == "dhw"
    assert await mode(3, {128: "1"}) == "heating"
    assert await mode(3, {127: "1"}) == "cooling"


@pytest.mark.asyncio
async def test_all_zero_block_keeps_last_values():
    api = FakeApi(registers={**regs(), 8: "0261", 11: "0037", 17: "01f4"})
    dev = await api.get()
    assert dev.state["t_dhw"] == 60.9
    saved = dict(api.registers)
    for a in range(1, 32):
        api.registers[a] = "0000"  # glitch: the whole 1/31 block reads 0
    dev = await api.get()
    assert dev.state["t_dhw"] == 60.9 and dev.state["t_outdoor"] == 5.5
    api.registers = saved
    dev = await api.get()
    assert dev.state["t_dhw"] == 60.9


@pytest.mark.asyncio
async def test_all_zero_block_accepted_without_previous_values_and_for_short_blocks():
    api = FakeApi(registers=regs())  # first reading all zeros: nothing to compare with, accepted
    dev = await api.get()
    assert dev.state["t_dhw"] == 0.0
    api = FakeApi(registers={**regs(), 5033: "0189", 5034: "021e"})
    await api.get()
    api.registers[5033] = api.registers[5034] = "0000"  # pumps stopping: short block, real zeros
    assert (await api.get()).state["pump_brine"] == 0.0


@pytest.mark.asyncio
async def test_working_mode_htr():
    dev = await FakeApi(registers={**regs(), 5062: "0003"}, coils={128: "1", 129: "1"}).get()
    assert dev.state["working_mode"] == "heating_htr"


@pytest.mark.asyncio
async def test_night_band_writes():
    import datetime
    api = FakeApi(registers={**regs(), 5127: "0017", 5128: "0000", 5129: "0009", 5130: "0000"}, coils={104: "1"})
    dev = await api.get()
    assert dev.state["time_night_band_start"] == datetime.time(23, 0)
    assert dev.state["time_night_band_end"] == datetime.time(9, 0)
    assert dev.state["switch_night_band"] is True
    await api.set_time("time_night_band_end", 9, 5)
    assert api.writes[-2] == {"idOperacion": 2012, "dir": 5129, "num": 1, "0009": "0009"}
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 5130, "num": 1, "0005": "0005"}
    await api.turn_switch("switch_night_band", False)
    assert api.writes[-1] == {"idOperacion": 2011, "dir": 104, "num": 1, 0: 0}
    with pytest.raises(ValueError):
        await api.set_time("time_night_band_start", 24, 0)


@pytest.mark.asyncio
async def test_bms_block_back_to_all_zeros_is_read():
    """Regression: writing "keyboard" (0) to 5220 must show keyboard, not the previous "off"."""
    api = FakeApi(registers={**regs(), 5220: "0001"})
    assert (await api.get()).state["select_hp_state"] == 1
    await api.set_raw_value("select_hp_state", 0)
    api.registers[5220] = "0000"
    dev = await api.get()
    assert dev.state["select_hp_state"] == 0



def _hex(v):
    return f"{v & 0xFFFF:04x}"


@pytest.mark.asyncio
async def test_curves_offsets_and_user_settings():
    import datetime
    values = {34: 200, 35: -50, 36: 290, 73: 378, 37: 278, 60: 350, 61: -50, 62: 200, 54: 170, 63: 160,
              64: 135, 65: 240, 66: 340, 5140: 2, 5141: 2, 5058: 1, 95: 120, 96: 260, 5180: 5, 22: 220,
              72: 600, 5060: 12, 5139: 50, 98: 170, 216: 170}
    api = FakeApi(registers={**regs(), **{a: _hex(v) for a, v in values.items()}},
                  coils={118: "1", 125: "1", 119: "0", 76: "1", 113: "1"})
    s = (await api.get()).state
    assert s["select_heating_curve_type_dg1"] is True and s["select_cooling_curve_type_dg1"] is False
    assert s["number_heating_curve_outdoor_dg1"] == -5.0
    assert s["number_heating_curve_flow_dg1"] == 29.0 and s["number_heating_curve_room_dg1"] == 20.0
    assert s["number_heating_fixed_flow_dg1"] == 37.8 and s["number_heating_fixed_flow_sg2"] == 35.0
    assert s["number_cooling_fixed_flow_dg1"] == 17.0
    assert s["number_cooling_curve_flow_low_outdoor_dg1"] == 16.0
    assert s["number_cooling_curve_flow_high_outdoor_dg1"] == 13.5
    assert s["number_cooling_curve_outdoor_low_dg1"] == 24.0 and s["number_cooling_curve_outdoor_high_dg1"] == 34.0
    assert s["select_heating_offset_dg1"] == 2 and s["select_main_state"] == 1
    assert s["number_season_winter_temperature"] == 12.0 and s["number_season_change_time"] == 5
    assert s["number_heating_stop_temperature"] == 22.0 and s["number_legionella_temperature"] == 60.0
    assert s["time_legionella"] == datetime.time(12, 50)
    assert s["switch_legionella"] is True and s["switch_legionella_saturday"] is True
    assert s["t_dg1_cooling_setpoint"] == 17.0 and s["t_buffer_cooling_setpoint"] == 17.0
    for key in ("select_heating_offset_sg3", "number_heating_curve_flow_sg4", "t_sg3_cooling_setpoint"):
        assert MAPPING[key]["enabled_default"] is False, key
    assert MAPPING["select_heating_offset_sg2"]["enabled_default"] is True


@pytest.mark.asyncio
async def test_coil_select_int_number_and_split_time_writes():
    api = FakeApi(registers=regs())
    await api.set_raw_value("select_heating_curve_type_dg1", False)
    assert api.writes[-1] == {"idOperacion": 2011, "dir": 118, "num": 1, 0: 0}
    await api.set_numeric_value("number_season_change_time", 6)
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 5180, "num": 1, "0006": "0006"}
    await api.set_numeric_value("number_heating_curve_outdoor_dg1", -7.5)
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 35, "num": 1, "ffb5": "ffb5"}
    await api.set_raw_value("select_heating_offset_dg1", 4)
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 5140, "num": 1, "0004": "0004"}
    await api.set_time("time_legionella", 13, 5)
    assert api.writes[-2]["dir"] == 5060 and api.writes[-1] == {"idOperacion": 2012, "dir": 5139, "num": 1, "0005": "0005"}
    with pytest.raises(ValueError):
        await api.set_raw_value("select_heating_offset_dg1", 5)
    with pytest.raises(ValueError):
        await api.set_numeric_value("number_legionella_temperature", 50)


@pytest.mark.asyncio
async def test_write_to_slow_setting_is_shown_at_once():
    """Review finding: the re-read after a write skipped slow blocks, so the old value came back for ~5 min."""
    api = FakeApi(registers={**regs(), 5180: "0005"}, coils={118: "1"})
    await api.get()  # first poll reads the slow blocks
    await api.get()  # second poll: slow blocks not due
    api.coils[118] = "0"  # what the device holds after the write
    dev = await api.set_raw_value("select_heating_curve_type_dg1", False)
    assert dev.state["select_heating_curve_type_dg1"] is False
    api.registers[5180] = "0007"
    dev = await api.set_numeric_value("number_season_change_time", 7)
    assert dev.state["number_season_change_time"] == 7


@pytest.mark.asyncio
async def test_disabled_sg3_sg4_blocks_are_not_read():
    from custom_components.ecoforest_ecogeo.overrides.registers import OPTIONAL_REQUESTS as OR
    api = FakeApi(registers=regs())
    api.wanted = {k for k, d in MAPPING.items() if d.get("enabled_default", True)}
    await api.get()
    read = set(api.reads)
    assert (2002, 109) not in read and (2001, 29) not in read and (2001, 42) not in read
    assert (2001, 31) not in read


@pytest.mark.asyncio
async def test_legionella_day_select():
    api = FakeApi(registers=regs(), coils={113: "1"})
    api.slow_every = 1  # read the (slow) day coils on every poll
    assert (await api.get()).state["select_legionella_day"] == 6  # saturday
    api.coils.update({108: "1"})
    assert (await api.get()).state["select_legionella_day"] == 9  # more than one day: custom
    await api.set_raw_value("select_legionella_day", 7)  # sunday only
    assert [(w["dir"], 1 in w) for w in api.writes] == [(108, False), (113, False), (114, True)]  # only changes
    api.writes.clear()
    await api.set_raw_value("select_legionella_day", 8)  # every day
    # the fake device ignores writes: 108 and 113 still read "1", so only the other five coils are written
    assert all(1 in w for w in api.writes) and [w["dir"] for w in api.writes] == [109, 110, 111, 112, 114]
    with pytest.raises(ValueError):
        await api.set_raw_value("select_legionella_day", 9)  # "custom" can only be read
    assert MAPPING["switch_legionella_monday"]["enabled_default"] is False


@pytest.mark.asyncio
async def test_cooling_stop_temperature():
    api = FakeApi(registers={**regs(), 125: "0096"})
    assert (await api.get()).state["number_cooling_stop_temperature"] == 15.0
    await api.set_numeric_value("number_cooling_stop_temperature", 15.5)
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 125, "num": 1, "009b": "009b"}


@pytest.mark.asyncio
async def test_merged_counters_and_software_version():
    """Monitor 29/11 21:30: hours 016207, starts 000022985, starts/hour 1.418 (dump 09:35: 206/16, 2983/2)."""
    values = {5080: 207, 5081: 16, 5281: 2985, 5282: 2, 5285: 0, 5286: 4, 5287: 18}
    api = FakeApi(registers={**regs(), **{a: f"{v:04x}" for a, v in values.items()}})
    s = (await api.get()).state
    assert s["working_hours"] == 16207
    assert s["compressor_starts"] == 22985
    assert s["starts_per_hour"] == 1.418
    assert s["software_version"] == "0.4.18"
    for gone in ("working_hours_l", "working_hours_h", "starts_counter", "starts_counter_x1000",
                 "software_version_1", "software_version_2", "software_version_3"):
        assert gone not in MAPPING


@pytest.mark.asyncio
async def test_group_outputs_stay_writable_switches():
    """bytestorm (PR #25): DG1/SG2 (and the pool device) switches are used to override the controller."""
    api = FakeApi(registers=regs(), coils={60: "1", 57: "1", 61: "0"})
    s = (await api.get()).state
    assert s["switch_dg1_output"] is True and s["switch_sg2_output"] is True
    assert s["switch_pool_device_output"] is False
    for key, address in (("switch_dg1_output", 60), ("switch_sg2_output", 57), ("switch_pool_device_output", 61)):
        assert MAPPING[key]["entity_type"] == "switch" and MAPPING[key]["address"] == address
        assert MAPPING[key].get("enabled_default", True) is True, key  # never disabled on upgrade
    for gone in ("dg1_output", "sg2_output", "pool_device_output", "hp_state", "compressor_state"):
        assert gone not in MAPPING
    await api.turn_switch("switch_dg1_output", False)
    await api.turn_switch("switch_sg2_output", True)
    assert [(w["dir"], 1 in w) for w in api.writes] == [(60, False), (57, True)]


def test_disabled_by_default_on_this_kind_of_installation():
    for key in ("switch_pool_output", "select_demand_pool", "number_bus_pool_setpoint",
                "number_compressor_pool_min", "number_compressor_pool_max", "t_scroll", "t_airunit_out"):
        assert MAPPING[key].get("enabled_default", True) is False, key
    for key in ("switch_dg1_output", "switch_pool_device_output", "switch_heating", "number_dhw_setpoint"):
        assert MAPPING[key].get("enabled_default", True) is True, key


def test_sensor_twins_of_the_original_numbers_are_disabled():
    import inspect
    from custom_components.ecoforest_ecogeo import sensor
    assert 'definition.get("is_number")' in inspect.getsource(sensor)


@pytest.mark.asyncio
async def test_installer_differentials_are_writable():
    values = {58: 25, 55: 5, 154: 40, 155: 50, 156: 20, 157: 20, 50: 30, 217: 50}
    api = FakeApi(registers={**regs(), **{a: f"{v:04x}" for a, v in values.items()}})
    s = (await api.get()).state
    assert s["number_buffer_heating_start_dt"] == 2.5 and s["number_buffer_cooling_start_dt"] == 0.5
    assert s["number_heating_dt"] == 4.0 and s["number_heating_flow_dt"] == 5.0
    assert s["number_cooling_dt"] == 2.0 and s["number_cooling_flow_dt"] == 2.0
    assert s["number_dew_point_dt"] == 3.0 and s["number_dhw_dt_installer"] == 5.0
    assert "buffer_heating_start_dt" not in MAPPING
    await api.set_numeric_value("number_buffer_cooling_start_dt", 1.0)
    assert api.writes[-1] == {"idOperacion": 2012, "dir": 55, "num": 1, "000a": "000a"}


def _default_wanted():
    return {k for k, d in MAPPING.items() if d.get("enabled_default", True)}


@pytest.mark.asyncio
async def test_requests_per_poll_stay_low():
    api = FakeApi(registers=regs())
    api.wanted = _default_wanted()
    await api.get()                       # first poll: fast + slow blocks
    slow_poll = len(api.reads)
    api.reads.clear()
    await api.get()                       # ordinary poll: fast blocks only
    fast_poll = len(api.reads)
    assert fast_poll <= 28, fast_poll
    assert slow_poll <= 42, slow_poll


@pytest.mark.asyncio
async def test_all_zero_settings_or_counter_block_keeps_last_values():
    """Review: a gateway glitch returning zeros must not reset TOTAL_INCREASING counters or show 0 settings."""
    values = {5280: 3, 5281: 2985, 5282: 2, 5286: 4, 5287: 18, 36: 290, 35: -50, 34: 200}
    api = FakeApi(registers={**regs(), 5080: "00cf", 5081: "0010", **{a: _hex(v) for a, v in values.items()}})
    api.slow_every = 1
    assert (await api.get()).state["compressor_starts"] == 22985
    for a in list(values):
        api.registers[a] = "0000"
    s = (await api.get()).state
    assert s["compressor_starts"] == 22985 and s["number_heating_curve_flow_dg1"] == 29.0


@pytest.mark.asyncio
async def test_legionella_day_writes_only_changed_coils():
    api = FakeApi(registers=regs(), coils={113: "1"})
    await api.get()
    await api.set_raw_value("select_legionella_day", 7)
    assert [(w["dir"], 1 in w) for w in api.writes] == [(113, False), (114, True)]


def test_stale_entries_after_the_cleanup_and_with_an_alias():
    from custom_components.ecoforest_ecogeo.overrides.api import is_stale_registry_entry as stale
    for domain, key in (("sensor", "hp_state"), ("sensor", "compressor_state"), ("sensor", "working_hours_l"),
                        ("sensor", "starts_counter_x1000"), ("sensor", "software_version_2"),
                        ("binary_sensor", "dg1_output"), ("binary_sensor", "pool_device_output"),
                        ("sensor", "buffer_heating_start_dt")):
        assert stale(domain, f"ec_b_{key}", "ec_b"), key
    for domain, key in (("switch", "switch_dg1_output"), ("switch", "switch_pool_device_output"),
                        ("sensor", "working_hours"), ("sensor", "starts_per_hour")):
        assert not stale(domain, f"ec_b_{key}", "ec_b"), key
    # alias ending in "_switch": the night band sensor must not be taken for switch_night_band
    assert not stale("sensor", "casa_switch_night_band", "casa_switch")
    assert stale("sensor", "casa_switch_switch_night_band", "casa_switch")  # switch key in the sensor domain


def test_entities_to_disable_once_after_the_upgrade():
    from custom_components.ecoforest_ecogeo.overrides.api import keys_to_disable_on_upgrade
    keys = keys_to_disable_on_upgrade()
    assert ("switch", "switch_pool_output") in keys and ("sensor", "t_scroll") in keys
    assert ("sensor", "number_dhw_setpoint") in keys            # read-only twin of the original number
    assert ("number", "number_dhw_setpoint") not in keys
    assert ("switch", "switch_legionella_monday") in keys
    assert not any(k == "switch_heating" for _, k in keys)


def test_device_clock_is_disabled_by_default():
    """#35: the clock changes every minute and floods the logbook."""
    assert MAPPING["device_clock"]["enabled_default"] is False


def test_upgrade_disables_only_keys_newer_than_the_stored_version():
    """#35: bumping DEFAULTS_VERSION must not disable again what a user re-enabled after an earlier upgrade."""
    from custom_components.ecoforest_ecogeo.overrides.api import DEFAULTS_VERSION, keys_to_disable_on_upgrade
    assert DEFAULTS_VERSION >= 5
    current = keys_to_disable_on_upgrade(4)
    assert ("sensor", "device_clock") in current
    assert ("switch", "switch_pool_output") not in current     # disabled in an earlier version
    assert ("sensor", "number_dhw_setpoint") not in current    # read-only twin, earlier version
    older = keys_to_disable_on_upgrade(3)
    assert ("switch", "switch_pool_output") in older and ("sensor", "device_clock") in older
    assert keys_to_disable_on_upgrade(DEFAULTS_VERSION) == set()


def test_disabled_since_is_never_newer_than_defaults_version():
    from custom_components.ecoforest_ecogeo.overrides.api import DEFAULTS_VERSION
    for key, definition in MAPPING.items():
        assert definition.get("disabled_since", 0) <= DEFAULTS_VERSION, key


def test_rolling_year_energy_may_decrease():
    from custom_components.ecoforest_ecogeo.entity import SENSOR_TYPES
    from homeassistant.components.sensor import SensorStateClass
    assert "state_class" not in SENSOR_TYPES[MAPPING["energy_heating_year"]["entity_type"]]
    assert SENSOR_TYPES[MAPPING["energy_heating_month"]["entity_type"]]["state_class"] == SensorStateClass.TOTAL_INCREASING


def test_group_outputs_are_switches_and_unused_regulations_disabled():
    from custom_components.ecoforest_ecogeo.overrides.api import is_stale_registry_entry as stale
    assert MAPPING["switch_dg1_output"]["entity_type"] == "switch"
    assert not stale("switch", "ec_b_switch_dg1_output", "ec_b")
    assert stale("binary_sensor", "ec_b_dg1_output", "ec_b")  # test42-1.0.0 read-only twin, removed
    assert stale("sensor", "ec_b_dg1_output", "ec_b")  # test39-test41 enum sensor twin
    for key in ("heating_regulation", "cooling_regulation"):  # always 0 in 71 dumps
        assert MAPPING[key]["enabled_default"] is False


def test_alarm_texts_are_translated_in_italian():
    it = json.loads((BASE / "translations" / "it.json").read_text())["entity"]["sensor"]["alarm"]["state"]
    en = json.loads((BASE / "translations" / "en.json").read_text())["entity"]["sensor"]["alarm"]["state"]
    assert set(it) == set(en)
    assert it["0"] == "Nessun allarme" and it["18"] == "Alta pressione di scarico"
    assert sum(it[k] == en[k] for k in it) == 0


def test_unused_thermostat_and_sg3_sg4_entities_are_disabled():
    for key in ("t_bus_thermostat_dg1", "t_bus_thermostat_sg2", "t_bus_thermostat_sg3", "t_bus_thermostat_sg4",
                "number_bus_thermostat_dg1_setpoint", "number_bus_thermostat_sg2_setpoint",
                "number_bus_thermostat_sg3_setpoint", "number_bus_thermostat_sg4_setpoint", "t_sg3", "t_sg4"):
        assert MAPPING[key].get("enabled_default", True) is False, key
    from custom_components.ecoforest_ecogeo.overrides.api import DEFAULTS_VERSION
    assert DEFAULTS_VERSION >= 4


@pytest.mark.asyncio
async def test_write_that_cannot_be_read_back_is_not_a_failed_write():
    """Review: the write went through; only the re-read failed -> RereadError, the caller refreshes later."""
    api = FakeApi(registers=regs())
    await api.get()

    async def broken_get():
        raise EcoforestError("busy")
    api._get = broken_get
    with pytest.raises(api_mod.RereadError):
        await api.set_numeric_value("number_dhw_setpoint", 49.5)
    assert api.writes[-1]["dir"] == 17


@pytest.mark.asyncio
async def test_a_poll_cannot_overtake_a_write(monkeypatch):
    """Review: a poll running during a write must not finish after it with the old value."""
    import asyncio
    api = FakeApi(registers={**regs(), 17: f"{500:04x}"})
    await api.get()
    order = []
    real = api._request

    async def slow_request(data=None):
        if data["idOperacion"] == 2002 and data["dir"] == 1:
            order.append("poll")
            await asyncio.sleep(0.01)
        elif data["idOperacion"] == 2012:
            order.append("write")
            api.registers[data["dir"]] = next(k for k in data if isinstance(k, str) and k not in ("idOperacion", "dir", "num"))
        return await real(data)
    api._request = slow_request
    poll = asyncio.create_task(api.get())
    await asyncio.sleep(0)
    dev = await api.set_numeric_value("number_dhw_setpoint", 49.5)
    await poll
    assert order[:2] == ["poll", "write"]
    assert dev.state["number_dhw_setpoint"] == 49.5


def test_not_writable_is_a_value_error():
    api = FakeApi(registers=regs())
    with pytest.raises(ValueError):
        api._writable("t_outdoor")


def test_bus_entities_are_disabled_by_default_and_accept_zero():
    bus = [k for k in MAPPING if k.startswith(("number_bus_", "select_demand_"))]
    bus += ["switch_bms_onoff", "select_hp_state", "select_bus_program"]
    assert len(bus) == 23
    for key in bus:
        assert MAPPING[key]["enabled_default"] is False, key
        if key.startswith("number_bus_"):
            assert MAPPING[key]["min"] == 0, key       # 0 = no BUS value
    assert MAPPING["select_bus_program"]["options"] == {0: "keyboard", 1: "winter", 2: "summer"}
    for lang in ("en", "it"):
        tr = json.loads((BASE / "translations" / f"{lang}.json").read_text())
        assert set(tr["entity"]["select"]["select_bus_program"]["state"]) == {"keyboard", "winter", "summer"}


def test_dhw_settings_are_configuration_and_no_binary_sensors():
    for key in ("number_dhw_setpoint", "number_dhw_htr_set", "number_dhw_dt_start"):
        assert MAPPING[key]["category"] == "config", key
    assert not any(d["entity_type"] == "binary" for d in MAPPING.values())
    assert not (BASE / "binary_sensor.py").exists()


# ---- #34 diagnostics: requests and failures ----

class CountingApi(FakeApi):
    """FakeApi whose gateway answers "busy" a given number of times per block before a good reply."""

    def __init__(self, busy=None, broken=(), **kw):
        super().__init__(**kw)
        self.busy = dict(busy or {})        # address -> busy answers left
        self.broken = set(broken)           # address -> always a bad reply (block missing on this firmware)
        self.requests = 0

    async def _request(self, data=None):
        self.requests += 1
        addr = data.get("dir")
        if addr in self.broken:
            raise EcoforestError("-5")
        if self.busy.get(addr):
            self.busy[addr] -= 1
            raise EcoforestError("-4")
        return await super()._request(data)


DIAG_KEYS = ("diag_poll_duration", "diag_poll_requests", "diag_requests_total", "diag_read_failures", "diag_failed_polls",
             "diag_read_retries", "diag_blocks_unavailable")


def test_diagnostic_entities_are_disabled_diagnostics():
    for key in DIAG_KEYS:
        d = MAPPING[key]
        assert d["enabled_default"] is False and d["diagnostic"] is True and d["type"] == "custom", key


@pytest.mark.asyncio
async def test_poll_counts_requests_and_duration(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    api = CountingApi(registers=regs())
    dev = await api.get()
    assert dev.state["diag_poll_requests"] == api.requests > 0
    assert dev.state["diag_requests_total"] == api.requests
    assert dev.state["diag_poll_duration"] >= 0
    assert dev.state["diag_read_failures"] == 0 and dev.state["diag_read_retries"] == 0
    first = api.requests
    dev = await api.get()
    assert dev.state["diag_requests_total"] == api.requests
    assert dev.state["diag_poll_requests"] == api.requests - first


@pytest.mark.asyncio
async def test_busy_retries_are_counted_apart_from_failures(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    api = CountingApi(registers=regs(), busy={5323: 2})  # model block: busy twice, then read
    dev = await api.get()
    assert dev.state["diag_read_retries"] == 2
    assert dev.state["diag_read_failures"] == 0
    block = api.stats.blocks["R5323/6"]
    assert block.reads == 1 and block.retries == 2 and block.failures == 0 and block.last_ok is not None


@pytest.mark.asyncio
async def test_blocks_given_up_are_counted_and_listed(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    optional = next(r for r in OPTIONAL_REQUESTS[DataTypes.Register] if r["address"] == 5093)  # not merged
    api = CountingApi(registers=regs(), broken={optional["address"]})
    api.slow_every = 1  # every poll tries every block
    for _ in range(api_mod.MAX_OPTIONAL_FAILURES):
        dev = await api.get()
    name = f"R{optional['address']}/{optional['length']}"
    block = api.stats.blocks[name]
    assert block.failures == api_mod.MAX_OPTIONAL_FAILURES and block.given_up == 1
    assert block.retries == api_mod.MAX_OPTIONAL_FAILURES * (api_mod.RETRIES - 1)
    assert dev.state["diag_read_failures"] == api_mod.MAX_OPTIONAL_FAILURES
    assert dev.state["diag_blocks_unavailable"] == 1
    assert dev.attributes["diag_blocks_unavailable"] == {"blocks": [name]}
    # it answers again: no longer listed, counters stay cumulative
    api.broken.clear()
    dev = await api.get()
    assert dev.state["diag_blocks_unavailable"] == 0
    assert dev.state["diag_read_failures"] == api_mod.MAX_OPTIONAL_FAILURES


@pytest.mark.asyncio
async def test_failed_poll_and_writes_are_counted(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    api = CountingApi(registers=regs())
    await api.get()
    api.broken.add(5323)  # model block, required, never read before -> the poll fails
    api._state[DataTypes.Register].pop(5323)
    with pytest.raises(EcoforestError):
        await api.get()
    assert api.stats.polls == 2 and api.stats.failed_polls == 1
    api.broken.clear()
    await api.set_numeric_value("number_dhw_setpoint", 50)
    assert api.stats.writes == 1
    assert api.stats.polls == 2  # the re-read after a write is not a poll


# ---- #40: gateway outages ----

class TimeoutApi(CountingApi):
    """A gateway that cannot be reached for the reads that cover `down`."""

    def __init__(self, down=(), **kw):
        super().__init__(**kw)
        self.down = set(down)

    async def _request(self, data=None):
        if data.get("dir") in self.down:
            self.requests += 1
            raise EcoforestConnectionError("Timeout occurred while connecting to the device.")
        return await super()._request(data)


@pytest.mark.asyncio
async def test_timeout_on_a_required_block_is_a_failed_read_and_a_failed_poll(monkeypatch):
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    api = TimeoutApi(registers=regs())
    await api.get()
    api.down = {5323}  # model block, required
    with pytest.raises(EcoforestConnectionError):
        await api.get()
    block = api.stats.blocks["R5323/6"]
    assert block.failures == 1 and "Timeout" in block.last_error
    api.down = set()
    dev = await api.get()
    assert dev.state["diag_read_failures"] == 1
    assert dev.state["diag_failed_polls"] == 1
    assert api.stats.polls == 3 and api.stats.failed_polls == 1


@pytest.mark.asyncio
async def test_unreachable_gateway_raises_connection_error_not_attribute_error(monkeypatch):
    """pyecoforest 0.4.0 reads error.response on every httpx.HTTPError; a ConnectError has none
    (pjanuario/pyecoforest#16), so an AttributeError replaced EcoforestConnectionError."""
    import httpx
    api = EcoGeoApi("http://192.0.2.1/", "u", "p")

    async def post(*args, **kwargs):
        raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(api._client, "post", post)
    with pytest.raises(EcoforestConnectionError) as info:
        await api._request({"idOperacion": 2002, "dir": 1, "num": 31})
    assert isinstance(info.value.__cause__, httpx.ConnectError)
    with pytest.raises(EcoforestConnectionError):  # and get() counts it as a failed poll
        await api.get()
    assert api.stats.failed_polls == 1
    assert api.stats.failures == 1  # counted once, on the first block of the poll


@pytest.mark.asyncio
async def test_other_attribute_errors_are_not_hidden(monkeypatch):
    api = EcoGeoApi("http://192.0.2.1/", "u", "p")

    async def post(*args, **kwargs):
        raise AttributeError("a bug of ours")

    monkeypatch.setattr(api._client, "post", post)
    with pytest.raises(AttributeError):
        await api._request({"idOperacion": 2002, "dir": 1, "num": 31})


def test_stats_snapshot_is_plain_data():
    from custom_components.ecoforest_ecogeo.overrides.stats import PollStats
    stats = PollStats()
    block = stats.block(DataTypes.Register, 5058, 8)
    block.ok()
    snap = stats.as_dict()
    json.dumps(snap)  # diagnostics must be serializable
    assert snap["blocks"]["R5058/8"]["reads"] == 1


@pytest.mark.asyncio
async def test_diagnostics_redact_host_and_credentials(monkeypatch):
    from datetime import timedelta
    from types import SimpleNamespace
    from custom_components.ecoforest_ecogeo import diagnostics
    monkeypatch.setattr(api_mod, "RETRY_PAUSE", 0)
    api = CountingApi(registers=regs(), busy={5323: 1})
    dev = await api.get()
    coordinator = SimpleNamespace(api=api, data=dev, update_interval=timedelta(seconds=30), last_update_success=True)
    entry = SimpleNamespace(entry_id="e1", data={"host": "http://192.168.1.200/", "username": "u", "password": "secret",
                                                  "alias": "casa"}, options={"scan_interval": 30})
    hass = SimpleNamespace(data={"ecoforest_ecogeo": {"e1": coordinator}})
    out = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(out)
    assert "192.168.1.200" not in text and "secret" not in text
    assert out["entry"]["data"]["alias"] == "casa"
    assert out["stats"]["blocks"]["R5323/6"]["retries"] == 1


# ---- #31 / #32: merged reads and read queues ----

from custom_components.ecoforest_ecogeo.overrides.api import REQUESTS  # noqa: E402
from custom_components.ecoforest_ecogeo.overrides.registers import MAX_MERGED_FAILURES, MERGED_READS  # noqa: E402


def test_merged_spans_cover_whole_blocks_without_overlaps():
    for dt, spans in MERGED_READS.items():
        ordered = sorted(spans)
        for (a1, n1), (a2, _) in zip(ordered, ordered[1:]):
            assert a1 + n1 <= a2, (dt, a1, a2)
        for address, length in spans:
            assert length <= 42, (dt, address)  # the Easynet V1 rejects 48
            end = address + length
            parts = [r for r in REQUESTS[dt] + OPTIONAL_REQUESTS[dt]
                     if address <= r["address"] and r["address"] + r["length"] <= end]
            assert len(parts) >= 2, (dt, address)
            assert min(r["address"] for r in parts) == address and max(r["address"] + r["length"] for r in parts) == end
        for r in REQUESTS[dt] + OPTIONAL_REQUESTS[dt]:  # a block is wholly inside one span, or outside all
            r_end = r["address"] + r["length"]
            for address, length in spans:
                inside = address <= r["address"] and r_end <= address + length
                apart = r_end <= address or r["address"] >= address + length
                assert inside or apart, (dt, r, address)


@pytest.mark.asyncio
async def test_a_poll_makes_16_requests():
    api = CountingApi(registers=regs())
    api.slow_every = 100
    await api.get()  # first poll: slow blocks too
    before = api.requests
    await api.get()
    assert api.requests - before == 16
    assert api.stats.last_poll_requests == 16


@pytest.mark.asyncio
async def test_only_settings_and_clock_readers_are_left_in_the_slow_queue():
    """#31: controls and live values every poll, settings may be slow. Checked with every entity enabled and
    with the default ones (a merged read is made only when one of its blocks is due)."""
    clock = {key for key, d in MAPPING.items()
             if any(dt == DataTypes.Register and set(a) & set(range(5093, 5098)) for dt, a in addresses_of(d))}
    assert "device_clock" in clock and "energy_heating_month" in clock  # month/year of the energy counters
    for wanted in (None, DEFAULT_KEYS):
        api = FakeApi(registers=regs())
        api.wanted = wanted
        api.slow_every = 100
        await api.get()
        api.spans.clear()
        await api.get()
        covered = {(op, a) for op, start, n in api.spans for a in range(start, start + n)}
        for key, definition in MAPPING.items():
            if wanted is not None and key not in wanted:
                continue
            slow = any(not all((Operations.Get[dt], a) in covered for a in addresses)
                       for dt, addresses in addresses_of(definition))
            if not slow or key in clock:
                continue
            assert definition.get("category") == "config" or definition.get("writable"), key


@pytest.mark.asyncio
async def test_failed_merged_read_falls_back_to_its_blocks_then_splits():
    """Older firmware without an address in a gap (R210, between 202-203 and 214-220): nothing is lost."""
    api = FakeApi(registers={**regs(), 200: "0160", 214: "01f4"}, fail={210})
    api.slow_every = 100
    dev = await api.get()
    assert dev.state["t_heating"] == 35.2 and dev.state["t_dhw_setpoint_effective"] == 50.0
    assert (DataTypes.Register, 194) not in api.split
    for _ in range(MAX_MERGED_FAILURES - 1):
        dev = await api.get()
    assert (DataTypes.Register, 194) in api.split
    assert api.stats.blocks["R194/27"].given_up == 1
    api.spans.clear()
    dev = await api.get()
    assert (2002, 194, 27) not in api.spans and (2002, 194, 8) in api.spans and (2002, 214, 7) in api.spans
    assert dev.state["t_dhw_setpoint_effective"] == 50.0


@pytest.mark.asyncio
async def test_merged_read_refreshes_settings_every_poll_and_after_a_write():
    api = FakeApi(registers=regs())
    api.slow_every = 100
    await api.get()
    await api.get()  # the offsets 5212-5219 (a slow block) come with 5210 and 5220-5227 for free
    assert api.covering(5212) == 2
    api.spans.clear()
    await api.set_numeric_value("number_dhw_setpoint", 50)
    assert api.covering(5212) == 1  # the re-read after a write is a normal read


# ---- review of #39 (14/12) ----

DEFAULT_KEYS = {k for k, d in MAPPING.items() if d.get("enabled_default", True)}


@pytest.mark.asyncio
async def test_zero_glitch_on_a_merged_read_does_not_reach_its_short_blocks():
    """Point 2: an all-zero answer to R194-220 must not zero EER, discharge T and DHW setpoint in force."""
    api = FakeApi(registers={**regs(), 200: "0160", 202: "0050", 203: "0190", 214: "01f4"})
    api.slow_every = 100
    dev = await api.get()
    before = {k: dev.state[k] for k in ("t_heating", "eer", "t_compressor_discharge", "t_dhw_setpoint_effective")}
    assert all(before.values())
    real = dict(api.registers)

    orig = api._request
    calls = {"n": 0}

    async def glitchy(data=None):
        if data.get("dir") == 194 and data.get("num") == 27 and calls["n"] == 0:
            calls["n"] += 1
            api.reads.append((data["idOperacion"], 194))
            api.spans.append((data["idOperacion"], 194, 27))
            return ["0000"] * 27
        return await orig(data)

    api._request = glitchy
    dev = await api.get()
    after = {k: dev.state[k] for k in before}
    assert after == before
    assert (DataTypes.Register, 194) not in api.split
    assert api.registers == real


@pytest.mark.asyncio
async def test_merged_read_really_all_zeros_is_accepted_after_max_stale_polls():
    api = FakeApi(registers=regs())
    api.slow_every = 100
    await api.get()
    for a in range(5210, 5228):
        api.registers[a] = "0000"
    for _ in range(api_mod.MAX_STALE_POLLS + 1):
        await api.get()
    assert api._state[DataTypes.Register][5220] == "0000"
    assert (DataTypes.Register, 5210) not in api.split


@pytest.mark.asyncio
async def test_busy_gateway_does_not_split_a_merged_read():
    """Point 3b: if the blocks of a failed merged read fail too, the gateway is busy, not the span."""
    api = FakeApi(registers=regs())
    api.slow_every = 100
    await api.get()
    api.fail = set(range(194, 221))  # merged read and all its blocks fail: busy period
    for _ in range(MAX_MERGED_FAILURES + 1):
        try:
            await api.get()
        except EcoforestError:
            pass
    assert (DataTypes.Register, 194) not in api.split


@pytest.mark.asyncio
async def test_split_merged_read_is_tried_again_on_slow_polls():
    """Point 3a: a split read comes back at the next slow poll once it works again."""
    api = FakeApi(registers=regs(), fail={210})
    api.slow_every = 5
    for _ in range(MAX_MERGED_FAILURES):
        await api.get()
    assert (DataTypes.Register, 194) in api.split
    api.fail = set()
    while api._cycle % api.slow_every:
        await api.get()
    api.spans.clear()
    await api.get()  # slow poll
    assert (2002, 194, 27) in api.spans
    assert (DataTypes.Register, 194) not in api.split


@pytest.mark.asyncio
async def test_default_entities_live_values_every_poll():
    """Point 4: with the default entities (plus a BUS thermostat temperature) live values come every poll."""
    api = CountingApi(registers=regs())
    api.wanted = DEFAULT_KEYS | {"t_bus_thermostat_dg1"}
    api.slow_every = 100
    await api.get()
    api.spans.clear()
    before = api.requests
    await api.get()
    assert api.covering(186) == 1 and api.covering(5127) == 1
    default_requests = api.requests - before
    api2 = CountingApi(registers=regs())
    api2.wanted = DEFAULT_KEYS
    api2.slow_every = 100
    await api2.get()
    before = api2.requests
    await api2.get()
    assert api2.requests - before == default_requests - 1  # the BUS temperatures add one request (175-193)
    assert api2.covering(5127) >= 1


@pytest.mark.asyncio
async def test_settings_and_energy_counters_stay_in_the_slow_queue():
    """Points 5 and 6: R59 (a setting) does not pull R34-73 into every poll, and R5185 does not pull the
    monthly energy counters 5144-5179."""
    api = FakeApi(registers=regs())
    api.slow_every = 100
    await api.get()
    api.spans.clear()
    await api.get()
    assert api.covering(40) == 0 and api.covering(59) == 0
    assert api.covering(5144) == 0 and api.covering(5185) == 1

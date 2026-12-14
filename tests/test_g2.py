"""Easynet G2 gateway (EGW24 firmware): detection, page reads, writes and dump.

Page replies of ops 2148-2151, 1079, 2137 and 2140 are the capture of PR #21 (ecoGEO, WWD24_HP_V02X00,
EGW24_v01.05, cooling at the time). The keyed settings pages follow the field names of mcalvete/easynet-web.
"""
import json
from pathlib import Path
from urllib.parse import parse_qsl

import pytest
from pyecoforest.exceptions import EcoforestConnectionError, EcoforestError

from custom_components.ecoforest_ecogeo.overrides import api as api_mod
from custom_components.ecoforest_ecogeo.overrides import g2
from custom_components.ecoforest_ecogeo.overrides.api import (
    G1_MAPPING, G2_MAPPING, MAPPING, NotWritableError, PROTOCOL_G1, PROTOCOL_G2, EcoGeoApi,
)

BASE = Path(__file__).resolve().parents[1] / "custom_components" / "ecoforest_ecogeo"


def _page(op, lines, header=None):
    return "\n".join([header or f"error_{op}=0", *lines, "0"])


PAGES = {
    2148: _page(2148, "0001 001A 0005 0010 000E 0007 0001 0000 0001 0002 0000 0000 0002 0000 0000 0000 0328 031C "
                      "000B 0062 0011 0102 0041 00D8 00B7 0000 0000 0001 0000 0000 0000 0000 0002 0002 0000 0000".split()),
    2149: _page(2149, "0014 0000 0068 000F 0001 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 "
                      "0000 0046 009A 0048 0032 018F 0B3A 01FF 002B 0118 001D 0000 0002 0000 0000 03E8".split()),
    2151: _page(2151, "00D2 0000 0000 0000 0000 0000 D8F1 00DD 0000 0000 0000 0000 0000 0000 0000 0074 0000 0000 "
                      "0000 0000 0059 012C 0032 0059 0047 0032 FC19 0032 D90F 0000 0000 01D6 0000 0000".split()),
    1079: _page(1079, ["get_alarmas=N"], header="error_get_alarmas=0"),
    2137: _page(2137, "DIEH=0000 DDBEH=0000 DBEH=0000 DAU=0000 DA=0000 DH=0064 DP=0000 DAC=012C DPC=0000 DE=00C8 "
                      "0000 0000 0000 DCI=0000 DAAB=0000".split()),
    2140: _page(2140, "MAU=0000 MD=0000 MH=0258 MP=0000 MAC=04B0 MPC=0000 ME=01F4 0000 0000 MIEH=0000 MDEH=0000 "
                      "MBEH=0000 0000 MCI=0000 MAAB=0000".split()),
    2103: _page(2103, ["AS=01E0", "AO=0032", "ATSH=0258", "AHL=0002", "AML=0000"]),
    2104: _page(2104, ["AEU=0001", "LE=0000", "LL=0000", "LM=0000", "LMI=0000", "LJ=0000", "LV=0000", "LS=0000",
                       "LD=0000"]),
    2107: _page(2107, ["TCC=00C8", "TDE=FF9C", "TIDE=0226", "TDI=00C8"]),
    2108: _page(2108, ["ECU=0001"]),
    2110: _page(2110, ["KO=0001", "OPK=0001", "NHA=0000", "TAI=0000", "TAV=0000"]),
    2113: _page(2113, ["ERU=1"]),
}
# a G2 gateway answers the first G1 read (coils 1-41) with its own header
G1_COIL_REPLY_ON_G2 = "error_2001=0\ndir=1&num=41&" + "&".join("0" * 41) + "\n0"


class FakeG2Api(EcoGeoApi):
    """EcoGeoApi in front of a fake G2 gateway: pages by op, writes recorded."""

    def __init__(self, pages=None, fail=(), write_reply="error_{op}=0\n0"):
        super().__init__("http://x/", "u", "p")
        self.pages = dict(PAGES if pages is None else pages)
        self.fail = set(fail)          # ops that answer with an error code
        self.write_reply = write_reply
        self.bodies: list[str] = []
        self.g1_requests = 0

    async def _request(self, data=None):  # the G1 path (pyecoforest): parsed by the real _parse
        self.g1_requests += 1
        return self._parse(G1_COIL_REPLY_ON_G2)

    async def _post(self, body: str) -> str:
        self.bodies.append(body)
        fields = dict(parse_qsl(body.rsplit("&", 1)[0] if body.count("&") >= 3 else body))
        op = int(fields["idOperacion"])
        if op in (2011, 2012):
            return self.write_reply.format(op=op)
        if op in (2001, 2002):
            return f"error_{op}=-5\n0"
        if op in self.fail or op not in self.pages:
            return f"error_{op}=-1\n0"
        return self.pages[op]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def instant(_):
        return None
    monkeypatch.setattr(api_mod.asyncio, "sleep", instant)


@pytest.mark.asyncio
async def test_g2_is_found_from_the_first_g1_reply_and_kept():
    api = FakeG2Api()
    dev = await api.get()
    assert api.protocol == PROTOCOL_G2 and api.g1_requests == 1  # no retries of the G1 read
    assert dev.model_name == g2.MODEL_NAME
    await api.get()
    assert api.g1_requests == 1  # not tried again


@pytest.mark.asyncio
async def test_g1_reply_keeps_the_g1_path():
    class G1(EcoGeoApi):
        async def _request(self, data=None):
            n = data["num"]
            if data["dir"] == api_mod.MODEL_ADDRESS:
                return self._parse("error_geo_get_reg=0\ndir=5323&num=6&" + "&".join(["0002"] * n))
            kind = "bit" if data["idOperacion"] == 2001 else "reg"
            return self._parse(f"error_geo_get_{kind}=0\ndir={data['dir']}&num={n}&" + "&".join(["0"] * n))

    api = G1("http://x/", "u", "p")
    await api.get()
    assert api.protocol == PROTOCOL_G1 and api.mapping() is G1_MAPPING
    # a numeric header later is an error, not a switch of gateway
    with pytest.raises(EcoforestError):
        api._parse("error_2001=0\ndir=1&num=1&0\n0")


@pytest.mark.asyncio
async def test_live_values_of_the_capture():
    dev = await FakeG2Api().get()
    s = dev.state
    assert s["t_outdoor"] == 25.8
    assert (s["t_production_out"], s["t_production_in"]) == (6.5, 9.8)   # cooling: supply colder than return
    assert (s["t_brine_out"], s["t_brine_in"]) == (21.6, 18.3)          # heat goes into the ground
    assert (s["p_output"], s["p_brine"]) == (1.1, 1.7)
    assert (s["pump_production"], s["pump_brine"]) == (80.8, 79.6)
    # power unit 20 = 0.1 kW
    assert (s["power_heating"], s["power_cooling"], s["power_electric"]) == (0, 10400, 1500)
    assert s["power_output"] == 10400
    assert s["cop"] is None and s["eer"] == 6.93 and s["pf"] == 6.93
    assert s["working_mode"] == "cooling"
    assert dev.attributes["working_mode"]["demand_active_cooling"] is True
    assert (s["t_heating"], s["t_cooling"]) == (8.9, 8.9)
    assert (s["t_buffer_heating_setpoint"], s["t_buffer_cooling_setpoint"]) == (30.0, 7.1)
    assert (s["t_dg1_heating_setpoint"], s["t_dg1_cooling_setpoint"]) == (21.0, 11.6)
    assert s["number_buffer_heating_start_dt"] == 5.0 and s["number_dhw_dt_start"] == 5.0
    # no DHW on that unit: -99.9 / -996.9 are missing probes
    assert s["t_dhw"] is None and s["number_dhw_setpoint"] is None
    assert s["alarm_code"] is None and s["alarm_status"] == "ok"


@pytest.mark.asyncio
async def test_settings_pages_and_energy():
    s = (await FakeG2Api().get()).state
    assert s["switch_heating"] is True and s["switch_dhw"] is True and s["switch_cooling"] is True
    assert s["switch_legionella"] is False
    assert s["select_main_state"] == 1 and s["program_mode"] == "summer"
    assert s["number_dhw_htr_set"] == 60.0 and s["number_heating_stop_temperature"] == 20.0
    # unit flag 0 = Wh, values in tenths: DH 0x64 -> 10.0 Wh
    assert s["energy_heating_today"] == 0.01 and s["energy_electric_today"] == 0.02
    assert s["energy_cooling_month"] == 0.12 and s["energy_heating_month"] == 0.06
    assert s["pf_month"] == 3.6  # (MH + MAC) / ME


@pytest.mark.asyncio
async def test_energy_in_kwh_and_pumps_counted_when_the_controller_says_so():
    pages = dict(PAGES)
    pages[2140] = PAGES[2140].replace("MAU=0000", "MAU=0014").replace("MCI=0000", "MCI=0032")
    lines = PAGES[2149].split("\n")
    lines[1 + 31] = "0001"  # index 31: pumps included
    pages[2149] = "\n".join(lines)
    s = (await FakeG2Api(pages).get()).state
    assert s["energy_electric_month"] == 55.0   # (ME 50.0 + MCI 5.0) kWh
    assert s["power_electric"] == 1700          # (weci 15 + pumps 2) * 100 W


@pytest.mark.asyncio
async def test_power_in_watts_and_unknown_unit():
    pages = dict(PAGES)
    pages[2149] = PAGES[2149].replace("error_2149=0\n0014", "error_2149=0\n000A")
    assert (await FakeG2Api(pages).get()).state["power_cooling"] == 104
    pages[2149] = PAGES[2149].replace("error_2149=0\n0014", "error_2149=0\n0063")
    dev = await FakeG2Api(pages).get()
    assert dev.state["power_cooling"] is None and "power_cooling" in dev.unavailable


@pytest.mark.asyncio
async def test_optional_page_missing_makes_only_its_entities_unavailable():
    api = FakeG2Api(fail={2113})  # unit without cooling
    api.slow_every = 1  # settings pages are "slow": tried on slow polls only
    dev = await api.get()
    assert "switch_cooling" in dev.unavailable and dev.state["switch_heating"] is True
    for _ in range(5):
        await api.get()
    assert api._page_failures[2113] >= api_mod.MAX_OPTIONAL_FAILURES
    assert api.stats.page(2113).given_up == 1
    assert (await api.get()).attributes["diag_blocks_unavailable"] == {"blocks": ["P2113"]}
    assert dev.state["t_outdoor"] == 25.8


@pytest.mark.asyncio
async def test_required_page_failure():
    with pytest.raises(EcoforestError):
        await FakeG2Api(fail={2149}).get()
    api = FakeG2Api()
    await api.get()
    api.fail.add(2149)
    dev = await api.get()  # busy once: last values kept
    assert dev.state["power_cooling"] == 10400


@pytest.mark.asyncio
async def test_writes_use_the_web_ui_format_and_reread_the_page():
    api = FakeG2Api()
    await api.get()
    for _ in range(3):
        await api.get()  # past the slow cycle: settings pages are not read on these polls
    api.bodies.clear()
    api.pages[2108] = _page(2108, ["ECU=0000"])
    dev = await api.turn_switch("switch_heating", False)
    assert api.bodies[0] == "idOperacion=2011&dir=1552&num=1&0"
    assert "idOperacion=2108" in api.bodies  # written page read back at once
    assert dev.state["switch_heating"] is False

    api.bodies.clear()
    await api.set_numeric_value("number_dhw_setpoint", 48.5)
    assert api.bodies[0] == "idOperacion=2012&dir=6106&num=1&01e5"
    api.bodies.clear()
    await api.set_raw_value("select_main_state", 0)
    assert api.bodies[0] == "idOperacion=2012&dir=6100&num=1&0000"
    api.bodies.clear()
    await api.turn_switch("button_reset_alarms", True)
    assert api.bodies[0] == "idOperacion=2012&dir=6755&num=1&0001"
    api.bodies.clear()
    await api.set_numeric_value("number_heating_stop_temperature", -2.5)
    assert api.bodies[0] == "idOperacion=2012&dir=6159&num=1&ffe7"


@pytest.mark.asyncio
async def test_write_guards():
    api = FakeG2Api()
    await api.get()
    with pytest.raises(NotWritableError):
        await api.set_raw_value("select_bus_program", 1)     # G1 only
    with pytest.raises(NotWritableError):
        await api.turn_switch("t_outdoor", True)
    with pytest.raises(ValueError):
        await api.set_numeric_value("number_dhw_setpoint", 90)
    refused = FakeG2Api(write_reply="error_{op}=-4\n0")
    await refused.get()
    with pytest.raises(EcoforestError):
        await refused.turn_switch("switch_dhw", True)


@pytest.mark.asyncio
async def test_dump_reads_pages_and_probes_only():
    api = FakeG2Api()
    await api.get()
    api.bodies.clear()
    result = await api.dump(pause=0)
    assert result["protocol"] == PROTOCOL_G2
    assert result["pages"][2148]["lines"][21] == "0102"
    assert result["pages"][2116] == {"header": "error_2116=-1", "lines": []}  # not on this unit
    assert "2002 6100/2" in result["probes"]
    ops = {int(dict(parse_qsl(b))["idOperacion"]) for b in api.bodies}
    assert not ops & {2011, 2012}
    json.dumps(result)


@pytest.mark.asyncio
async def test_only_pages_of_enabled_entities_are_read():
    api = FakeG2Api()
    api.wanted = {"t_outdoor", "switch_heating"}
    await api.get()
    ops = {int(dict(parse_qsl(b))["idOperacion"]) for b in api.bodies}
    assert ops == {2148, 2149, 2151, 2108}


@pytest.mark.asyncio
async def test_connection_error_is_not_retried_as_busy():
    class Down(FakeG2Api):
        async def _post(self, body):
            raise EcoforestConnectionError("down")

    with pytest.raises(EcoforestConnectionError):
        await Down().get()


def test_mappings():
    assert not any(d.get("g2_only") for d in G1_MAPPING.values())
    assert set(g2.G2_SOURCES) <= set(G2_MAPPING) <= set(MAPPING)
    assert "compressor_rpm" not in G2_MAPPING and "diag_requests_total" in G2_MAPPING
    # G2 limits and write addresses replace the G1 ones
    assert G2_MAPPING["number_dhw_setpoint"]["max"] == 80 and G2_MAPPING["number_dhw_setpoint"]["g2_write"] == (1, 6106)
    assert MAPPING["number_dhw_setpoint"]["max"] == 65
    for key, d in G2_MAPPING.items():
        if d["entity_type"] in ("switch", "button", "select") or d.get("is_number"):
            assert d.get("g2_write") or d.get("writable") is False, key
    for lang in ("en", "it"):
        tr = json.loads((BASE / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
        have = {k for p in tr["entity"].values() for k in p}
        assert set(G2_MAPPING) <= have, (lang, set(G2_MAPPING) - have)


def test_parse_page():
    assert g2.parse_page("error_2148=0\r\n0001\r\n0\r\n") == ("error_2148", "0", ["0001"])
    assert g2.parse_page("error_2150=0\n0000\n0\n002C\n0") == ("error_2150", "0", ["0000", "0", "002C"])
    assert g2.parse_page("error_2011=-4\n0")[1] == "-4"
    assert g2.temperature("D8F1") is None and g2.temperature("FF9C") == -10.0

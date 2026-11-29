# Curves, ±4 selectors and user settings — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose heating/cooling curves, the −4…+4 selectors, main state, season change-over, legionella settings and a few read-only values as HA entities.

**Architecture:** Additive definitions in `overrides/registers.py` (same shape as `EXTRA_MAPPING`), new slow request blocks, two small API generalisations (coil selects, integer numbers), translations it/en. No new platforms.

**Tech Stack:** Python 3.13, Home Assistant custom integration, pytest (`tests/test_api.py`, `FakeApi`).

**Spec:** `docs/superpowers/specs/2026-11-29-curves-and-user-settings-design.md`

## Global Constraints
- English in code, Italian names in `it.json` using "riscaldamento"/"raffrescamento".
- SG3/SG4 entities: `enabled_default: False`. All others enabled.
- New blocks `group: "slow"`, except 5058 (`"fast"`).
- Ranges exactly as the gateway pages (see tasks). Never map 5164–5171 for recirculation.
- Version bump to `0.2.0-test35` in `manifest.json`.

## Review Focus
- Negative design outdoor T (−5.0 → raw `ffce`) must read back as −5.0 and be accepted by the number range (min −30).
- Coil select (curve type) must write `idOperacion 2011` with 0/1, not a register write.
- Integer numbers (5180 change-over hours) must not be scaled ×10.
- A disabled SG3/SG4 entity must not cause its block to be read (existing `_block_wanted` logic) — covered by `test_only_blocks_of_enabled_entities_are_read` pattern.
- Legionella time with non-adjacent hour/minute registers (5060 / 5139).

---

### Task 1: API generalisations

**Files:** Modify `custom_components/ecoforest_ecogeo/overrides/api.py` (`set_raw_value`, `set_numeric_value`), `custom_components/ecoforest_ecogeo/entity.py` (unit `"hours"`), `overrides/registers.py` (`_band_time(hour_address, minute_address)`). Test: `tests/test_api.py`.

**Produces:** `set_raw_value(name, value)` writes with `definition["data_type"]` (coil → bool); `set_numeric_value` writes `round(value)` when `definition["type"] == "int"`, else `round(value*10)`; `_band_time(hour_address, minute_address=None)` (default hour+1).

- [ ] Test `test_coil_select_and_int_number_writes`: after Task 2 keys exist — `set_raw_value("select_heating_curve_type_dg1", False)` → `writes[-1] == {"idOperacion": 2011, "dir": 118, "num": 1, 0: 0}`; `set_numeric_value("number_season_change_time", 6)` → `{"idOperacion": 2012, "dir": 5180, "num": 1, "0006": "0006"}`.
- [ ] Implement, run `pytest -q`, expect all pass.

### Task 2: Definitions, blocks, translations

**Files:** Modify `overrides/registers.py`, `translations/it.json`, `translations/en.json`, `manifest.json`. Test: `tests/test_api.py`.

Keys (group suffix `_dg1/_sg2/_sg3/_sg4`; SG3/SG4 disabled):
- `select_heating_curve_type_<g>`: coil C118/C125/C29/C30, options `{True: "curve", False: "fixed"}`.
- `number_heating_curve_flow_<g>`: R36/R37/R93/R107, temperature 20..60.
- `number_heating_curve_outdoor_<g>`: R35/R61/R103/R109, temperature −30..20 (page allows ±99.9; narrowed, inferred).
- `number_heating_curve_room_<g>`: R34/R62/R102/R108, temperature 15..30 (inferred).
- `number_heating_fixed_flow_<g>`: R73/R60/R105/R106, 20..60.
- `select_cooling_curve_type_<g>`: C119/C120/C31/C42.
- `number_cooling_fixed_flow_<g>`: R54/R68/R119/R122, 7..55.
- `number_cooling_curve_flow_low_outdoor_<g>`: R63/R67/R113/R117, 7..55; `number_cooling_curve_flow_high_outdoor_<g>`: R64/R69/R114/R118, 7..55.
- `number_cooling_curve_outdoor_low_<g>`: R65/R70/R111/R115; `number_cooling_curve_outdoor_high_<g>`: R66/R71/R112/R116; temperature 10..45 (inferred).
- `select_heating_offset_<g>`: 5140/5141/5212/5213; `select_cooling_offset_<g>`: 5216–5219; options `{0:"minus_4",1:"minus_2",2:"zero",3:"plus_2",4:"plus_4"}`, int.
- `select_main_state`: 5058, `{0:"off",1:"on",2:"emergency"}`, fast.
- `number_season_winter_temperature` R95, `number_season_summer_temperature` R96 (−20..40 inferred), `number_season_change_time` 5180 int 0..10 unit hours, `number_heating_stop_temperature` R22 (10..30 inferred).
- `switch_legionella` C76; `switch_legionella_<day>` C108..C114 (monday..sunday); `time_legionella` (5060, 5139); `number_legionella_temperature` R72 60..75.
- Read-only: `t_dg1_cooling_setpoint` R98, `t_sg2_cooling_setpoint` R99, `t_sg3_cooling_setpoint` R120 (disabled), `t_sg4_cooling_setpoint` R123 (disabled), `t_buffer_cooling_setpoint` R216, `starts_per_hour` 5283 (int, counter, diagnostic), `heating_regulation` R219, `cooling_regulation` R220 (measurement, diagnostic).

Blocks (all slow unless noted): R 22/1, 34/4, 54/1, 60/14, 93/31 (replaces 97/1), 214/3 (replaces 214/2), 219/2, 5058/1 fast, 5060/1, 5139/3, 5180/1, 5212/8; existing 5281/7 covers 5283. C 29/2, 31/1, 42/1, 76/1, 108/7, 118/3, 125/1.

- [ ] Test `test_curves_offsets_and_user_settings`: FakeApi with dump values R34=200, R35=−50 (`ffce`), R36=290, R73=378, R37=278, R60=350, R61=−50, R62=200, R54=170, R63=160, R64=135, R65=240, R66=340, 5140=2, 5141=2, 5058=1, R95=120, R96=260, 5180=5, R22=220, R72=600, 5060=12, 5139=50; coils 118="1", 119="0", 76="1", 113="1" → state `select_heating_curve_type_dg1 is True`, `number_heating_curve_outdoor_dg1 == -5.0`, `number_heating_fixed_flow_dg1 == 37.8`, `number_cooling_curve_flow_low_outdoor_dg1 == 16.0`, `select_heating_offset_dg1 == 2`, `select_main_state == 1`, `number_season_change_time == 5`, `time_legionella == time(12, 50)`, `switch_legionella_saturday is True`; `MAPPING["select_heating_offset_sg3"]["enabled_default"] is False`.
- [ ] Existing `test_every_key_has_a_translation_and_unique_addresses` and `test_every_mapped_address_is_covered_by_a_request` must pass with the new keys.
- [ ] Bump version, run `pytest -q`, commit, push `dev/parallel-test` and `master`.

# Climatic curves, ±4 selectors and user settings — design (approved 2026-11-29)

## Intent
Expose in Home Assistant the settings the user changes on the monitor (curves, −4…+4 selectors,
main on/off, legionella, season change-over) so automations (PV surplus on the technical buffer)
and other users of the integration have the complete table. Source: gateway pages hc1/f1/on-off/
calefaccion/frio_pasivo/acs-legionela (read 29/11/2026), values checked against dump 29/11 09:35.

## Scope
- Heating curves DG1/SG2/SG3/SG4: type (climatic curve / fixed temperature) coil select
  (C118, C125, C29, C30), flow at design outdoor T (R36, R37, R93, R107), design outdoor T
  (R35, R61, R103, R109), design room T = second point (R34, R62, R102, R108), fixed flow (R73, R60, R105, R106).
- Cooling curves: type coil (C119, C120, C31, C42), fixed flow (R54, R68, R119, R122), curve flow at
  low/high outdoor T (R63/R64, R67/R69, R113/R114, R117/R118), outdoor T low/high (R65/R66, R70/R71, R111/R112, R115/R116).
- ±4 selectors: heating 5140/5141/5212/5213, cooling 5216–5219 (0..4 = −4/−2/0/+2/+4 °C).
- Main state 5058 (off / on / emergency).
- Season change-over: winter R95, summer R96, change time 5180 (h); heating stop outdoor T R22.
- Legionella: enable C76, days C108–C114, time 5060:5139, temperature R72 (60..75).
- Read only: cooling setpoints R98/R99/R120/R123, cooling buffer setpoint R216, starts per hour (computed
  later as starts / hours: 5283 is not the monitor's value),
  heating/cooling regulation R219/R220.
- SG3/SG4 entities created **disabled by default** (user request); everything else enabled.

## Approaches
- Coil-based selects (chosen): extend `set_raw_value` to write the definition's data type, so the
  curve type is a select ("Curva climatica" / "Temperatura fissa") like on the monitor.
- Switch per curve type (rejected: "on/off" does not say what fixed means).

## Constraints
- All new blocks in the slow group (settings change rarely) except 5058 (fast): low gateway load.
- Ranges from the gateway pages (set_reg min/max). Never expose recirculation schedule 5164–5171
  (= monthly energy counters on this firmware).
- Writes tested with the user at the monitor; README caution already covers writable settings.

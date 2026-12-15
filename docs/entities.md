# Entities

[Back to the README](../README.md)

The full list of entities, with the Modbus register of each one, is in [entities_list.md](entities_list.md).
It has separate tables for the entities that are enabled and disabled by default.

## BMS remote control (BUS)

The "(BUS)" entities are Ecoforest's BUS control registers (the name Ecoforest's Modbus guide uses). They only have an
effect when **Installer → Configuration → Remote control → BMS remote control → Enable** is ticked on the monitor,
so they are all **created disabled**. Enable the ones you need, for example to store PV surplus in the DHW tank or the
buffer from a Home Assistant automation:

- a **demand** and a **setpoint** must both be sent: with a DHW demand and a DHW setpoint (BUS), that setpoint becomes the
  DHW setpoint in force; with a DG1 / SG2 heating demand, the BUS heating setpoint becomes the group setpoint
  (DG1 = buffer tank: the charge stops at setpoint + heating ΔT);
- setting the demand back to "none" returns to the monitor's own setpoints (DHW: at the next time-band change);
- a BUS setpoint of 0 means "no BUS value";
- the setpoints in force (`t_dhw_setpoint_effective`, `t_buffer_heating_setpoint`, `t_dg1_heating_setpoint`,
  `t_sg2_heating_setpoint`) are read every poll, so the effect is visible within a poll;
- "Working program (BUS)" offers keyboard / winter / summer: other values showed winter on the monitor;
  "Monitor program" (`program_mode`) is the program chosen at the keyboard and does not follow the BUS program.

Tested on an ecoGEO 1-9 HTR B3 (controller software 0.4.18, Easynet gateway V1): on/off, heat pump state and program (BUS), DHW, DG1 and SG2 demands, DHW / DG1 / SG2
heating setpoints. **Not tested** (same registers for the other groups and services; please report if you can test
them): SG3 / SG4 demands and setpoints, pool demand and setpoint, cooling setpoints (BUS), thermostat setpoints
(Th-Tune thermostats only).

The surplus control and consumption limit registers (7002/7003, 2000/2001) are not mapped: without an Ecoforest
e-manager they had no effect (3 minutes with 0.9 kW exported to the grid; 1.2 kW limit), because the e-manager is what
measures the grid. PV surplus can be handled from Home Assistant with the BUS entities and the power limitations.

## Diagnostics

Seven diagnostic sensors, disabled by default, show how the integration loads the gateway: duration and requests
of the last poll, and, since Home Assistant started, requests sent, block reads that failed after every retry,
retries (the gateway answered busy, -4/-5, or garbage), failed polls and optional blocks that stopped responding
(listed in the `blocks` attribute). While polls fail (e.g. the gateway cannot be reached) every entity is
unavailable, these sensors too: the failed polls show up in "Failed polls" once the gateway answers again.
*Settings → Devices → Ecoforest → Download diagnostics* gives the same counters per block, with the host and the
credentials removed: attach it to an issue.

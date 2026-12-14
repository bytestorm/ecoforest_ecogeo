[![SWUbanner](https://raw.githubusercontent.com/vshymanskyy/StandWithUkraine/main/banner-direct-single.svg)](https://stand-with-ukraine.pp.ua/)

Ecoforest EcoGeo heat pump integration PoC (proof of concept, thus may lack features or stability)

To install this integration, add this GitHub Repo to the HACS Custom Repositories or use the button below

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=bytestorm&repository=ecoforest_ecogeo&category=integration)

After installing the integration in HACS
- Restart Home Assistant 
- Go to "Settings" -> "Devices & Services" -> "Add integration"
- Look for "Ecoforest Ecogeo" integration to start setting it up
- For "Ecoforest Easynet URL" use the web interface address of your heat pump (e.g. http://192.168.1.200/)
- Username is your heat pump serial number (same as its web interface)
- Password is the first 8 characters of the original wireless network password (same as its web interface)
- Optionally, you can specify an alias that will be used instead of the model name to generate entity prefixes


> [!CAUTION]
> **WRITABLE SETTINGS — USE AT YOUR OWN RISK / IMPOSTAZIONI MODIFICABILI — A TUO RISCHIO**
>
> Every number, switch, select and time entity of this integration writes **directly** into the heat pump
> controller, exactly as if you changed the value on the monitor. Wrong values (power limitations, setpoints,
> climatic curves, differentials, BMS demands) can make the heat pump work badly, stop it, raise alarms or block it.
> **Write down (or dump with the `dump_registers` service) the current values before changing anything**, change one value
> at a time, and check the result on the monitor.
>
> Ogni numero, interruttore, selettore e orario di questa integrazione scrive **direttamente** nel controllore della
> pompa di calore, come se cambiassi il valore dal monitor. Valori sbagliati possono causare malfunzionamenti,
> allarmi o il blocco della pompa. **Annota i valori attuali (o fai un dump con il servizio `dump_registers`) prima di
> modificare qualsiasi cosa**, cambia un valore alla volta e controlla il risultato sul monitor.

> [!IMPORTANT]
> **Upgrading from the original integration / earlier test builds**
> - Removed duplicates: the BMS state sensor (use the "Heat pump state (BUS)" select), the compressor state
>   (use "Working mode"), the split counters (working hours L/H, starts and starts ×1000, software version 1/2/3),
>   now single entities. Removed entities are deleted from the registry automatically.
> - Entities that are not used on most installations (SG3/SG4, pool activation and pool settings, legionella day switches, scroll and air-unit
>   temperatures, read-only twins of the DHW numbers) are disabled once on upgrade; enable them in
>   Settings → Entities if you need them.
> - The device clock (`device_clock`) is now disabled by default: it changes every minute and fills the logbook.
>   It is disabled once on upgrade; entities you re-enabled after an earlier upgrade stay enabled.
> - `power_output` ("Useful output power") changed meaning: it was cooling + heating power, now it is the power
>   delivered for the current season (heating in winter, cooling in summer), or PF × electric power when the HTR heat
>   recovery delivers more. The entity ID is the same, so its history shows a step at the upgrade.
> - The rolling 12-month energy sensors (`energy_*_year`) have no state class: they go down when a month leaves the
>   window, which the long-term statistics would record as negative energy. Use the monthly sensors in the energy dashboard.
> - Register dumps are written to `/config/ecoforest_dumps/` (was `/config`).

------------

Custom visualization:

![flow](https://github.com/bytestorm/ecoforest_ecogeo/blob/master/flow.png?raw=true)

<details>
  <summary>Details...</summary>
  
  This card is built using [power-flow-card-plus](https://github.com/flixlix/power-flow-card-plus). You can install it with HACS.<br />
  Just replace entity prefixes (ebfhbb in my case) with the model name or the alias of your heat pump.


```yaml
type: custom:power-flow-card-plus
entities:
  grid:
    entity: sensor.ebfhbb_power_electric
    display_state: one_way_no_zero
    name: Consumption
    color:
      consumption:
        - 78
        - 122
        - 39
  home:
    entity: sensor.ebfhbb_power_output
    icon: mdi:hvac
    subtract_individual: false
    override_state: true
    secondary_info:
      entity: sensor.ebfhbb_t_outdoor
      unit_of_measurement: °C
      decimals: 1
  individual:
    - entity: sensor.ebfhbb_power_cooling
      display_zero_state: false
      name: Cooling
      secondary_info:
        entity: sensor.ebfhbb_t_cooling
        unit_of_measurement: °C
        display_zero: false
        decimals: 1
      icon: mdi:snowflake
      display_zero: true
      color:
        - 0
        - 213
        - 255
    - entity: sensor.ebfhbb_power_heating
      display_zero: true
      name: Heating
      icon: mdi:heating-coil
      secondary_info:
        entity: sensor.ebfhbb_t_heating
        unit_of_measurement: °C
      color:
        - 203
        - 37
        - 37
      decimals: 1
      display_zero_state: false
    - name: DHW
      icon: mdi:water-boiler
      color:
        - 212
        - 154
        - 28
      decimals: 1
      display_zero: true
      secondary_info:
        entity: sensor.ebfhbb_t_dhw
        unit_of_measurement: °C
        decimals: 1
      display_zero_state: false
      entity: '0'
clickable_entities: true
display_zero_lines:
  mode: show
  transparency: 50
  grey_color:
    - 189
    - 189
    - 189
use_new_flow_rate_model: true
w_decimals: 0
kw_decimals: 1
min_flow_rate: 5
max_flow_rate: 5
max_expected_power: 2000
min_expected_power: 0.01
watt_threshold: 1000
transparency_zero_lines: 0
disable_dots: true
```
</details>

------------

## Tested on

Ecoforest ecoGEO 1-9 HTR B3, controller software 0.4.18 (BC15_HP_V04_B18), Easynet gateway V1.
SG3/SG4, pool and the scroll / air-unit temperatures are mapped from the gateway pages but could not be
checked on this installation: they are created disabled.

## Easynet G2 gateway (EGW24 firmware) — experimental

The 2024 ecoGEO heat pumps come with a newer gateway: the web interface shows a gateway version like
`EGW24_v01.05` and an API version like `HP24_Gateway_v01.XX`. This gateway does not answer the register reads
of the older gateway, so the integration reads the same pages as the gateway's own web interface.
The integration finds the kind of gateway by itself at the first connection. Nothing changes for the older gateway.

- Use the same address as in your browser for "Ecoforest Easynet URL", with `http://` or `https://` and the port
  if there is one.
- The device and the entity IDs get the prefix `egw24` (for example `sensor.egw24_t_outdoor`), unless you set an alias.
- G2 entities: outdoor, production and brine temperatures and pressures, pump speeds, heating / cooling / electric
  power, COP / EER / PF, working mode, buffer and DHW temperatures, group setpoints, alarm, energy of today and of
  this month, monthly SPF, and these writable settings: heat pump on / off, heating / cooling / DHW on / off,
  legionella on / off, DHW setpoint and DT, HTR setpoint, buffer start DTs, heating cut-off outdoor temperature,
  alarm reset.
- **Not checked by the maintainers yet.** The page layout comes from PR #21 (ecoGEO, EGW24_v01.05),
  [easynet-web](https://github.com/mcalvete/easynet-web) (ecoGEO) and
  [ecoforest_ecoair_egw24](https://github.com/arnkit/ecoforest_ecoair_egw24) (ecoAIR). Compare the values
  with the web interface before you trust them, and try the writable settings one at a time.
- The `dump_registers` service saves the raw pages of a G2 gateway: attach the file to your issue.

## Diagnostics

Seven diagnostic sensors, disabled by default, show how the integration loads the gateway: duration and requests
of the last poll, and, since Home Assistant started, requests sent, block reads that failed after every retry,
retries (the gateway answered busy, -4/-5, or garbage), failed polls and optional blocks that stopped responding
(listed in the `blocks` attribute). While polls fail (e.g. the gateway cannot be reached) every entity is
unavailable, these sensors too: the failed polls show up in "Failed polls" once the gateway answers again.
*Settings → Devices → Ecoforest → Download diagnostics* gives the same counters per block, with the host and the
credentials removed: attach it to an issue.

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
| Poll duration | Durata lettura | `diag_poll_duration` | — (counted by the integration) | no |
| Requests in the last poll | Richieste nell'ultima lettura | `diag_poll_requests` | — (counted by the integration) | no |
| Requests to the gateway | Richieste al gateway | `diag_requests_total` | — (counted by the integration) | no |
| Failed block reads | Letture di blocchi fallite | `diag_read_failures` | — (counted by the integration) | no |
| Read retries (gateway busy) | Letture ripetute (gateway occupato) | `diag_read_retries` | — (counted by the integration) | no |
| Failed polls | Letture complete fallite | `diag_failed_polls` | — (counted by the integration) | no |
| Blocks not responding | Blocchi che non rispondono | `diag_blocks_unavailable` | — (counted by the integration) | no |

Tested on the unit above: on/off, heat pump state and program (BUS), DHW, DG1 and SG2 demands, DHW / DG1 / SG2
heating setpoints. **Not tested** (same registers for the other groups and services; please report if you can test
them): SG3 / SG4 demands and setpoints, pool demand and setpoint, cooling setpoints (BUS), thermostat setpoints
(Th-Tune thermostats only).

The surplus control and consumption limit registers (7002/7003, 2000/2001) are not mapped: without an Ecoforest
e-manager they had no effect (3 minutes with 0.9 kW exported to the grid; 1.2 kW limit), because the e-manager is what
measures the grid. PV surplus can be handled from Home Assistant with the BUS entities and the power limitations.

## Entities

The entity ID is `<domain>.<model or alias>_<key>`, for example `sensor.ebfhbb_t_outdoor`.

Registers: `R` = holding register (analog values /10), `C` = coil. *Enabled* = enabled by default.

<details><summary>Sensors (77)</summary>

| Name | Nome | Key | Registers | Enabled |
|---|---|---|---|---|
| Buffer tank temperature (heating probe) | Temperatura accumulo tecnico (sonda riscaldamento) | `t_heating` | R200 | yes |
| Buffer tank temperature (cooling probe) | Temperatura accumulo tecnico (sonda raffrescamento) | `t_cooling` | R201 | yes |
| DHW temperature | Temperatura ACS | `t_dhw` | R8 | yes |
| Production temperature DG1 (heating) | Temperatura di produzione DG1 in riscaldamento | `t_dg1_h` | R3 | yes |
| Production temperature DG1 (cooling) | Temperatura di produzione DG1 in raffrescamento | `t_dg1_c` | R197 | yes |
| Supply temperature SG2 | Temperatura di mandata SG2 | `t_sg2` | R194 | yes |
| Supply temperature SG3 | Temperatura di mandata SG3 | `t_sg3` | R195 | no |
| Supply temperature SG4 | Temperatura di mandata SG4 | `t_sg4` | R196 | no |
| Outdoor temperature | Temperatura esterna | `t_outdoor` | R11 | yes |
| Heating power (condensation) | Potenza di riscaldamento (condensazione) | `power_heating` | R5083 | yes |
| Cooling power (evaporation) | Potenza di raffrescamento (evaporazione) | `power_cooling` | R5185 | yes |
| Power consumption | Potenza elettrica assorbita | `power_electric` | R5082 | yes |
| Useful output power | Potenza utile resa | `power_output` | C127, C128 | yes |
| Brine return temperature | Temperatura ritorno sonde | `t_brine_in` | R2 | yes |
| Brine supply temperature | Temperatura mandata sonde | `t_brine_out` | R1 | yes |
| Brine circuit pressure | Pressione circuito sonde | `p_brine` | R13 | yes |
| Production circuit pressure | Pressione circuito produzione | `p_output` | R14 | yes |
| COP | COP | `cop` | R30 | yes |
| PF | PF | `pf` | R31 | yes |
| DHW setpoint (read only) | Setpoint ACS (sola lettura) | `number_dhw_setpoint` | R17 | no |
| DHW start ΔT (read only) | ΔT avvio ACS (sola lettura) | `number_dhw_dt_start` | R15 | no |
| DHW setpoint with HTR heat recovery (read only) | Setpoint ACS con recupero HTR (sola lettura) | `number_dhw_htr_set` | R59 | no |
| Alarm | Allarme | `alarm` | — | yes |
| Production temperature in | Temperatura ritorno produzione | `t_production_in` | R4 | yes |
| Compressor suction temperature | Temperatura aspirazione compressore | `t_compressor_suction` | R5 | yes |
| Compressor suction pressure | Pressione aspirazione compressore | `p_compressor_suction` | R6 | yes |
| Compressor discharge pressure | Pressione scarico compressore | `p_compressor_discharge` | R7 | yes |
| Air unit outlet temperature | Temperatura uscita aerotermo | `t_airunit_out` | R29 | no |
| Condensation temperature | Temperatura di condensazione | `t_condensation` | R94 | yes |
| Superheat | Surriscaldamento | `superheat` | R132 | yes |
| Expansion valve position | Posizione valvola di espansione | `expansion_valve` | R133 | yes |
| DHW start temperature | Temperatura avvio ACS | `t_dhw_start` | R198 | yes |
| Evaporation temperature | Temperatura di evaporazione | `t_evaporation` | R199 | yes |
| EER | EER | `eer` | R202 | yes |
| Compressor discharge temperature | Temperatura scarico compressore | `t_compressor_discharge` | R203 | yes |
| Thermostat temperature DG1 (BUS) | Temperatura termostato DG1 (BUS) | `t_bus_thermostat_dg1` | R186 | no |
| Thermostat temperature SG2 (BUS) | Temperatura termostato SG2 (BUS) | `t_bus_thermostat_sg2` | R187 | no |
| Thermostat temperature SG3 (BUS) | Temperatura termostato SG3 (BUS) | `t_bus_thermostat_sg3` | R188 | no |
| Thermostat temperature SG4 (BUS) | Temperatura termostato SG4 (BUS) | `t_bus_thermostat_sg4` | R189 | no |
| Compressor RPM | Giri compressore (RPM) | `compressor_rpm` | R5002 | yes |
| Scroll temperature | Temperatura scroll | `t_scroll` | R5004 | no |
| Inverter temperature | Temperatura inverter | `t_inverter` | R5005 | yes |
| Buffer tank heating charge stop temperature | Temperatura fine carica accumulo tecnico (riscaldamento) | `t_buffer_heating_stop` | R5065 | yes |
| Buffer tank heating setpoint | Setpoint accumulo tecnico riscaldamento | `t_buffer_heating_setpoint` | R215 | yes |
| Heating setpoint DG1 | Setpoint riscaldamento DG1 | `t_dg1_heating_setpoint` | R97 | yes |
| Heating setpoint SG2 | Setpoint riscaldamento SG2 | `t_sg2_heating_setpoint` | R5066 | yes |
| SG2 regulation | Regolazione SG2 | `sg2_regulation` | R5210 | yes |
| DHW setpoint in force (time band) | Setpoint ACS in vigore (fascia oraria) | `t_dhw_setpoint_effective` | R214 | yes |
| Production pump | Pompa produzione | `pump_production` | R5033 | yes |
| Brine (source) pump | Pompa captazione | `pump_brine` | R5034 | yes |
| Pause between starts (minutes left) | Pausa tra avviamenti (minuti rimanenti) | `startup_countdown` | R5280 | yes |
| Geothermal share | Quota geotermica | `ground_ratio` | R5296 | yes |
| Alarm status | Stato allarme | `alarm_status` | C50 | yes |
| Active season | Stagione attiva | `season_mode` | C127, C128 | yes |
| Device clock | Orologio dispositivo | `device_clock` | R5093–5097 | no |
| Monitor program (keyboard setting, not the BUS program) | Programma impostato sul monitor | `program_mode` | R5024 | yes |
| Monthly heating energy | Energia di riscaldamento mensile | `energy_heating_month` | R5096, R5097, R5144, R5145, R5146, R5147, R5148, R5149, R5150, R5151, R5152, R5153, R5154, R5155, R5156, R5157, R5158, R5159, R5160, R5161, R5162, R5163, R5164, R5165, R5166, R5167, R5168, R5169, R5170, R5171, R5172, R5173, R5174, R5175, R5176, R5177, R5178, R5179 | yes |
| Annual heating energy | Energia di riscaldamento annuale | `energy_heating_year` | R5096, R5097, R5144, R5145, R5146, R5147, R5148, R5149, R5150, R5151, R5152, R5153, R5154, R5155, R5156, R5157, R5158, R5159, R5160, R5161, R5162, R5163, R5164, R5165, R5166, R5167, R5168, R5169, R5170, R5171, R5172, R5173, R5174, R5175, R5176, R5177, R5178, R5179 | yes |
| Monthly cooling energy | Energia di raffrescamento mensile | `energy_cooling_month` | R5096, R5097, R5144, R5145, R5146, R5147, R5148, R5149, R5150, R5151, R5152, R5153, R5154, R5155, R5156, R5157, R5158, R5159, R5160, R5161, R5162, R5163, R5164, R5165, R5166, R5167, R5168, R5169, R5170, R5171, R5172, R5173, R5174, R5175, R5176, R5177, R5178, R5179 | yes |
| Annual cooling energy | Energia di raffrescamento annuale | `energy_cooling_year` | R5096, R5097, R5144, R5145, R5146, R5147, R5148, R5149, R5150, R5151, R5152, R5153, R5154, R5155, R5156, R5157, R5158, R5159, R5160, R5161, R5162, R5163, R5164, R5165, R5166, R5167, R5168, R5169, R5170, R5171, R5172, R5173, R5174, R5175, R5176, R5177, R5178, R5179 | yes |
| Monthly electrical consumption | Consumo elettrico mensile | `energy_electric_month` | R5096, R5097, R5144, R5145, R5146, R5147, R5148, R5149, R5150, R5151, R5152, R5153, R5154, R5155, R5156, R5157, R5158, R5159, R5160, R5161, R5162, R5163, R5164, R5165, R5166, R5167, R5168, R5169, R5170, R5171, R5172, R5173, R5174, R5175, R5176, R5177, R5178, R5179 | yes |
| Annual electrical consumption | Consumo elettrico annuale | `energy_electric_year` | R5096, R5097, R5144, R5145, R5146, R5147, R5148, R5149, R5150, R5151, R5152, R5153, R5154, R5155, R5156, R5157, R5158, R5159, R5160, R5161, R5162, R5163, R5164, R5165, R5166, R5167, R5168, R5169, R5170, R5171, R5172, R5173, R5174, R5175, R5176, R5177, R5178, R5179 | yes |
| Annual SPF | SPF annuale | `pf_year` | R5096, R5097, R5144, R5145, R5146, R5147, R5148, R5149, R5150, R5151, R5152, R5153, R5154, R5155, R5156, R5157, R5158, R5159, R5160, R5161, R5162, R5163, R5164, R5165, R5166, R5167, R5168, R5169, R5170, R5171, R5172, R5173, R5174, R5175, R5176, R5177, R5178, R5179 | yes |
| Monthly SPF | SPF mensile | `pf_month` | R5096, R5097, R5144, R5145, R5146, R5147, R5148, R5149, R5150, R5151, R5152, R5153, R5154, R5155, R5156, R5157, R5158, R5159, R5160, R5161, R5162, R5163, R5164, R5165, R5166, R5167, R5168, R5169, R5170, R5171, R5172, R5173, R5174, R5175, R5176, R5177, R5178, R5179 | yes |
| Night band | Fascia notturna | `night_band` | C104; R5127–5130 | yes |
| Working mode | Modalità di lavoro | `working_mode` | R5062, R5138; C58, C127, C128, C129 | yes |
| Cooling setpoint DG1 | Setpoint raffrescamento DG1 | `t_dg1_cooling_setpoint` | R98 | yes |
| Cooling setpoint SG2 | Setpoint raffrescamento SG2 | `t_sg2_cooling_setpoint` | R99 | yes |
| Cooling setpoint SG3 | Setpoint raffrescamento SG3 | `t_sg3_cooling_setpoint` | R120 | no |
| Cooling setpoint SG4 | Setpoint raffrescamento SG4 | `t_sg4_cooling_setpoint` | R123 | no |
| Buffer tank cooling setpoint | Setpoint accumulo tecnico raffrescamento | `t_buffer_cooling_setpoint` | R216 | yes |
| Heating regulation | Regolazione riscaldamento | `heating_regulation` | R219 | no |
| Cooling regulation | Regolazione raffrescamento | `cooling_regulation` | R220 | no |
| Compressor working hours | Ore di funzionamento compressore | `working_hours` | R5080, R5081 | yes |
| Compressor starts | Avviamenti compressore | `compressor_starts` | R5281, R5282 | yes |
| Compressor starts per hour | Avviamenti compressore per ora | `starts_per_hour` | R5080, R5081, R5281, R5282 | yes |
| Software version | Versione software | `software_version` | R5285, R5286, R5287 | yes |

</details>

<details><summary>Numbers (writable) (76)</summary>

| Name | Nome | Key | Registers | Enabled |
|---|---|---|---|---|
| DHW setpoint | Setpoint ACS | `number_dhw_setpoint` | R17 | yes |
| DHW start ΔT | ΔT avvio ACS | `number_dhw_dt_start` | R15 | yes |
| DHW setpoint with HTR heat recovery | Setpoint ACS con recupero HTR | `number_dhw_htr_set` | R59 | yes |
| DHW setpoint (BUS) | Setpoint ACS (BUS) | `number_bus_dhw_setpoint` | R134 | no |
| Heating setpoint DG1 (BUS) | Setpoint riscaldamento DG1 (BUS) | `number_bus_heating_dg1_setpoint` | R135 | no |
| Heating setpoint SG2 (BUS) | Setpoint riscaldamento SG2 (BUS) | `number_bus_heating_sg2_setpoint` | R136 | no |
| Heating setpoint SG3 (BUS) — not tested | Setpoint riscaldamento SG3 (BUS) — non testato | `number_bus_heating_sg3_setpoint` | R137 | no |
| Heating setpoint SG4 (BUS) — not tested | Setpoint riscaldamento SG4 (BUS) — non testato | `number_bus_heating_sg4_setpoint` | R138 | no |
| Cooling setpoint DG1 (BUS) — not tested | Setpoint raffrescamento DG1 (BUS) — non testato | `number_bus_cooling_dg1_setpoint` | R139 | no |
| Cooling setpoint SG2 (BUS) — not tested | Setpoint raffrescamento SG2 (BUS) — non testato | `number_bus_cooling_sg2_setpoint` | R140 | no |
| Cooling setpoint SG3 (BUS) — not tested | Setpoint raffrescamento SG3 (BUS) — non testato | `number_bus_cooling_sg3_setpoint` | R141 | no |
| Cooling setpoint SG4 (BUS) — not tested | Setpoint raffrescamento SG4 (BUS) — non testato | `number_bus_cooling_sg4_setpoint` | R142 | no |
| Pool setpoint (BUS) — not tested | Setpoint piscina (BUS) — non testato | `number_bus_pool_setpoint` | R143 | no |
| Thermostat setpoint DG1 (BUS) — not tested | Setpoint termostato DG1 (BUS) — non testato | `number_bus_thermostat_dg1_setpoint` | R176 | no |
| Thermostat setpoint SG2 (BUS) — not tested | Setpoint termostato SG2 (BUS) — non testato | `number_bus_thermostat_sg2_setpoint` | R177 | no |
| Thermostat setpoint SG3 (BUS) — not tested | Setpoint termostato SG3 (BUS) — non testato | `number_bus_thermostat_sg3_setpoint` | R178 | no |
| Thermostat setpoint SG4 (BUS) — not tested | Setpoint termostato SG4 (BUS) — non testato | `number_bus_thermostat_sg4_setpoint` | R179 | no |
| Power limitation minimum DHW | Limitazione potenza minima ACS | `number_compressor_dhw_min` | R74 | yes |
| Power limitation maximum DHW | Limitazione potenza massima ACS | `number_compressor_dhw_max` | R75 | yes |
| Power limitation minimum heating | Limitazione potenza minima riscaldamento | `number_compressor_heating_min` | R76 | yes |
| Power limitation maximum heating | Limitazione potenza massima riscaldamento | `number_compressor_heating_max` | R77 | yes |
| Power limitation minimum cooling | Limitazione potenza minima raffrescamento | `number_compressor_cooling_min` | R78 | yes |
| Power limitation maximum cooling | Limitazione potenza massima raffrescamento | `number_compressor_cooling_max` | R79 | yes |
| Power limitation minimum pool | Limitazione potenza minima piscina | `number_compressor_pool_min` | R80 | no |
| Power limitation maximum pool | Limitazione potenza massima piscina | `number_compressor_pool_max` | R81 | no |
| Power limitation night | Limitazione potenza notturna | `number_night_compressor_limit` | R175 | yes |
| Heating curve DG1: flow at minimum outdoor T | Curva riscaldamento DG1: mandata a T esterna minima | `number_heating_curve_flow_dg1` | R36 | yes |
| Heating curve DG1: minimum outdoor T | Curva riscaldamento DG1: T esterna minima | `number_heating_curve_outdoor_dg1` | R35 | yes |
| Heating curve DG1: maximum outdoor T and minimum flow | Curva riscaldamento DG1: T esterna massima e mandata minima | `number_heating_curve_room_dg1` | R34 | yes |
| Fixed heating temperature DG1 | Temperatura fissa riscaldamento DG1 | `number_heating_fixed_flow_dg1` | R73 | yes |
| Fixed cooling temperature DG1 | Temperatura fissa raffrescamento DG1 | `number_cooling_fixed_flow_dg1` | R54 | yes |
| Cooling curve DG1: flow at minimum outdoor T | Curva raffrescamento DG1: mandata a T esterna minima | `number_cooling_curve_flow_low_outdoor_dg1` | R63 | yes |
| Cooling curve DG1: flow at maximum outdoor T | Curva raffrescamento DG1: mandata a T esterna massima | `number_cooling_curve_flow_high_outdoor_dg1` | R64 | yes |
| Cooling curve DG1: minimum outdoor T | Curva raffrescamento DG1: T esterna minima | `number_cooling_curve_outdoor_low_dg1` | R65 | yes |
| Cooling curve DG1: maximum outdoor T | Curva raffrescamento DG1: T esterna massima | `number_cooling_curve_outdoor_high_dg1` | R66 | yes |
| Heating curve SG2: flow at minimum outdoor T | Curva riscaldamento SG2: mandata a T esterna minima | `number_heating_curve_flow_sg2` | R37 | yes |
| Heating curve SG2: minimum outdoor T | Curva riscaldamento SG2: T esterna minima | `number_heating_curve_outdoor_sg2` | R61 | yes |
| Heating curve SG2: maximum outdoor T and minimum flow | Curva riscaldamento SG2: T esterna massima e mandata minima | `number_heating_curve_room_sg2` | R62 | yes |
| Fixed heating temperature SG2 | Temperatura fissa riscaldamento SG2 | `number_heating_fixed_flow_sg2` | R60 | yes |
| Fixed cooling temperature SG2 | Temperatura fissa raffrescamento SG2 | `number_cooling_fixed_flow_sg2` | R68 | yes |
| Cooling curve SG2: flow at minimum outdoor T | Curva raffrescamento SG2: mandata a T esterna minima | `number_cooling_curve_flow_low_outdoor_sg2` | R67 | yes |
| Cooling curve SG2: flow at maximum outdoor T | Curva raffrescamento SG2: mandata a T esterna massima | `number_cooling_curve_flow_high_outdoor_sg2` | R69 | yes |
| Cooling curve SG2: minimum outdoor T | Curva raffrescamento SG2: T esterna minima | `number_cooling_curve_outdoor_low_sg2` | R70 | yes |
| Cooling curve SG2: maximum outdoor T | Curva raffrescamento SG2: T esterna massima | `number_cooling_curve_outdoor_high_sg2` | R71 | yes |
| Heating curve SG3: flow at minimum outdoor T | Curva riscaldamento SG3: mandata a T esterna minima | `number_heating_curve_flow_sg3` | R93 | no |
| Heating curve SG3: minimum outdoor T | Curva riscaldamento SG3: T esterna minima | `number_heating_curve_outdoor_sg3` | R103 | no |
| Heating curve SG3: maximum outdoor T and minimum flow | Curva riscaldamento SG3: T esterna massima e mandata minima | `number_heating_curve_room_sg3` | R102 | no |
| Fixed heating temperature SG3 | Temperatura fissa riscaldamento SG3 | `number_heating_fixed_flow_sg3` | R105 | no |
| Fixed cooling temperature SG3 | Temperatura fissa raffrescamento SG3 | `number_cooling_fixed_flow_sg3` | R119 | no |
| Cooling curve SG3: flow at minimum outdoor T | Curva raffrescamento SG3: mandata a T esterna minima | `number_cooling_curve_flow_low_outdoor_sg3` | R113 | no |
| Cooling curve SG3: flow at maximum outdoor T | Curva raffrescamento SG3: mandata a T esterna massima | `number_cooling_curve_flow_high_outdoor_sg3` | R114 | no |
| Cooling curve SG3: minimum outdoor T | Curva raffrescamento SG3: T esterna minima | `number_cooling_curve_outdoor_low_sg3` | R111 | no |
| Cooling curve SG3: maximum outdoor T | Curva raffrescamento SG3: T esterna massima | `number_cooling_curve_outdoor_high_sg3` | R112 | no |
| Heating curve SG4: flow at minimum outdoor T | Curva riscaldamento SG4: mandata a T esterna minima | `number_heating_curve_flow_sg4` | R107 | no |
| Heating curve SG4: minimum outdoor T | Curva riscaldamento SG4: T esterna minima | `number_heating_curve_outdoor_sg4` | R109 | no |
| Heating curve SG4: maximum outdoor T and minimum flow | Curva riscaldamento SG4: T esterna massima e mandata minima | `number_heating_curve_room_sg4` | R108 | no |
| Fixed heating temperature SG4 | Temperatura fissa riscaldamento SG4 | `number_heating_fixed_flow_sg4` | R106 | no |
| Fixed cooling temperature SG4 | Temperatura fissa raffrescamento SG4 | `number_cooling_fixed_flow_sg4` | R122 | no |
| Cooling curve SG4: flow at minimum outdoor T | Curva raffrescamento SG4: mandata a T esterna minima | `number_cooling_curve_flow_low_outdoor_sg4` | R117 | no |
| Cooling curve SG4: flow at maximum outdoor T | Curva raffrescamento SG4: mandata a T esterna massima | `number_cooling_curve_flow_high_outdoor_sg4` | R118 | no |
| Cooling curve SG4: minimum outdoor T | Curva raffrescamento SG4: T esterna minima | `number_cooling_curve_outdoor_low_sg4` | R115 | no |
| Cooling curve SG4: maximum outdoor T | Curva raffrescamento SG4: T esterna massima | `number_cooling_curve_outdoor_high_sg4` | R116 | no |
| Season change-over: winter outdoor T | Cambio stagione: T esterna inverno | `number_season_winter_temperature` | R95 | yes |
| Season change-over: summer outdoor T | Cambio stagione: T esterna estate | `number_season_summer_temperature` | R96 | yes |
| Season change-over: change time | Cambio stagione: tempo di cambio | `number_season_change_time` | R5180 | yes |
| Heating stop outdoor T | T esterna stop riscaldamento | `number_heating_stop_temperature` | R22 | yes |
| Legionella temperature | Antilegionella temperatura | `number_legionella_temperature` | R72 | yes |
| Cooling stop outdoor T | T esterna stop raffrescamento | `number_cooling_stop_temperature` | R125 | yes |
| Buffer tank heating start ΔT | ΔT avvio accumulo tecnico riscaldamento | `number_buffer_heating_start_dt` | R58 | yes |
| Buffer tank cooling start ΔT | ΔT avvio accumulo tecnico raffrescamento | `number_buffer_cooling_start_dt` | R55 | yes |
| Heating ΔT | ΔT riscaldamento | `number_heating_dt` | R154 | yes |
| Heating flow ΔT | ΔT mandata riscaldamento | `number_heating_flow_dt` | R155 | yes |
| Cooling ΔT | ΔT raffrescamento | `number_cooling_dt` | R156 | yes |
| Cooling flow ΔT | ΔT mandata raffrescamento | `number_cooling_flow_dt` | R157 | yes |
| Dew point ΔT | ΔT punto di rugiada | `number_dew_point_dt` | R50 | yes |
| DHW ΔT (installer) | ΔT ACS (installatore) | `number_dhw_dt_installer` | R217 | yes |

</details>

<details><summary>Selects (writable) (26)</summary>

| Name | Nome | Key | Registers | Enabled |
|---|---|---|---|---|
| Heat pump state (BUS) | Stato pompa di calore (BUS) | `select_hp_state` | R5220 | no |
| Working program (BUS) | Programma di lavoro (BUS) | `select_bus_program` | R5221 | no |
| DHW demand (BUS) | Richiesta ACS (BUS) | `select_demand_dhw` | R5222 | no |
| Pool demand (BUS) — not tested | Richiesta piscina (BUS) — non testato | `select_demand_pool` | R5223 | no |
| DG1 demand (BUS) | Richiesta DG1 (BUS) | `select_demand_dg1` | R5224 | no |
| SG2 demand (BUS) | Richiesta SG2 (BUS) | `select_demand_sg2` | R5225 | no |
| SG3 demand (BUS) — not tested | Richiesta SG3 (BUS) — non testato | `select_demand_sg3` | R5226 | no |
| SG4 demand (BUS) — not tested | Richiesta SG4 (BUS) — non testato | `select_demand_sg4` | R5227 | no |
| Heating curve type DG1 | Tipo curva riscaldamento DG1 | `select_heating_curve_type_dg1` | C118 | yes |
| Cooling curve type DG1 | Tipo curva raffrescamento DG1 | `select_cooling_curve_type_dg1` | C119 | yes |
| Heating curve type SG2 | Tipo curva riscaldamento SG2 | `select_heating_curve_type_sg2` | C125 | yes |
| Cooling curve type SG2 | Tipo curva raffrescamento SG2 | `select_cooling_curve_type_sg2` | C120 | yes |
| Heating curve type SG3 | Tipo curva riscaldamento SG3 | `select_heating_curve_type_sg3` | C29 | no |
| Cooling curve type SG3 | Tipo curva raffrescamento SG3 | `select_cooling_curve_type_sg3` | C31 | no |
| Heating curve type SG4 | Tipo curva riscaldamento SG4 | `select_heating_curve_type_sg4` | C30 | no |
| Cooling curve type SG4 | Tipo curva raffrescamento SG4 | `select_cooling_curve_type_sg4` | C42 | no |
| Heating offset DG1 | Correzione riscaldamento DG1 | `select_heating_offset_dg1` | R5140 | yes |
| Cooling offset DG1 | Correzione raffrescamento DG1 | `select_cooling_offset_dg1` | R5216 | yes |
| Heating offset SG2 | Correzione riscaldamento SG2 | `select_heating_offset_sg2` | R5141 | yes |
| Cooling offset SG2 | Correzione raffrescamento SG2 | `select_cooling_offset_sg2` | R5217 | yes |
| Heating offset SG3 | Correzione riscaldamento SG3 | `select_heating_offset_sg3` | R5212 | no |
| Cooling offset SG3 | Correzione raffrescamento SG3 | `select_cooling_offset_sg3` | R5218 | no |
| Heating offset SG4 | Correzione riscaldamento SG4 | `select_heating_offset_sg4` | R5213 | no |
| Cooling offset SG4 | Correzione raffrescamento SG4 | `select_cooling_offset_sg4` | R5219 | no |
| Heat pump on/off (monitor) | Accensione pompa di calore (monitor) | `select_main_state` | R5058 | yes |
| Legionella day | Antilegionella giorno | `select_legionella_day` | C108–114 | yes |

</details>

<details><summary>Switches (writable) (17)</summary>

| Name | Nome | Key | Registers | Enabled |
|---|---|---|---|---|
| Heating | Riscaldamento | `switch_heating` | C105 | yes |
| Cooling | Raffrescamento | `switch_cooling` | C107 | yes |
| User activation DHW | Attivazione ACS (utente) | `switch_dhw` | C106 | yes |
| DG1 activation | Attivazione DG1 | `switch_dg1_output` | C60 | yes |
| SG2 activation | Attivazione SG2 | `switch_sg2_output` | C57 | yes |
| Pool activation | Attivazione piscina | `switch_pool_output` | C65 | no |
| Pool device activation | Attivazione dispositivo piscina | `switch_pool_device_output` | C61 | yes |
| On/off (BUS) | Accensione (BUS) | `switch_bms_onoff` | C53 | no |
| Night band enabled | Fascia notturna abilitata | `switch_night_band` | C104 | yes |
| Legionella protection | Antilegionella | `switch_legionella` | C76 | yes |
| Legionella Monday | Antilegionella lunedì | `switch_legionella_monday` | C108 | no |
| Legionella Tuesday | Antilegionella martedì | `switch_legionella_tuesday` | C109 | no |
| Legionella Wednesday | Antilegionella mercoledì | `switch_legionella_wednesday` | C110 | no |
| Legionella Thursday | Antilegionella giovedì | `switch_legionella_thursday` | C111 | no |
| Legionella Friday | Antilegionella venerdì | `switch_legionella_friday` | C112 | no |
| Legionella Saturday | Antilegionella sabato | `switch_legionella_saturday` | C113 | no |
| Legionella Sunday | Antilegionella domenica | `switch_legionella_sunday` | C114 | no |

</details>

<details><summary>Times (writable) (3)</summary>

| Name | Nome | Key | Registers | Enabled |
|---|---|---|---|---|
| Night band start | Inizio fascia notturna | `time_night_band_start` | R5127, R5128 | yes |
| Night band end | Fine fascia notturna | `time_night_band_end` | R5129, R5130 | yes |
| Legionella time | Antilegionella ora | `time_legionella` | R5060, R5139 | yes |

</details>

<details><summary>Buttons (1)</summary>

| Name | Nome | Key | Registers | Enabled |
|---|---|---|---|---|
| Reset alarms | Reset allarmi | `button_reset_alarms` | C83 | yes |

</details>


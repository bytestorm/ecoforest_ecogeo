[![SWUbanner](https://raw.githubusercontent.com/vshymanskyy/StandWithUkraine/main/banner-direct-single.svg)](https://stand-with-ukraine.pp.ua/)

# Ecoforest ecoGEO for Home Assistant

A Home Assistant custom integration for Ecoforest ecoGEO heat pumps. It reads and changes the values of the heat
pump through the Easynet gateway on your local network, the same way the gateway's web interface does. No cloud is
needed.

> This is an unofficial project. It is not made, approved or supported by Ecoforest. See
> [Trademarks and brand images](#trademarks-and-brand-images).

> [!CAUTION]
> **WRITABLE SETTINGS — USE AT YOUR OWN RISK**
>
> Every number, switch, select and time entity of this integration writes **directly** into the heat pump
> controller, exactly as if you changed the value on the monitor. Wrong values (power limitations, setpoints,
> climatic curves, differentials, BMS demands) can make the heat pump work badly, stop it, raise alarms or block it.
> **Write down (or dump with the `dump_registers` service) the current values before changing anything**, change one value
> at a time, and check the result on the monitor.

## Requirements

- Home Assistant 2026.3 or later.
- An Ecoforest ecoGEO heat pump with an Easynet gateway that Home Assistant can reach on the local network.
- The login of the gateway's web interface: the serial number of the heat pump and the first 8 characters of the
  original Wi-Fi password.

## Installation

### From the Marketplace

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=bytestorm&repository=ecoforest_ecogeo&category=integration)

1. Click the button above. It opens this repository in the Marketplace of your Home Assistant
   (**Settings → Marketplace**). Until the integration is in the Marketplace catalog, the Marketplace offers to add
   it as a custom repository first.
2. Download the integration.
3. Restart Home Assistant.

### By hand

1. Download the [latest release](https://github.com/bytestorm/ecoforest_ecogeo/releases/latest).
2. Copy its `custom_components/ecoforest_ecogeo/` folder to `/config/custom_components/ecoforest_ecogeo/` in
   Home Assistant.
3. Restart Home Assistant.

Upgrading from an earlier version? See the [release notes](docs/release-notes/v1.0.0.md).

## Setup

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ecoforest_ecogeo)

1. Go to **Settings → Devices & services → Add integration** and pick **Ecoforest Ecogeo**, or use the button above.
2. Fill in the form:
   - **Ecoforest Easynet URL:** the address of the gateway's web interface, for example `http://192.168.1.200/`.
   - **Username:** the serial number of the heat pump, the same as for the web interface.
   - **Password:** the first 8 characters of the original Wi-Fi password, the same as for the web interface.
   - **Alias** (optional): a name to use in the entity IDs instead of the heat pump model.
3. The integration connects to the gateway and adds the heat pump as a device.

## Dashboard example

[docs/dashboard.md](docs/dashboard.md) shows a dashboard card for the heating, cooling and DHW power,
with its YAML.

## Entities

The integration creates about 200 entities: sensors, numbers, selects, switches, times and a button.
[docs/entities.md](docs/entities.md) explains how to use them (BMS remote control and the diagnostic sensors) and links to
the full list.

## Disclaimer

This software is provided "as is", without warranty of any kind. It is not guaranteed to work with your heat pump,
or to work at all. You use it at your own risk. The developers are not responsible for any damage, loss or other
problem that comes from using it, including damage to your heat pump, your heating or cooling system, or your
property. See sections 7 and 8 of the Apache License 2.0 in [`LICENSE`](LICENSE).

## Trademarks and brand images

- Ecoforest, ecoGEO and Easynet are trademarks or registered trademarks of their owner. This project uses these
  names only to say which devices it works with.
- This project is not affiliated with, endorsed by, sponsored by or supported by Ecoforest. Do not contact
  Ecoforest about problems with it.
- The icon in `custom_components/ecoforest_ecogeo/brand/` shows the Ecoforest logo. The logo and its rights belong
  to its owner. It is here only so that Home Assistant can show which brand the integration is for, as Home
  Assistant does for other brands. This project claims no rights in it.

## Credits

- Original integration: [bytestorm](https://github.com/bytestorm).
- Register map and writable settings: [FridrickF](https://github.com/FridrickF).

## License

Apache License 2.0, see [`LICENSE`](LICENSE). The license does not cover the Ecoforest names and logo (see above).

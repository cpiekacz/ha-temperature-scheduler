# Temperature Scheduler for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories/)
[![Validate](https://github.com/cpiekacz/ha-temperature-scheduler/actions/workflows/validate.yml/badge.svg)](https://github.com/cpiekacz/ha-temperature-scheduler/actions/workflows/validate.yml)
![Home Assistant 2026.11+](https://img.shields.io/badge/Home%20Assistant-2026.11%2B-blue.svg)

Weekly temperature schedules for thermostats, heat pumps and other devices, edited in a
dashboard card. Each schedule sets a `climate`, `number` or `input_number` entity block by
block, has its own on/off switch for holidays, and follows a one-time wake-up time that moves
the morning blocks of every schedule at once. No helpers, no automations.

![Temperature Scheduler card](docs/images/card-light.png)

| Block editor | One-time wake-up | Dark theme |
| --- | --- | --- |
| ![Block editor](docs/images/editor-light.png) | ![Wake-up dialog](docs/images/wake-light.png) | ![Card in the dark theme](docs/images/card-dark.png) |

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [The card](#the-card)
- [Wake-up](#wake-up)
- [Entities](#entities)
- [Actions](#actions)
- [Automation examples](#automation-examples)
- [How it decides when to write](#how-it-decides-when-to-write)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Removal](#removal)
- [Development](#development)

## Features

- **Any number of schedules.** Each schedule controls one entity: a thermostat
  (`climate.set_temperature`), a `number` (for example the hot water target of a heat pump)
  or an `input_number`. The temperature range and step come from that entity.
- **Weekly program with blocks.** Every day from 00:00 to 24:00 is split into blocks, each
  with its own temperature. At each block boundary the schedule sets the new temperature.
- **On/off switch per schedule.** Turn a schedule off for a holiday and the device keeps its
  last value. Turning it on applies the current block right away.
- **One-time wake-up.** Get up at 05:00 tomorrow, or late on a day off, and the morning
  blocks of all schedules move by the difference to your typical wake-up time, for that day
  only.
- **Dashboard card.** Monday to Sunday with colored blocks and their temperatures, a line for
  now, the current temperature and the next change. Click the card to edit the blocks with
  drag handles, typed times and copy/paste between days. The card loads automatically; there
  is no resource to add.
- **Configured in the UI.** Schedules are added and changed on the page of the integration.
  Everything is stored in Home Assistant, so backups include it.

## Requirements

- Home Assistant **2026.11** or newer.
- For each schedule, an entity that accepts a temperature: a `climate` entity with a single
  target temperature, a `number` or an `input_number`.

## Installation

### HACS (custom repository)

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=cpiekacz&repository=ha-temperature-scheduler&category=integration)

1. In Home Assistant open **HACS** (on 2026.11 and newer: **Settings** › **Marketplace**).
2. Open the ⋮ menu › **Custom repositories**.
3. Enter `https://github.com/cpiekacz/ha-temperature-scheduler`, choose the type
   **Integration** and select **Add**.
4. Search for **Temperature Scheduler**, open it and select **Download**.
5. Restart Home Assistant.

### Manual

1. Download this repository (**Code** › **Download ZIP**) and unpack it.
2. Copy `custom_components/temperature_scheduler` into the `custom_components` folder of your
   Home Assistant configuration, so that you have
   `<config>/custom_components/temperature_scheduler/manifest.json`.
3. Restart Home Assistant.

After updating, restart Home Assistant again. The card is served from a versioned URL, so the
browser picks up a new version by itself; if it does not, refresh the page with Ctrl+F5.

## Configuration

### 1. Add the integration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=temperature_scheduler)

Go to **Settings** › **Devices & services** › **Add integration** and choose
**Temperature Scheduler**. The integration is added once; all schedules live inside it.

| Field | Description | Default |
| --- | --- | --- |
| **Typical wake-up** › Monday … Sunday | When you usually get up on each day of the week. | 06:30 on workdays, 08:30 at weekends |
| **End of the morning** | Block boundaries before this time move together with a changed wake-up time. | 12:00 |

Change these later with **Configure** on the page of the integration.

### 2. Add a schedule

On the page of the integration select **Add schedule** for every device you want to control.

| Field | Description |
| --- | --- |
| **Name** | Shown in the dashboard, for example *Hot water schedule*. |
| **Entity name** | Used in the entity IDs, like `switch.hot_water_schedule`. Leave it empty to create it from the name. |
| **Controlled entity** | The `climate`, `number` or `input_number` entity whose temperature the schedule sets. |
| **Shift the morning with the wake-up time** | Whether a one-time wake-up moves the morning blocks of this schedule. |

A new schedule starts with the current value of its device all week, so adding it changes
nothing until you edit the program. Change a schedule later with **Change schedule** in its
menu; delete it there as well.

### 3. Add the card and edit the program

1. Open a dashboard, select **Edit dashboard** › **Add card** and choose
   **Temperature Scheduler** (or search for it).
2. Pick the schedule in **Schedule** and save.
3. Click the card to open the block editor and set the blocks of each day.

## The card

### Options

All options are available in the visual editor, in the same layout as the built-in Tile
card: **Content** (name, icon, color, toggles) and **Blocks** (block colors, drag step).

| Option | Description | Default |
| --- | --- | --- |
| `entity` | **Required.** The switch of a schedule, like `switch.hot_water_schedule`. | |
| `name` | Name shown on the card. A text, or an entity name composed in the visual editor. | name of the schedule |
| `icon` | Icon on the card. | icon of the schedule |
| `color` | Icon color: `state` uses the color of the current block (no color while the schedule is off), or a theme color like `red`, `amber`, `primary`. | `state` |
| `hide_state` | Hides the current temperature next to the title. | `false` |
| `hide_legend` | Hides the legend under the week. | `false` |
| `colors` | Block colors, as a list of `temperature` and `color` stops. Colors are blended between the stops; a color can be `[r, g, b]`, `#rrggbb` or `rgb(r, g, b)`. | blue → amber → red over the temperatures in use |
| `snap_minutes` | Step of the drag handles in the block editor: 5, 10, 15, 30 or 60. | `15` |

```yaml
type: custom:temperature-scheduler-card
entity: switch.hot_water_schedule
name: Hot water
icon: mdi:water-thermometer
color: state
colors:
  - temperature: 38
    color: [142, 197, 238]
  - temperature: 46
    color: [242, 154, 142]
hide_state: false
hide_legend: false
snap_minutes: 15
```

### Using the card

- The rows show Monday to Sunday, each with the date of its next occurrence. Only today's
  date is highlighted, and a red line marks the current time. Days with a one-time wake-up
  show ⏰.
- Click the card to open the block editor. Pick a day, select a block, drag the handles or
  type the start and end time, and set the temperature with the slider or −/+.
  **Split block** adds a block, **Delete block** removes one, and the copy and paste buttons
  copy a whole day onto another. Changes are saved with **Save**; the **Active** switch works
  right away.
- Click ⏰ to set a one-time wake-up time.

## Wake-up

The integration keeps your typical wake-up time for each day of the week and the end of the
morning. When you set a different wake-up time for a day, every block boundary before the
end of the morning moves by the difference, in every schedule that follows the wake-up.

For example, with a typical wake-up at 06:30, a wake-up at 08:30 moves a 05:00–08:30 hot
water block to 07:00–10:30 and the 06:00 start of the heating to 08:00. A wake-up at 05:00
moves them to 03:30–07:00 and 04:30. The change applies to that date only.

Set the wake-up time from the card (⏰), from the `time.wake_up` entity, or with the
`temperature_scheduler.set_wake_up` action.

## Entities

Per schedule (with the entity name `hot_water_schedule`):

| Entity | Description |
| --- | --- |
| `switch.hot_water_schedule` | Turns the schedule on and off. Off leaves the device as it is. |
| `sensor.hot_water_schedule` | The temperature the program asks for right now, also while the schedule is off. |
| `sensor.hot_water_schedule_next_change` | When the temperature changes next, with the next `temperature` as an attribute. |

For the whole integration:

| Entity | Description |
| --- | --- |
| `time.wake_up` | The next wake-up time. Setting it changes the wake-up of that morning once. |
| `sensor.wake_up_today` | Today's wake-up time (a timestamp), for other automations. |
| `button.wake_up_reset` | Restores the typical wake-up time of the next changed morning. |

## Actions

| Action | Description |
| --- | --- |
| `temperature_scheduler.set_schedule` | Replaces the weekly program of a schedule (target: its switch). |
| `temperature_scheduler.get_schedule` | Returns the program and state of a schedule (response only). |
| `temperature_scheduler.set_wake_up` | Sets a one-time wake-up `time`, for an optional `date` (default: the next morning). |
| `temperature_scheduler.clear_wake_up` | Removes a one-time wake-up, for an optional `date`. |

The program maps the days `mon` to `sun` to their blocks. The first block of a day starts at
`00:00`, and each block applies until the next one starts:

```yaml
action: temperature_scheduler.set_schedule
target:
  entity_id: switch.floor_heating_schedule
data:
  program:
    mon: &workday
      - {start: "00:00", temperature: 19.5}
      - {start: "06:00", temperature: 21.5}
      - {start: "19:00", temperature: 19.5}
    tue: *workday
    wed: *workday
    thu: *workday
    fri: *workday
    sat: &weekend
      - {start: "00:00", temperature: 19.5}
      - {start: "08:00", temperature: 21.5}
      - {start: "19:00", temperature: 19.5}
    sun: *weekend
```

## Automation examples

Pause the floor heating while the heat pump heats hot water, and resume the schedule after:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.heat_pump_heating_hot_water
    to: "on"
    id: start
  - trigger: state
    entity_id: binary_sensor.heat_pump_heating_hot_water
    to: "off"
    id: end
actions:
  - choose:
      - conditions:
          - condition: trigger
            id: start
          - condition: state
            entity_id: switch.floor_heating_schedule
            state: "on"
        sequence:
          - action: switch.turn_off
            target:
              entity_id: switch.floor_heating_schedule
          - action: climate.set_temperature
            target:
              entity_id: climate.floor_heating
            data:
              temperature: 18
          - action: input_boolean.turn_on
            target:
              entity_id: input_boolean.floor_heating_paused
      - conditions:
          - condition: trigger
            id: end
          - condition: state
            entity_id: input_boolean.floor_heating_paused
            state: "on"
        sequence:
          - action: input_boolean.turn_off
            target:
              entity_id: input_boolean.floor_heating_paused
          # Turning the schedule on sets the temperature of the current block again.
          - action: switch.turn_on
            target:
              entity_id: switch.floor_heating_schedule
```

Start the coffee machine 30 minutes after today's wake-up:

```yaml
triggers:
  - trigger: time
    at:
      entity_id: sensor.wake_up_today
      offset: "00:30:00"
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.coffee_machine
```

## How it decides when to write

| Event | Writes to the device |
| --- | --- |
| A block starts | Yes, when the device has a different value |
| The schedule is turned on | Yes, the current block |
| The schedule is turned off | No, the device keeps its value |
| The program or the wake-up changes the current block | Yes |
| Home Assistant starts or the integration reloads | Only when a block started while it was not running |
| The device comes back from `unavailable` or `unknown` | Only what could not be written while it was away, like a block that started meanwhile; otherwise it keeps the value it reports |
| Someone changes the device by hand | No, until the next block starts |
| The device does not report the new value within 60 s | Tried again twice, then `last_error` is set on the switch |

Times follow the time zone of Home Assistant. On the day clocks go forward, a block that
would start in the skipped hour starts when the clock jumps; on the day they go back, it
starts at the first occurrence.

## Known limitations

- `climate` entities need a single target temperature (not a low/high range).
- A schedule controls one entity, and an entity can have one schedule.
- The wake-up shift moves all boundaries before the end of the morning; schedules whose
  mornings do not depend on when you get up should turn **Shift the morning with the
  wake-up time** off.
- The time fields of the block editor and the wake-up dialog always use the 24-hour clock;
  the rest of the card follows the time format of your Home Assistant profile.
- The card and the integration are translated into English and Polish.

## Troubleshooting

- Each switch has a `last_error` attribute when a device rejected or ignored a value.
- Download the diagnostics from the page of the integration: they contain the programs, the
  last value written to each device and the next change.
- Debug logging:

  ```yaml
  logger:
    logs:
      custom_components.temperature_scheduler: debug
  ```

## Removal

1. Go to **Settings** › **Devices & services** › **Temperature Scheduler** and delete the
   entry. Its schedules, entities and stored programs are removed with it.
2. Remove the cards from your dashboards.
3. Remove the integration in HACS, or delete `custom_components/temperature_scheduler`, and
   restart Home Assistant.

## Development

```bash
scripts/bootstrap      # uv, Python 3.14 and the test environment (.venv)
scripts/lint           # ruff and mypy
scripts/test           # pytest with coverage
scripts/test-frontend  # card unit and DOM tests in headless Chrome
scripts/docs-images    # the English images in docs/images used by this README
scripts/screenshots    # Polish screenshots of the card, the editor and the wake-up dialog
scripts/e2e            # real Home Assistant 2026.11.0, configured through its flows
scripts/e2e --ui-only  # only the frontend checks, on the configuration of the last run
```

The card is a plain Web Component without a build step
(`custom_components/temperature_scheduler/frontend`).

## License

[MIT](LICENSE)

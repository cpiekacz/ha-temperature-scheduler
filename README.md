# Temperature Scheduler for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories/)
[![Validate](https://github.com/cpiekacz/ha-temperature-scheduler/actions/workflows/validate.yml/badge.svg)](https://github.com/cpiekacz/ha-temperature-scheduler/actions/workflows/validate.yml)
![Home Assistant 2026.11+](https://img.shields.io/badge/Home%20Assistant-2026.11%2B-blue.svg)

Weekly temperature schedules for thermostats, heat pumps and other devices, edited in a
dashboard card. Each schedule sets a `climate`, `number` or `input_number` entity block by
block and has its own on/off switch for holidays. A one-time morning shift moves the
morning blocks of every schedule earlier or later on a chosen day. No helpers, no automations.

> [!IMPORTANT]
> Version 0.2 replaces the wake-up time with the morning shift. See
> [Upgrading from 0.1](#upgrading-from-01).

![Temperature Scheduler card](docs/images/card-light.png)

| Block editor | Morning shift | Dark theme |
| --- | --- | --- |
| ![Block editor](docs/images/editor-light.png) | ![Morning shift dialog](docs/images/shift-light.png) | ![Card in the dark theme](docs/images/card-dark.png) |

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [The card](#the-card)
- [Morning shift](#morning-shift)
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
- **One-time morning shift.** Leaving early tomorrow, or sleeping in on a day off? Move the
  morning blocks of all schedules by up to 6 hours, in 15-minute steps, for that day only.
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

### Upgrading from 0.1

Version 0.2 replaces the wake-up time with the [morning shift](#morning-shift). This is a
breaking change, but the stored settings are migrated when Home Assistant starts:

- One-time wake-up times become morning shifts: the difference to the typical wake-up time of
  that weekday, rounded to 15 minutes and limited to ±6 hours.
- The typical wake-up times are removed from the configuration; the end of the morning stays.
- **Shift the morning with the wake-up time** becomes **Follow the morning shift**, with the
  same value.
- The entities `time.wake_up`, `sensor.wake_up_today` and `button.wake_up_reset` are removed.
- The actions `set_wake_up` and `clear_wake_up` are replaced by
  [`set_morning_shift` and `clear_morning_shift`](#actions).

Update automations, scripts and dashboards that use the removed entities or actions.

## Configuration

### 1. Add the integration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=temperature_scheduler)

Go to **Settings** › **Devices & services** › **Add integration** and choose
**Temperature Scheduler**. The integration is added once; all schedules live inside it.

| Field | Description | Default |
| --- | --- | --- |
| **End of the morning** | The morning shift only moves block boundaries that start before this time. | 12:00 |

Change it later with **Configure** on the page of the integration.

### 2. Add a schedule

On the page of the integration select **Add schedule** for every device you want to control.

| Field | Description |
| --- | --- |
| **Name** | Shown in the dashboard, for example *Hot water schedule*. |
| **Entity name** | Used in the entity IDs, like `switch.hot_water_schedule`. Home Assistant entity IDs only allow unaccented lowercase letters (`a`–`z`), digits and underscores. Leave it empty to derive it from the name (accents are stripped automatically, e.g. *Küche Heizung* → `switch.kuche_heizung`), or enter your preferred spelling (e.g. `kueche_heizung`). |
| **Controlled entity** | The `climate`, `number` or `input_number` entity whose temperature the schedule sets. |
| **Follow the morning shift** | Whether a morning shift set for a day also moves the morning blocks of this schedule. On by default. |

A new schedule starts with the current value of its device all week, so adding it changes
nothing until you edit the program. Change a schedule later with **Change schedule** in its
menu; delete it there as well.

### 3. Add the card and edit the program

1. Open a dashboard and select **Edit dashboard** › **Add card**:
   - Switch to the **By card** tab (or select **Browse all cards**), choose
     **Temperature Scheduler** (or search for it), and pick the schedule in **Schedule**.
   - Alternatively, on the default **By entity** tab, pick your schedule's switch entity
     (for example *Hot water schedule*) and select **Temperature Scheduler** from the
     suggested cards.
2. Save the card.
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
  date is highlighted, and a red line marks the current time. Days with a morning shift show
  its length, like **−2 h**, and their bars show the shifted program.
- Click the card to open the block editor. Pick a day, select a block, drag the handles or
  type the start and end time, and set the temperature with the slider or −/+.
  **Split block** adds a block, **Delete block** removes one, and the copy and paste buttons
  copy a whole day onto another. Changes are saved with **Save**; the **Active** switch works
  right away.
- The sunrise chip next to the title shows the nearest morning shift, like **Fri −2 h**.
  Click it to set, change or remove a morning shift: pick the day, set the shift with −/+ or
  a quick choice, and check the preview of every schedule before you save.

## Morning shift

A morning shift moves the morning of one date earlier or later, in steps of 15 minutes and
by up to 6 hours. Every block boundary that starts after 00:00 and before the end of the
morning moves by the shift, in every schedule that follows the morning shift. The
temperatures of the blocks stay the same.

For example, with the end of the morning at 12:00, a shift of −2 h moves a 05:00–08:30 hot
water block to 03:00–06:30 and the 06:00 start of the heating to 04:00. A shift of +2 h
moves them to 07:00–10:30 and 08:00.

- A moved boundary may pass the end of the morning, but not the next boundary that does not
  move. A block that no longer fits disappears.
- A boundary moved to 00:00 or earlier replaces the night block.
- Neighbouring blocks with the same temperature merge.
- A date has at most one shift, shared by all schedules that follow it; a new shift replaces
  the old one. Shifts can be set from today up to 14 days ahead, and past ones are removed
  after midnight.
- A shift for today applies right away: when it changes the current block, the schedule sets
  the new temperature.

Set a shift in the card or with the `temperature_scheduler.set_morning_shift` action:

```yaml
action: temperature_scheduler.set_morning_shift
data:
  date: "2026-11-27"
  minutes: -120
```

## Entities

Per schedule (with the entity name `hot_water_schedule`):

| Entity | Description |
| --- | --- |
| `switch.hot_water_schedule` | Turns the schedule on and off. Off leaves the device as it is. |
| `sensor.hot_water_schedule` | The temperature the program asks for right now, also while the schedule is off. |
| `sensor.hot_water_schedule_next_change` | When the temperature changes next, with the next `temperature` as an attribute. |

The switch has these attributes:

| Attribute | Description |
| --- | --- |
| `target_entity_id` | The controlled entity. |
| `morning_shift` | Today's morning shift of this schedule in minutes, `0` when there is none or the schedule does not follow the morning shift. |
| `last_error` | Why the last value could not be set, if it could not. |

There are no other entities: the morning shift is set in the card or with the actions.

## Actions

| Action | Description |
| --- | --- |
| `temperature_scheduler.set_schedule` | Replaces the weekly program of a schedule (target: its switch). |
| `temperature_scheduler.get_schedule` | Returns the program and state of a schedule, with the planned morning shifts (`morning_shifts`, date → minutes). Response only. |
| `temperature_scheduler.set_morning_shift` | Sets or replaces the morning shift of a day: `minutes` from −360 to 360, a multiple of 15 (`0` removes the shift), and an optional `date`. Without a date it applies to the nearest morning: today before the end of the morning, otherwise tomorrow. |
| `temperature_scheduler.clear_morning_shift` | Removes the morning shift of an optional `date` (default: the nearest morning). |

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

Move the morning 90 minutes earlier on days with an *Early start* event in a calendar (the
automation runs at noon the day before):

```yaml
triggers:
  - trigger: calendar
    event: start
    entity_id: calendar.family
    offset: "-12:00:00"
conditions:
  - condition: template
    value_template: "{{ trigger.calendar_event.summary == 'Early start' }}"
actions:
  - action: temperature_scheduler.set_morning_shift
    data:
      date: "{{ trigger.calendar_event.start[:10] }}"
      minutes: -90
```

## How it decides when to write

| Event | Writes to the device |
| --- | --- |
| A block starts | Yes, when the device has a different value |
| The schedule is turned on | Yes, the current block |
| The schedule is turned off | No, the device keeps its value |
| The program or a morning shift changes the current block | Yes |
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
- The morning shift moves all boundaries before the end of the morning; schedules whose
  mornings should not move should turn **Follow the morning shift** off.
- The time fields of the block editor always use the 24-hour clock; the rest of the card
  follows the time format of your Home Assistant profile.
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
scripts/screenshots    # Polish screenshots of the card, the editor and the morning shift dialog
scripts/e2e            # real Home Assistant 2026.11.0, configured through its flows
scripts/e2e --ui-only  # only the frontend checks, on the configuration of the last run
```

The card is a plain Web Component without a build step
(`custom_components/temperature_scheduler/frontend`).

## License

[MIT](LICENSE)

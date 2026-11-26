# Temperature Scheduler for Home Assistant

Weekly temperature schedules for `climate`, `number` and `input_number` entities, with a
dashboard card that shows the week and edits it, and a one-time wake-up shift that moves
the morning blocks of every schedule at once.

![Card](docs/images/card-light.png)

## What it does

- **Any number of schedules.** Each schedule controls one entity: a thermostat
  (`climate.set_temperature`), a `number` (for example a heat pump's hot water target) or an
  `input_number`. The temperature range and step come from that entity.
- **Weekly program with blocks.** Every day of the week is covered from 00:00 to 24:00 by
  blocks, each with its own temperature. At each block boundary the schedule sets the new
  temperature.
- **On/off switch per schedule.** Turn a schedule off for a holiday: the device keeps its
  last value. Turning it on applies the current block right away.
- **One-time wake-up.** Tell it you get up at 05:00 tomorrow (or late on a day off) and the
  morning blocks of all schedules move by the difference to your typical wake-up time, for
  that day only.
- **Dashboard card.** Monday to Sunday with colored blocks and their temperatures, a line for
  now, the current temperature, the next change, and an editor for the blocks with drag
  handles and copy/paste between days. The card is loaded automatically.

| Card | Editor | Wake-up |
| --- | --- | --- |
| ![Card](docs/images/card-dark.png) | ![Editor](docs/images/editor-light.png) | ![Wake-up](docs/images/wake-light.png) |

## Installation

Requires Home Assistant 2026.11 or newer.

### Marketplace (HACS)

1. Open **Settings** › **Marketplace** › ⋮ › **Custom repositories**.
2. Add `https://github.com/cpiekacz/ha-temperature-scheduler` with the type **Integration**.
3. Install **Temperature Scheduler** and restart Home Assistant.

### Manual

1. Copy `custom_components/temperature_scheduler` into the `custom_components` folder of your
   Home Assistant configuration.
2. Restart Home Assistant.

### Set up

1. Go to **Settings** › **Devices & services** › **Add integration** and pick
   **Temperature Scheduler**.
2. Enter your typical wake-up time for each day and the end of the morning (see
   [Wake-up](#wake-up)).
3. On the page of the integration, select **Add schedule** for every device you want to
   control:
   - **Name**: shown in the dashboard, like *Hot water schedule*.
   - **Entity name**: used in the entity IDs, like `hot_water_schedule`. Leave it empty to
     create it from the name.
   - **Controlled entity**: a `climate`, `number` or `input_number` entity.
   - **Shift the morning with the wake-up time**: whether one-time wake-up changes move this
     schedule.
4. Add the card to a dashboard (it appears in the card picker as **Temperature Scheduler**),
   click it and set the blocks of each day.

A new schedule starts with the current value of its device all week, so adding it changes
nothing until you edit the program. Change a schedule later with **Change schedule** in its
menu.

## The card

```yaml
type: custom:temperature-scheduler-card
entity: switch.hot_water_schedule
name: Hot water            # optional
icon: mdi:water-thermometer  # optional
color: state               # optional; icon color: state (color of the current block) or a theme color
colors:                    # optional; default: blue -> amber -> red over the temperatures in use
  - temperature: 38
    color: [142, 197, 238]
  - temperature: 46
    color: [242, 154, 142]
hide_legend: false
hide_state: false          # true hides the current temperature next to the title
snap_minutes: 15           # step of the drag handles in the editor
```

Every option is also available in the visual editor. Colors are blended between the
configured temperatures; a color can be `[r, g, b]`, `#rrggbb` or `rgb(r, g, b)`.

- The rows show Monday to Sunday, each with the date of its next occurrence. Only today's
  date is highlighted, and a red line marks the current time. Days with a one-time wake-up
  show ⏰.
- Click the card to open the editor. Pick a day, select a block, drag the handles or type
  the start and end time, and set the temperature with the slider or −/+. **Split block**
  adds a block, **Delete block** removes one, and the copy and paste buttons copy a whole day
  onto another. Changes are saved with **Save**; the **Active** switch works right away.
- Click ⏰ to change the wake-up time.

## Wake-up

The integration keeps your typical wake-up time for each day of the week (by default 06:30
on workdays and 08:30 at weekends) and the end of the morning (12:00). When you set a
different wake-up time for a day, every block boundary before the end of the morning moves
by the difference, in every schedule that follows the wake-up.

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
`00:00`, each block applies until the next one starts:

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
- The time fields of the editor and the wake-up dialog always use the 24-hour clock; the
  rest of the card follows the time format of your Home Assistant profile.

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
2. Remove the integration in the Marketplace, or delete
   `custom_components/temperature_scheduler`, and restart Home Assistant.

## Development

```bash
scripts/bootstrap      # uv, Python 3.14 and the test environment (.venv)
scripts/lint           # ruff and mypy
scripts/test           # pytest with coverage
scripts/test-frontend  # card unit and DOM tests in headless Chrome
scripts/screenshots    # PNGs of the card, the editor and the wake-up dialog
scripts/e2e            # real Home Assistant 2026.11.0, configured through its flows
scripts/e2e --ui-only  # only the frontend checks, on the configuration of the last run
```

## License

MIT

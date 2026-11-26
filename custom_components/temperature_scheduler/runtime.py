"""Runtime objects that drive the temperature schedules."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, tzinfo
import logging
import math
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import CONF_NAME
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_state_change_event,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_FOLLOW_WAKE_UP,
    CONF_MORNING_END,
    CONF_OBJECT_ID,
    CONF_TARGET,
    CONF_TYPICAL_WAKE_UP,
    CONFIRM_TIMEOUT,
    DEFAULT_MORNING_END,
    DEFAULT_TEMPERATURE,
    DEFAULT_TYPICAL_WAKE_UP,
    DOMAIN,
    MANUAL_CHANGE_SETTLE,
    MAX_RETRIES,
    SIGNAL_HUB_UPDATED,
    WAKE_UP_DAYS_AHEAD,
    schedule_signal,
)
from .model import (
    WEEKDAYS,
    InvalidProgramError,
    Transition,
    WakeUpSettings,
    WeekProgram,
    current_and_next,
    effective_day,
    format_time,
    local_datetime,
    moved_boundaries,
    normalize_program,
    normalize_temperature,
    parse_program,
    parse_time,
)
from .storage import SchedulerStore
from .targets import (
    TargetRange,
    is_available,
    set_value_call,
    target_range,
    target_value,
)

_LOGGER = logging.getLogger(__name__)

type SchedulerConfigEntry = ConfigEntry[HubRuntime]

REASON_STARTUP = "startup"
REASON_TIMER = "timer"
REASON_ENABLED = "enabled"
REASON_DISABLED = "disabled"
REASON_PROGRAM = "program"
REASON_WAKE_UP = "wake_up"
REASON_RECOVERY = "recovery"
REASON_RETRY = "retry"


def _same(first: float | None, second: float | None) -> bool:
    if first is None or second is None:
        return first is second
    return math.isclose(first, second, abs_tol=1e-6)


def _blocks(day: tuple[Any, ...]) -> list[dict[str, Any]]:
    return [
        {"start": format_time(block.start), "temperature": block.temperature}
        for block in day
    ]


class WakeUpError(Exception):
    """Raised when a wake-up override is not valid."""

    def __init__(self, reason: str, **placeholders: Any) -> None:
        """Store the reason, used as the translation key suffix."""
        self.reason = reason
        self.placeholders = {key: str(value) for key, value in placeholders.items()}
        super().__init__(reason)


class HubRuntime:
    """Shared state of the integration: store, wake-up settings and schedules."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, store: SchedulerStore
    ) -> None:
        """Read the wake-up options of the config entry."""
        self.hass = hass
        self.entry = entry
        self.store = store
        self.schedules: dict[str, ScheduleRuntime] = {}
        typical = entry.options.get(CONF_TYPICAL_WAKE_UP) or {}
        self.typical: tuple[int, ...] = tuple(
            parse_time(typical.get(day, DEFAULT_TYPICAL_WAKE_UP[day]))
            for day in WEEKDAYS
        )
        self.morning_end = parse_time(
            entry.options.get(CONF_MORNING_END, DEFAULT_MORNING_END)
        )
        self._unsub_timer: CALLBACK_TYPE | None = None

    @property
    def time_zone(self) -> tzinfo:
        """Return the time zone of Home Assistant."""
        return dt_util.get_default_time_zone()

    def today(self, now: datetime | None = None) -> date:
        """Return today's date in the time zone of Home Assistant."""
        return (now or dt_util.now()).astimezone(self.time_zone).date()

    def overrides(self) -> dict[date, int]:
        """Return the stored one-time wake-up overrides."""
        result: dict[date, int] = {}
        for key, value in self.store.wake_up_overrides.items():
            try:
                result[date.fromisoformat(key)] = parse_time(value)
            except ValueError:
                continue
        return result

    def wake_settings(self) -> WakeUpSettings:
        """Return the wake-up settings used to shift the mornings."""
        return WakeUpSettings(self.typical, self.morning_end, self.overrides())

    def wake_up_info(self, day: date) -> dict[str, Any]:
        """Describe the wake-up of a date."""
        settings = self.wake_settings()
        return {
            "date": day.isoformat(),
            "time": format_time(settings.wake_up(day)),
            "typical": format_time(self.typical[day.weekday()]),
            "override": day in settings.overrides,
            "shift": settings.shift(day),
        }

    def next_wake_up(self, now: datetime | None = None) -> date:
        """Return the date of the next wake-up that has not happened yet."""
        now = now or dt_util.now()
        today = self.today(now)
        wake_up = self.wake_settings().wake_up(today)
        if local_datetime(today, wake_up, self.time_zone) > now:
            return today
        return today + timedelta(days=1)

    def wake_up_today(self, now: datetime | None = None) -> datetime:
        """Return the effective wake-up time of today."""
        today = self.today(now)
        return local_datetime(
            today, self.wake_settings().wake_up(today), self.time_zone
        )

    def default_wake_up_date(self, minute: int, now: datetime | None = None) -> date:
        """Return the date a wake-up time without a date applies to."""
        now = now or dt_util.now()
        local = now.astimezone(self.time_zone)
        day = self.next_wake_up(now)
        if day == local.date() and minute <= local.hour * 60 + local.minute:
            day += timedelta(days=1)
        return day

    async def async_start(self) -> None:
        """Start all schedules and the hub timer."""
        self._prune_overrides()
        for schedule in self.schedules.values():
            await schedule.async_start()
        self._schedule_timer()

    @callback
    def async_stop(self) -> None:
        """Stop all timers and listeners."""
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        for schedule in self.schedules.values():
            schedule.async_stop()

    async def async_set_wake_up(self, minute: int, day: date | None = None) -> date:
        """Set a one-time wake-up time and return the date it applies to."""
        if not 0 <= minute < self.morning_end:
            raise WakeUpError(
                "after_morning_end", morning_end=format_time(self.morning_end)
            )
        today = self.today()
        target = day or self.default_wake_up_date(minute)
        if not today <= target <= today + timedelta(days=WAKE_UP_DAYS_AHEAD):
            raise WakeUpError("invalid_date", days=WAKE_UP_DAYS_AHEAD)
        key = target.isoformat()
        if minute == self.typical[target.weekday()]:
            self.store.wake_up_overrides.pop(key, None)
        else:
            self.store.wake_up_overrides[key] = format_time(minute)
        await self.store.async_save()
        self._wake_up_changed()
        return target

    async def async_clear_wake_up(self, day: date | None = None) -> None:
        """Remove the override of a date, or the next one when no date is given."""
        if day is None:
            today = self.today()
            upcoming = sorted(item for item in self.overrides() if item >= today)
            if not upcoming:
                return
            day = upcoming[0]
        if self.store.wake_up_overrides.pop(day.isoformat(), None) is None:
            return
        await self.store.async_save()
        self._wake_up_changed()

    def preview(self, day: date, minute: int) -> dict[str, Any]:
        """Describe how a wake-up time would change each schedule on a date."""
        delta = minute - self.typical[day.weekday()]
        overrides = {**self.overrides(), day: minute}
        settings = WakeUpSettings(self.typical, self.morning_end, overrides)
        schedules = []
        for schedule in self.schedules.values():
            base = schedule.program.days[day.weekday()]
            follow = schedule.follow_wake_up
            schedules.append(
                {
                    "entity_id": schedule.switch_entity_id,
                    "name": schedule.name,
                    "follow_wake_up": follow,
                    "moves": moved_boundaries(base, delta, self.morning_end)
                    if follow
                    else [],
                    "blocks": _blocks(
                        effective_day(
                            schedule.program, day, settings if follow else None
                        )
                    ),
                }
            )
        return {
            "date": day.isoformat(),
            "time": format_time(minute),
            "typical": format_time(self.typical[day.weekday()]),
            "shift": delta,
            "schedules": schedules,
        }

    def snapshot(self) -> dict[str, Any]:
        """Return the wake-up part of the data sent to the card."""
        return {
            "typical": {
                day: format_time(self.typical[index])
                for index, day in enumerate(WEEKDAYS)
            },
            "morning_end": format_time(self.morning_end),
            "overrides": dict(sorted(self.store.wake_up_overrides.items())),
            "next": self.wake_up_info(self.next_wake_up()),
            "days_ahead": WAKE_UP_DAYS_AHEAD,
        }

    @callback
    def _wake_up_changed(self) -> None:
        self._schedule_timer()
        async_dispatcher_send(self.hass, SIGNAL_HUB_UPDATED)
        for schedule in self.schedules.values():
            schedule.async_wake_up_changed()

    def _prune_overrides(self) -> None:
        today = self.today().isoformat()
        stale = [key for key in self.store.wake_up_overrides if key < today]
        for key in stale:
            del self.store.wake_up_overrides[key]
        if stale:
            self.store.async_schedule_save()

    @callback
    def _schedule_timer(self) -> None:
        if self._unsub_timer:
            self._unsub_timer()
        now = dt_util.now()
        candidates = [dt_util.start_of_local_day(now + timedelta(days=1))]
        if (wake_up := self.wake_up_today(now)) > now:
            candidates.append(wake_up)
        self._unsub_timer = async_track_point_in_utc_time(
            self.hass, self._timer_fired, dt_util.as_utc(min(candidates))
        )

    @callback
    def _timer_fired(self, _now: datetime) -> None:
        self._unsub_timer = None
        self._prune_overrides()
        self._schedule_timer()
        async_dispatcher_send(self.hass, SIGNAL_HUB_UPDATED)


class ScheduleRuntime:
    """Evaluates one weekly program and writes it to its target entity."""

    def __init__(
        self, hass: HomeAssistant, hub: HubRuntime, subentry: ConfigSubentry
    ) -> None:
        """Read the configuration of a schedule subentry."""
        self.hass = hass
        self.hub = hub
        self.subentry_id = subentry.subentry_id
        self.name: str = subentry.data.get(CONF_NAME, subentry.title)
        self.object_id: str = subentry.data[CONF_OBJECT_ID]
        self.target_entity_id: str = subentry.data[CONF_TARGET]
        self.follow_wake_up: bool = subentry.data.get(CONF_FOLLOW_WAKE_UP, True)
        self.switch_entity_id: str | None = None
        self.program = WeekProgram.constant(DEFAULT_TEMPERATURE)
        self.current: Transition | None = None
        self.next: Transition | None = None
        self.last_error: str | None = None
        self._data = hub.store.schedule(self.subentry_id)
        self._lock = asyncio.Lock()
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._unsub_target: CALLBACK_TYPE | None = None
        self._unsub_confirm: CALLBACK_TYPE | None = None
        self._expected: float | None = None
        self._expected_since: datetime | None = None
        self._attempts = 0
        self._manual_block: datetime | None = None
        self._pending_apply = False
        self._awaiting_value = False
        self._target_seen: tuple[bool, float | None, TargetRange | None] = (
            False,
            None,
            None,
        )
        self._unavailable_logged = False

    @property
    def signal(self) -> str:
        """Return the dispatcher signal of this schedule."""
        return schedule_signal(self.subentry_id)

    @property
    def enabled(self) -> bool:
        """Return whether the schedule controls its target."""
        return self._data.enabled

    @property
    def last_applied(self) -> dict[str, Any] | None:
        """Return what was written to the target last."""
        return self._data.last_applied

    def target_range(self) -> TargetRange | None:
        """Return the temperatures the target accepts."""
        return target_range(self.hass, self.hass.states.get(self.target_entity_id))

    def target_value(self) -> float | None:
        """Return the current setpoint of the target."""
        return target_value(self.hass.states.get(self.target_entity_id))

    def target_available(self) -> bool:
        """Return whether the target can be written now."""
        return is_available(self.hass.states.get(self.target_entity_id))

    def unit(self) -> str:
        """Return the temperature unit of the target."""
        if rng := self.target_range():
            return rng.unit
        return self.hass.config.units.temperature_unit

    def wake_settings(self) -> WakeUpSettings | None:
        """Return the wake-up settings, or None when the schedule ignores them."""
        return self.hub.wake_settings() if self.follow_wake_up else None

    def scheduled_value(self) -> float | None:
        """Return the current temperature of the program, fitted to the target."""
        if self.current is None:
            return None
        if rng := self.target_range():
            return normalize_temperature(
                self.current.temperature, rng.minimum, rng.maximum, rng.step
            )
        return self.current.temperature

    async def async_start(self) -> None:
        """Load the program, listen to the target and catch up after a restart."""
        if self._data.program is not None:
            try:
                self.program = parse_program(self._data.program)
            except InvalidProgramError as err:
                _LOGGER.error("Stored program of %s is invalid: %s", self.name, err)
                self._data.program = None
        if self._data.program is None:
            if (value := self.target_value()) is None:
                # Wait for the device to report its value: a placeholder program
                # must never be written to the device.
                self._awaiting_value = True
                self.program = WeekProgram.constant(self._initial_temperature())
            else:
                self._initialize_program(value)
        self._target_seen = self._target_snapshot()
        self._unsub_target = async_track_state_change_event(
            self.hass, [self.target_entity_id], self._async_target_changed
        )
        self._evaluate(REASON_STARTUP)

    @callback
    def async_stop(self) -> None:
        """Cancel timers and listeners."""
        for unsub in (self._unsub_timer, self._unsub_target, self._unsub_confirm):
            if unsub:
                unsub()
        self._unsub_timer = self._unsub_target = self._unsub_confirm = None

    async def async_set_program(self, raw: Any) -> None:
        """Validate, store and apply a new weekly program."""
        program = parse_program(raw)
        if rng := self.target_range():
            program = normalize_program(program, rng.minimum, rng.maximum, rng.step)
        previous = self.current.temperature if self.current else None
        self._awaiting_value = False
        self.program = program
        self._data.program = program.as_dict()
        await self.hub.store.async_save()
        self._evaluate(REASON_PROGRAM, previous)

    async def async_set_enabled(self, enabled: bool) -> None:
        """Turn the schedule on (applying the current block) or off."""
        if self._data.enabled == enabled:
            return
        self._data.enabled = enabled
        await self.hub.store.async_save()
        self._manual_block = None
        if not enabled:
            self._cancel_confirm()
            self._expected = None
            self._pending_apply = False
        self._evaluate(REASON_ENABLED if enabled else REASON_DISABLED)

    @callback
    def async_wake_up_changed(self) -> None:
        """Re-evaluate after the wake-up settings changed."""
        previous = self.current.temperature if self.current else None
        self._evaluate(REASON_WAKE_UP, previous)

    def upcoming(self, days: int = 7) -> list[dict[str, Any]]:
        """Return the effective blocks of the next days, starting today."""
        today = self.hub.today()
        wake = self.wake_settings()
        result = []
        for offset in range(days):
            day = today + timedelta(days=offset)
            info = self.hub.wake_up_info(day)
            result.append(
                {
                    "date": day.isoformat(),
                    "weekday": WEEKDAYS[day.weekday()],
                    "blocks": _blocks(effective_day(self.program, day, wake)),
                    "wake_up": info if wake is not None and info["override"] else None,
                }
            )
        return result

    def snapshot(self) -> dict[str, Any]:
        """Return everything the card needs to render this schedule."""
        rng = self.target_range()
        return {
            "available": True,
            "entity_id": self.switch_entity_id,
            "name": self.name,
            "enabled": self.enabled,
            "follow_wake_up": self.follow_wake_up,
            "target": {
                "entity_id": self.target_entity_id,
                "available": self.target_available(),
                "value": self.target_value(),
                "min": rng.minimum if rng else None,
                "max": rng.maximum if rng else None,
                "step": rng.step if rng else None,
                "unit": self.unit(),
            },
            "program": self.program.as_dict(),
            "upcoming": self.upcoming(),
            "current": {
                "temperature": self.current.temperature,
                "since": self.current.at.isoformat(),
            }
            if self.current
            else None,
            "next": {
                "temperature": self.next.temperature,
                "at": self.next.at.isoformat(),
            }
            if self.next
            else None,
            "last_error": self.last_error,
            "wake_up": self.hub.snapshot(),
        }

    def _initialize_program(self, value: float) -> None:
        if rng := self.target_range():
            value = normalize_temperature(value, rng.minimum, rng.maximum, rng.step)
        self._awaiting_value = False
        self.program = WeekProgram.constant(value)
        self._data.program = self.program.as_dict()
        self.hub.store.async_schedule_save()

    def _initial_temperature(self) -> float:
        value = self.target_value()
        if rng := self.target_range():
            if value is None:
                value = rng.minimum
            return normalize_temperature(value, rng.minimum, rng.maximum, rng.step)
        return value if value is not None else DEFAULT_TEMPERATURE

    def _target_snapshot(self) -> tuple[bool, float | None, TargetRange | None]:
        return (self.target_available(), self.target_value(), self.target_range())

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, self.signal)

    @callback
    def _evaluate(self, reason: str, previous: float | None = None) -> None:
        now = dt_util.now()
        current, upcoming = current_and_next(
            self.program, self.wake_settings(), now, self.hub.time_zone
        )
        new_block = self.current is None or current.at != self.current.at
        self.current, self.next = current, upcoming
        if new_block and reason == REASON_TIMER:
            self._manual_block = None
        self._schedule_timer(now)
        if self.enabled and self._should_apply(reason, new_block, previous):
            if reason != REASON_RETRY:
                self._attempts = 0
            self._apply_later(reason)
        self._notify()

    def _should_apply(
        self, reason: str, new_block: bool, previous: float | None
    ) -> bool:
        if self.current is None or self._awaiting_value:
            return False
        if reason == REASON_TIMER:
            return new_block
        if reason in (REASON_ENABLED, REASON_RETRY):
            return True
        if reason in (REASON_PROGRAM, REASON_WAKE_UP):
            return not _same(previous, self.current.temperature)
        if reason == REASON_STARTUP and (last := self._data.last_applied):
            try:
                applied_block = datetime.fromisoformat(last["block_start"])
            except (KeyError, TypeError, ValueError):
                return False
            return self.current.at > applied_block
        return False

    @callback
    def _schedule_timer(self, now: datetime) -> None:
        if self._unsub_timer:
            self._unsub_timer()
        candidates = [dt_util.start_of_local_day(now + timedelta(days=1))]
        if self.next is not None:
            candidates.append(self.next.at)
        self._unsub_timer = async_track_point_in_utc_time(
            self.hass, self._timer_fired, dt_util.as_utc(min(candidates))
        )

    @callback
    def _timer_fired(self, _now: datetime) -> None:
        self._unsub_timer = None
        self._evaluate(REASON_TIMER)

    @callback
    def _apply_later(self, reason: str) -> None:
        self.hub.entry.async_create_task(
            self.hass,
            self._async_apply(reason),
            f"{DOMAIN} apply {self.target_entity_id}",
        )

    async def _async_apply(self, reason: str) -> None:
        async with self._lock:
            if not self.enabled or self.current is None:
                return
            rng = self.target_range()
            if rng is None or not self.target_available():
                self._pending_apply = True
                if not self._unavailable_logged:
                    _LOGGER.info(
                        "%s is not available; %s will set it when it returns",
                        self.target_entity_id,
                        self.name,
                    )
                    self._unavailable_logged = True
                return
            self._pending_apply = False
            value = normalize_temperature(
                self.current.temperature, rng.minimum, rng.maximum, rng.step
            )
            self._data.last_applied = {
                "block_start": self.current.at.isoformat(),
                "value": value,
                "at": dt_util.now().isoformat(),
            }
            self.hub.store.async_schedule_save()
            if _same(self.target_value(), value):
                self._confirmed()
                self._notify()
                return
            domain, service, data = set_value_call(self.target_entity_id, value)
            self._expected = value
            self._expected_since = dt_util.utcnow()
            _LOGGER.debug(
                "%s: setting %s to %s (%s)",
                self.name,
                self.target_entity_id,
                value,
                reason,
            )
            try:
                await self.hass.services.async_call(
                    domain, service, data, blocking=True, context=Context()
                )
            except Exception as err:  # noqa: BLE001 - any failure is retried
                self.last_error = str(err) or type(err).__name__
                _LOGGER.warning(
                    "%s: could not set %s to %s: %s",
                    self.name,
                    self.target_entity_id,
                    value,
                    self.last_error,
                )
            else:
                self.last_error = None
            self._cancel_confirm()
            self._unsub_confirm = async_call_later(
                self.hass, CONFIRM_TIMEOUT, self._confirm_timeout
            )
            self._notify()

    @callback
    def _cancel_confirm(self) -> None:
        if self._unsub_confirm:
            self._unsub_confirm()
            self._unsub_confirm = None

    @callback
    def _confirmed(self) -> None:
        self._cancel_confirm()
        self._expected = None
        self._expected_since = None
        self._attempts = 0
        self.last_error = None

    @callback
    def _confirm_timeout(self, _now: datetime) -> None:
        self._unsub_confirm = None
        if self._expected is None:
            return
        if _same(self.target_value(), self._expected):
            self._confirmed()
            self._notify()
            return
        if self._attempts < MAX_RETRIES and self.enabled:
            self._attempts += 1
            # Re-evaluate first: the block may have changed since the write.
            self._evaluate(REASON_RETRY)
            return
        _LOGGER.warning(
            "%s: %s did not take the value %s",
            self.name,
            self.target_entity_id,
            self._expected,
        )
        self.last_error = self.last_error or "not_confirmed"
        self._expected = None
        self._attempts = 0
        self._notify()

    @callback
    def _async_target_changed(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data["new_state"]
        was_available = self._target_seen[0]
        seen = self._target_snapshot()
        changed = seen != self._target_seen
        self._target_seen = seen
        available, value, _ = seen

        if self._expected is not None and _same(value, self._expected):
            self._confirmed()
        if not available:
            if was_available:
                _LOGGER.info("%s is unavailable", self.target_entity_id)
            if changed:
                self._notify()
            return
        if not was_available:
            if self._unavailable_logged:
                _LOGGER.info("%s is available again", self.target_entity_id)
                self._unavailable_logged = False
            if self._awaiting_value and value is not None:
                self._initialize_program(value)
                self._evaluate(REASON_RECOVERY)
                return
            # Only what could not be written while it was away (a block that
            # started, a missed transition); its current value is left alone.
            if self.enabled and self._pending_apply:
                self._apply_later(REASON_RECOVERY)
            self._notify()
            return
        old_value = target_value(event.data["old_state"])
        if (
            new_state is not None
            and value is not None
            and old_value is not None
            and not _same(value, old_value)
            and self.current is not None
            and self._is_manual_change(value)
        ):
            _LOGGER.debug("%s: manual change to %s detected", self.name, value)
            self._manual_block = self.current.at
            self._cancel_confirm()
            self._expected = None
        if changed:
            self._notify()

    def _is_manual_change(self, value: float) -> bool:
        if self.current is None:
            return False
        if (
            self._expected is not None
            and self._expected_since is not None
            and dt_util.utcnow() - self._expected_since < MANUAL_CHANGE_SETTLE
        ):
            return False
        return not _same(value, self.scheduled_value())

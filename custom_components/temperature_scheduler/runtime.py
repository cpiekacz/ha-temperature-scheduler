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
    CONF_FOLLOW_MORNING_SHIFT,
    CONF_MORNING_END,
    CONF_OBJECT_ID,
    CONF_TARGET,
    CONFIRM_TIMEOUT,
    DEFAULT_MORNING_END,
    DEFAULT_TEMPERATURE,
    DOMAIN,
    MANUAL_CHANGE_SETTLE,
    MAX_RETRIES,
    SHIFT_DAYS_AHEAD,
    SIGNAL_HUB_UPDATED,
    schedule_signal,
)
from .model import (
    MAX_SHIFT,
    SHIFT_STEP,
    WEEKDAYS,
    InvalidProgramError,
    MorningShifts,
    Transition,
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
    valid_shift,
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
REASON_SHIFT = "morning_shift"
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


def _is_past(key: str, today: date) -> bool:
    try:
        return date.fromisoformat(key) < today
    except ValueError:
        return True


class ShiftError(Exception):
    """Raised when a morning shift is not valid."""

    def __init__(self, reason: str, **placeholders: Any) -> None:
        """Store the reason, used as the translation key suffix."""
        self.reason = reason
        self.placeholders = {key: str(value) for key, value in placeholders.items()}
        super().__init__(reason)


class HubRuntime:
    """Shared state of the integration: store, morning shifts and schedules."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, store: SchedulerStore
    ) -> None:
        """Read the end of the morning from the options of the config entry."""
        self.hass = hass
        self.entry = entry
        self.store = store
        self.schedules: dict[str, ScheduleRuntime] = {}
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

    def shifts(self) -> dict[date, int]:
        """Return the stored morning shifts by date, earliest first."""
        result: dict[date, int] = {}
        for key, minutes in self.store.morning_shifts.items():
            try:
                day = date.fromisoformat(key)
            except ValueError:
                continue
            if minutes and valid_shift(minutes):
                result[day] = minutes
        return dict(sorted(result.items()))

    def shift_settings(self) -> MorningShifts:
        """Return the morning shifts applied to the schedules that follow them."""
        return MorningShifts(self.morning_end, self.shifts())

    def nearest_morning(self, now: datetime | None = None) -> date:
        """Return the date a shift without a date applies to.

        That is today until the end of the morning, and tomorrow after it.
        """
        now = now or dt_util.now()
        today = self.today(now)
        if now < local_datetime(today, self.morning_end, self.time_zone):
            return today
        return today + timedelta(days=1)

    async def async_start(self) -> None:
        """Start all schedules and the hub timer."""
        self._prune_shifts()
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

    async def async_set_morning_shift(
        self, minutes: int, day: date | None = None
    ) -> date:
        """Set or replace the morning shift of a date; 0 removes it.

        Without a date it applies to the nearest morning. Returns the date.
        """
        if not valid_shift(minutes):
            raise ShiftError("invalid_minutes", step=SHIFT_STEP, maximum=MAX_SHIFT)
        target = day or self.nearest_morning()
        today = self.today()
        if not today <= target <= today + timedelta(days=SHIFT_DAYS_AHEAD):
            raise ShiftError("invalid_date", days=SHIFT_DAYS_AHEAD)
        key = target.isoformat()
        if minutes:
            changed = self.store.morning_shifts.get(key) != minutes
            self.store.morning_shifts[key] = minutes
        else:
            changed = self.store.morning_shifts.pop(key, None) is not None
        if changed:
            await self.store.async_save()
            self._shifts_changed()
        return target

    async def async_clear_morning_shift(self, day: date | None = None) -> None:
        """Remove the morning shift of a date, by default of the nearest morning."""
        key = (day or self.nearest_morning()).isoformat()
        if self.store.morning_shifts.pop(key, None) is None:
            return
        await self.store.async_save()
        self._shifts_changed()

    def preview(self, day: date, minutes: int) -> dict[str, Any]:
        """Describe how a morning shift would change each schedule on a date."""
        settings = MorningShifts(self.morning_end, {**self.shifts(), day: minutes})
        schedules = []
        for schedule in self.schedules.values():
            follow = schedule.follow_morning_shift
            base = schedule.program.days[day.weekday()]
            schedules.append(
                {
                    "entity_id": schedule.switch_entity_id,
                    "name": schedule.name,
                    "follow_morning_shift": follow,
                    "unit": schedule.unit(),
                    "moves": moved_boundaries(base, minutes, self.morning_end)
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
            "minutes": minutes,
            "saved": self.shifts().get(day, 0),
            "morning_end": format_time(self.morning_end),
            "schedules": schedules,
        }

    def snapshot(self) -> dict[str, Any]:
        """Return the morning-shift part of the data sent to the card."""
        return {
            "morning_end": format_time(self.morning_end),
            "shifts": {
                day.isoformat(): minutes for day, minutes in self.shifts().items()
            },
            "nearest": self.nearest_morning().isoformat(),
            "days_ahead": SHIFT_DAYS_AHEAD,
            "step": SHIFT_STEP,
            "max": MAX_SHIFT,
        }

    @callback
    def _shifts_changed(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_HUB_UPDATED)
        for schedule in self.schedules.values():
            schedule.async_shifts_changed()

    def _prune_shifts(self) -> None:
        today = self.today()
        stale = [key for key in self.store.morning_shifts if _is_past(key, today)]
        for key in stale:
            del self.store.morning_shifts[key]
        if stale:
            self.store.async_schedule_save()

    @callback
    def _schedule_timer(self) -> None:
        """Fire at midnight (pruning) and at the end of the morning.

        Subscribers then get the new nearest morning.
        """
        if self._unsub_timer:
            self._unsub_timer()
        now = dt_util.now()
        candidates = [dt_util.start_of_local_day(now + timedelta(days=1))]
        morning_end = local_datetime(self.today(now), self.morning_end, self.time_zone)
        if morning_end > now:
            candidates.append(morning_end)
        self._unsub_timer = async_track_point_in_utc_time(
            self.hass, self._timer_fired, dt_util.as_utc(min(candidates))
        )

    @callback
    def _timer_fired(self, _now: datetime) -> None:
        self._unsub_timer = None
        self._prune_shifts()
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
        self.follow_morning_shift: bool = subentry.data.get(
            CONF_FOLLOW_MORNING_SHIFT, True
        )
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

    def shift_settings(self) -> MorningShifts | None:
        """Return the morning shifts, or None when the schedule ignores them."""
        return self.hub.shift_settings() if self.follow_morning_shift else None

    @property
    def morning_shift(self) -> int:
        """Return how far today's morning of this schedule moves, in minutes."""
        if (settings := self.shift_settings()) is None:
            return 0
        return settings.shift(self.hub.today())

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
    def async_shifts_changed(self) -> None:
        """Re-evaluate after the morning shifts changed."""
        previous = self.current.temperature if self.current else None
        self._evaluate(REASON_SHIFT, previous)

    def upcoming(self, days: int = 7) -> list[dict[str, Any]]:
        """Return the effective blocks of the next days, starting today."""
        today = self.hub.today()
        settings = self.shift_settings()
        result = []
        for offset in range(days):
            day = today + timedelta(days=offset)
            shift = settings.shift(day) if settings else 0
            result.append(
                {
                    "date": day.isoformat(),
                    "weekday": WEEKDAYS[day.weekday()],
                    "blocks": _blocks(effective_day(self.program, day, settings)),
                    "shift": shift or None,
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
            "follow_morning_shift": self.follow_morning_shift,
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
            "morning_shift": self.hub.snapshot(),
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
            self.program, self.shift_settings(), now, self.hub.time_zone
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
        if reason in (REASON_PROGRAM, REASON_SHIFT):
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

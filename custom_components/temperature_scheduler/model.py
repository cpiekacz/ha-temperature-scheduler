"""Pure schedule model: weekly temperature programs, morning shifts and timelines.

This module deliberately has no Home Assistant imports, so the core logic can be
unit tested in isolation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from decimal import Decimal
import math
import re
from typing import Any

MINUTES_PER_DAY = 1440
MAX_BLOCKS_PER_DAY = 48
WEEKDAYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SHIFT_STEP = 15
MAX_SHIFT = 360

_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_EPSILON = 1e-9


class InvalidProgramError(ValueError):
    """Raised when a weekly program is malformed or out of range.

    ``reason`` doubles as the translation key suffix of the error message.
    """

    def __init__(
        self,
        reason: str,
        *,
        day: str | None = None,
        index: int | None = None,
        **placeholders: Any,
    ) -> None:
        """Store the reason and the location of the problem."""
        self.reason = reason
        self.day = day
        self.index = index
        self.placeholders: dict[str, str] = {
            "day": day or "",
            "block": "" if index is None else str(index + 1),
            **{key: str(value) for key, value in placeholders.items()},
        }
        super().__init__(f"{reason}: {self.placeholders}")


@dataclass(frozen=True, slots=True)
class Block:
    """A block of a day program: ``temperature`` from ``start`` (minutes) on."""

    start: int
    temperature: float


type DayProgram = tuple[Block, ...]


def parse_time(value: str | time) -> int:
    """Parse ``HH:MM`` or ``HH:MM:SS`` (seconds are ignored) into minutes."""
    if isinstance(value, time):
        return value.hour * 60 + value.minute
    if not isinstance(value, str) or not (match := _TIME_RE.match(value.strip())):
        raise ValueError(f"Invalid time: {value!r}")
    hours, minutes = int(match[1]), int(match[2])
    if hours > 23 or minutes > 59 or (match[3] is not None and int(match[3]) > 59):
        raise ValueError(f"Invalid time: {value!r}")
    return hours * 60 + minutes


def format_time(minutes: int) -> str:
    """Format minutes since midnight as ``HH:MM`` (1440 becomes ``24:00``)."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@dataclass(frozen=True, slots=True)
class WeekProgram:
    """A weekly program: one day program per weekday, Monday first."""

    days: tuple[DayProgram, ...]

    @classmethod
    def constant(cls, temperature: float) -> WeekProgram:
        """Return a program that keeps one temperature all week."""
        return cls(tuple((Block(0, temperature),) for _ in WEEKDAYS))

    def as_dict(self) -> dict[str, list[dict[str, Any]]]:
        """Return the JSON representation used by storage, actions and the card."""
        return {
            WEEKDAYS[index]: [
                {"start": format_time(block.start), "temperature": block.temperature}
                for block in day
            ]
            for index, day in enumerate(self.days)
        }

    def temperatures(self) -> set[float]:
        """Return every temperature used in the program."""
        return {block.temperature for day in self.days for block in day}


def parse_program(raw: Any) -> WeekProgram:
    """Validate the structure of a raw program and return it as a model."""
    if not isinstance(raw, Mapping):
        raise InvalidProgramError("not_a_mapping")
    if unknown := sorted(set(raw) - set(WEEKDAYS)):
        raise InvalidProgramError("unknown_day", day=str(unknown[0]))
    days: list[DayProgram] = []
    for name in WEEKDAYS:
        if name not in raw:
            raise InvalidProgramError("missing_day", day=name)
        days.append(_parse_day(name, raw[name]))
    return WeekProgram(tuple(days))


def _parse_day(name: str, raw: Any) -> DayProgram:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise InvalidProgramError("invalid_day", day=name)
    if not raw:
        raise InvalidProgramError("empty_day", day=name)
    if len(raw) > MAX_BLOCKS_PER_DAY:
        raise InvalidProgramError(
            "too_many_blocks", day=name, maximum=MAX_BLOCKS_PER_DAY
        )
    blocks: list[Block] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping) or not {"start", "temperature"} <= set(item):
            raise InvalidProgramError("invalid_block", day=name, index=index)
        try:
            start = parse_time(item["start"])
        except ValueError as err:
            raise InvalidProgramError("invalid_time", day=name, index=index) from err
        temperature = item["temperature"]
        if (
            isinstance(temperature, bool)
            or not isinstance(temperature, (int, float))
            or not math.isfinite(temperature)
        ):
            raise InvalidProgramError("invalid_temperature", day=name, index=index)
        if index == 0 and start != 0:
            raise InvalidProgramError("first_block_not_midnight", day=name)
        if blocks and start <= blocks[-1].start:
            raise InvalidProgramError("not_increasing", day=name, index=index)
        blocks.append(Block(start, float(temperature)))
    return tuple(blocks)


def step_decimals(step: float) -> int:
    """Return how many decimals a step needs (0.5 -> 1, 1 -> 0, 0.25 -> 2)."""
    exponent = Decimal(str(step)).normalize().as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def normalize_temperature(
    value: float, minimum: float, maximum: float, step: float
) -> float:
    """Clamp a temperature to the range and round it to the step grid."""
    clamped = min(max(value, minimum), maximum)
    if step > 0:
        clamped = min(minimum + round((clamped - minimum) / step) * step, maximum)
    return round(clamped, step_decimals(step))


def normalize_program(
    program: WeekProgram, minimum: float, maximum: float, step: float
) -> WeekProgram:
    """Reject temperatures outside the range and round the rest to the step."""
    days: list[DayProgram] = []
    for day_index, day in enumerate(program.days):
        blocks: list[Block] = []
        for index, block in enumerate(day):
            if not minimum - _EPSILON <= block.temperature <= maximum + _EPSILON:
                raise InvalidProgramError(
                    "out_of_range",
                    day=WEEKDAYS[day_index],
                    index=index,
                    temperature=block.temperature,
                    minimum=minimum,
                    maximum=maximum,
                )
            blocks.append(
                Block(
                    block.start,
                    normalize_temperature(block.temperature, minimum, maximum, step),
                )
            )
        days.append(tuple(blocks))
    return WeekProgram(tuple(days))


def merge_equal_neighbours(blocks: Iterable[Block]) -> DayProgram:
    """Merge consecutive blocks that have the same temperature."""
    merged: list[Block] = []
    for block in blocks:
        if merged and merged[-1].temperature == block.temperature:
            continue
        merged.append(block)
    return tuple(merged)


def shift_morning(day: DayProgram, delta: int, morning_end: int) -> DayProgram:
    """Shift block boundaries inside (00:00, morning_end) by ``delta`` minutes.

    A boundary clamped to 00:00 replaces the night block, a block pushed past the
    first fixed boundary disappears, and equal neighbours are merged.
    """
    if delta == 0:
        return day
    moving = sorted(
        (
            Block(min(max(block.start + delta, 0), MINUTES_PER_DAY), block.temperature)
            for block in day[1:]
            if block.start < morning_end
        ),
        key=lambda block: block.start,
    )
    fixed = [block for block in day[1:] if block.start >= morning_end]
    limit = fixed[0].start if fixed else MINUTES_PER_DAY
    out = [day[0]]
    for block in moving:
        if block.start >= limit:
            continue
        if block.start == out[-1].start:
            out[-1] = block
        else:
            out.append(block)
    return merge_equal_neighbours((*out, *fixed))


def valid_shift(minutes: int) -> bool:
    """Return whether a morning shift is on the 15-minute grid within ±6 h."""
    return -MAX_SHIFT <= minutes <= MAX_SHIFT and minutes % SHIFT_STEP == 0


def round_shift(minutes: int) -> int:
    """Round minutes to the nearest valid morning shift."""
    rounded = SHIFT_STEP * round(minutes / SHIFT_STEP)
    return min(max(rounded, -MAX_SHIFT), MAX_SHIFT)


@dataclass(frozen=True, slots=True)
class MorningShifts:
    """One-time morning shifts (in minutes) of given dates."""

    morning_end: int
    shifts: Mapping[date, int] = field(default_factory=dict)

    def shift(self, day: date) -> int:
        """Return how far the morning of a date moves, in minutes."""
        return self.shifts.get(day, 0)


def effective_day(
    program: WeekProgram, day: date, shifts: MorningShifts | None
) -> DayProgram:
    """Return the blocks that apply on a date, after its morning shift."""
    base = program.days[day.weekday()]
    if shifts is None or not (delta := shifts.shift(day)):
        return base
    return shift_morning(base, delta, shifts.morning_end)


def moved_boundaries(
    day: DayProgram, delta: int, morning_end: int
) -> list[dict[str, Any]]:
    """Describe which boundaries a morning shift moves (for previews)."""
    return [
        {
            "temperature": block.temperature,
            "from": format_time(block.start),
            "to": format_time(min(max(block.start + delta, 0), MINUTES_PER_DAY)),
        }
        for block in day[1:]
        if block.start < morning_end and delta
    ]


def local_datetime(day: date, minute: int, tz: tzinfo) -> datetime:
    """Return the aware datetime of a wall-clock time on a date.

    Ambiguous times (autumn) resolve to their first occurrence. Times that do not
    exist (spring gap) resolve to the first instant after the gap.
    """
    day += timedelta(days=minute // MINUTES_PER_DAY)
    minute %= MINUTES_PER_DAY
    naive = datetime.combine(day, time(minute // 60, minute % 60))
    aware = naive.replace(tzinfo=tz)
    if aware.astimezone(UTC).astimezone(tz).replace(tzinfo=None) == naive:
        return aware
    candidate = min(
        naive.replace(tzinfo=tz, fold=0).astimezone(UTC),
        naive.replace(tzinfo=tz, fold=1).astimezone(UTC),
    )
    while candidate.astimezone(tz).replace(tzinfo=None) < naive:
        candidate += timedelta(minutes=1)
    return candidate.astimezone(tz)


@dataclass(frozen=True, slots=True)
class Transition:
    """The moment from which a temperature applies."""

    at: datetime
    temperature: float


def timeline(
    program: WeekProgram,
    shifts: MorningShifts | None,
    first_day: date,
    days: int,
    tz: tzinfo,
) -> list[Transition]:
    """Return the temperature changes over ``days`` days from ``first_day``."""
    out: list[Transition] = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        for block in effective_day(program, day, shifts):
            at = local_datetime(day, block.start, tz)
            if out and at <= out[-1].at:
                # Several boundaries collapsed onto one instant (DST gap).
                out[-1] = Transition(out[-1].at, block.temperature)
                if len(out) > 1 and out[-2].temperature == out[-1].temperature:
                    out.pop()
                continue
            if out and out[-1].temperature == block.temperature:
                continue
            out.append(Transition(at, block.temperature))
    return out


def current_and_next(
    program: WeekProgram,
    shifts: MorningShifts | None,
    now: datetime,
    tz: tzinfo,
) -> tuple[Transition, Transition | None]:
    """Return the running temperature (with its start) and the next change."""
    today = now.astimezone(tz).date()
    changes = timeline(program, shifts, today - timedelta(days=7), 16, tz)
    current = changes[0]
    upcoming: Transition | None = None
    for change in changes:
        if change.at <= now:
            current = change
        else:
            upcoming = change
            break
    return current, upcoming

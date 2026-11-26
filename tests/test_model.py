"""Tests of the pure schedule model."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.temperature_scheduler.model import (
    Block,
    InvalidProgramError,
    MorningShifts,
    WeekProgram,
    current_and_next,
    effective_day,
    format_time,
    local_datetime,
    merge_equal_neighbours,
    moved_boundaries,
    normalize_program,
    normalize_temperature,
    parse_program,
    parse_time,
    round_shift,
    shift_morning,
    step_decimals,
    timeline,
    valid_shift,
)

WARSAW = ZoneInfo("Europe/Warsaw")
CWU_WEEKDAY = [
    {"start": "00:00", "temperature": 38},
    {"start": "05:00", "temperature": 46},
    {"start": "08:30", "temperature": 42},
    {"start": "18:30", "temperature": 46},
    {"start": "23:30", "temperature": 38},
]
CWU_WEEKEND = [
    {"start": "00:00", "temperature": 38},
    {"start": "07:00", "temperature": 46},
    {"start": "10:30", "temperature": 42},
    {"start": "18:30", "temperature": 46},
    {"start": "23:30", "temperature": 38},
]
CWU = {
    **dict.fromkeys(("mon", "tue", "wed", "thu", "fri"), CWU_WEEKDAY),
    "sat": CWU_WEEKEND,
    "sun": CWU_WEEKEND,
}


def day_of(raw: list[dict[str, object]]) -> tuple[Block, ...]:
    return tuple(
        Block(parse_time(str(item["start"])), float(item["temperature"]))
        for item in raw
    )  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "minutes"),
    [("00:00", 0), ("6:30", 390), ("23:59", 1439), ("08:30:00", 510)],
)
def test_parse_time(text: str, minutes: int) -> None:
    assert parse_time(text) == minutes


@pytest.mark.parametrize("text", ["24:00", "7", "12:60", "ab:cd", "", "10:00:61"])
def test_parse_time_invalid(text: str) -> None:
    with pytest.raises(ValueError, match="Invalid time"):
        parse_time(text)


def test_format_time() -> None:
    assert format_time(0) == "00:00"
    assert format_time(510) == "08:30"
    assert format_time(1440) == "24:00"


def test_parse_program_round_trip() -> None:
    program = parse_program(CWU)
    assert program.as_dict()["sat"][1] == {"start": "07:00", "temperature": 46.0}
    assert program.temperatures() == {38.0, 42.0, 46.0}
    assert WeekProgram.constant(20).days[3] == (Block(0, 20),)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        pytest.param([], "not_a_mapping", id="list"),
        pytest.param({**CWU, "xyz": []}, "unknown_day", id="unknown-day"),
        pytest.param(
            {k: v for k, v in CWU.items() if k != "sun"}, "missing_day", id="missing"
        ),
        pytest.param({**CWU, "mon": "00:00"}, "invalid_day", id="string-day"),
        pytest.param({**CWU, "mon": []}, "empty_day", id="empty"),
        pytest.param(
            {
                **CWU,
                "mon": [{"start": f"{h:02d}:00", "temperature": 20} for h in range(24)]
                * 3,
            },
            "too_many_blocks",
            id="too-many",
        ),
        pytest.param(
            {**CWU, "mon": [{"start": "00:00"}]}, "invalid_block", id="no-temp"
        ),
        pytest.param(
            {**CWU, "mon": [{"start": "x", "temperature": 1}]},
            "invalid_time",
            id="bad-time",
        ),
        pytest.param(
            {**CWU, "mon": [{"start": "00:00", "temperature": True}]},
            "invalid_temperature",
            id="bool",
        ),
        pytest.param(
            {**CWU, "mon": [{"start": "00:00", "temperature": float("nan")}]},
            "invalid_temperature",
            id="nan",
        ),
        pytest.param(
            {**CWU, "mon": [{"start": "01:00", "temperature": 20}]},
            "first_block_not_midnight",
            id="first",
        ),
        pytest.param(
            {
                **CWU,
                "mon": [
                    {"start": "00:00", "temperature": 20},
                    {"start": "00:00", "temperature": 21},
                ],
            },
            "not_increasing",
            id="order",
        ),
    ],
)
def test_parse_program_errors(raw: object, reason: str) -> None:
    with pytest.raises(InvalidProgramError) as err:
        parse_program(raw)
    assert err.value.reason == reason


def test_invalid_program_placeholders() -> None:
    with pytest.raises(InvalidProgramError) as err:
        parse_program(
            {
                **CWU,
                "tue": [
                    {"start": "00:00", "temperature": 20},
                    {"start": "x", "temperature": 1},
                ],
            }
        )
    assert err.value.placeholders == {"day": "tue", "block": "2"}


@pytest.mark.parametrize(
    ("value", "expected"),
    [(19.26, 19.5), (19.24, 19.0), (17.0, 18.0), (25.0, 22.0), (21.5, 21.5)],
)
def test_normalize_temperature(value: float, expected: float) -> None:
    assert normalize_temperature(value, 18, 22, 0.5) == expected


def test_step_decimals() -> None:
    assert step_decimals(0.5) == 1
    assert step_decimals(1) == 0
    assert step_decimals(0.25) == 2


def test_normalize_program() -> None:
    program = parse_program(
        {day: [{"start": "00:00", "temperature": 41.6}] for day in CWU}
    )
    assert normalize_program(program, 28, 55, 1).days[0] == (Block(0, 42.0),)
    with pytest.raises(InvalidProgramError) as err:
        normalize_program(parse_program(CWU), 40, 55, 1)
    assert err.value.reason == "out_of_range"
    assert err.value.placeholders["minimum"] == "40"


def test_merge_equal_neighbours() -> None:
    assert merge_equal_neighbours([Block(0, 20), Block(60, 20), Block(120, 21)]) == (
        Block(0, 20),
        Block(120, 21),
    )


def test_shift_later_reproduces_weekend() -> None:
    """A weekday morning 2 h later behaves like the weekend."""
    assert shift_morning(day_of(CWU_WEEKDAY), 120, 720) == day_of(CWU_WEEKEND)


def test_shift_earlier() -> None:
    shifted = shift_morning(day_of(CWU_WEEKDAY), -90, 720)
    assert [(format_time(b.start), b.temperature) for b in shifted] == [
        ("00:00", 38),
        ("03:30", 46),
        ("07:00", 42),
        ("18:30", 46),
        ("23:30", 38),
    ]


def test_shift_clamps_to_midnight() -> None:
    day = day_of(
        [{"start": "00:00", "temperature": 18}, {"start": "01:00", "temperature": 21}]
    )
    assert shift_morning(day, -120, 720) == (Block(0, 21),)


def test_shift_drops_block_pushed_past_fixed_boundary() -> None:
    day = day_of(
        [
            {"start": "00:00", "temperature": 18},
            {"start": "11:00", "temperature": 21},
            {"start": "13:00", "temperature": 19},
        ]
    )
    assert shift_morning(day, 180, 720) == (Block(0, 18), Block(780, 19))


def test_shift_zero_is_identity() -> None:
    day = day_of(CWU_WEEKDAY)
    assert shift_morning(day, 0, 720) is day


def test_effective_day_and_morning_shifts() -> None:
    program = parse_program(CWU)
    friday = date(2026, 11, 27)
    shifts = MorningShifts(720, {friday: -90})
    assert shifts.shift(friday) == -90
    assert shifts.shift(friday + timedelta(days=1)) == 0
    assert effective_day(program, friday, shifts)[1] == Block(210, 46)
    assert effective_day(program, friday, None) == program.days[4]
    assert effective_day(program, friday + timedelta(days=1), shifts) == program.days[5]


@pytest.mark.parametrize(
    ("minutes", "valid"),
    [(0, True), (15, True), (-360, True), (360, True), (20, False), (375, False)],
)
def test_valid_shift(minutes: int, valid: bool) -> None:
    assert valid_shift(minutes) is valid


@pytest.mark.parametrize(
    ("minutes", "rounded"),
    [(-90, -90), (8, 15), (7, 0), (-8, -15), (-390, -360), (500, 360)],
)
def test_round_shift(minutes: int, rounded: int) -> None:
    assert round_shift(minutes) == rounded


def test_moved_boundaries() -> None:
    assert moved_boundaries(day_of(CWU_WEEKDAY), -90, 720) == [
        {"temperature": 46.0, "from": "05:00", "to": "03:30"},
        {"temperature": 42.0, "from": "08:30", "to": "07:00"},
    ]
    assert moved_boundaries(day_of(CWU_WEEKDAY), 0, 720) == []


def test_local_datetime_regular() -> None:
    assert local_datetime(date(2026, 11, 26), 510, WARSAW) == datetime(
        2026, 11, 26, 8, 30, tzinfo=WARSAW
    )
    assert local_datetime(date(2026, 11, 26), 1440, WARSAW) == datetime(
        2026, 11, 27, 0, 0, tzinfo=WARSAW
    )


def test_local_datetime_spring_gap() -> None:
    """02:30 does not exist on 2027-03-28; the change happens at 03:00 CEST."""
    result = local_datetime(date(2027, 3, 28), 150, WARSAW)
    assert result.hour == 3
    assert result.minute == 0
    assert result.utcoffset() == timedelta(hours=2)


def test_local_datetime_autumn_ambiguous() -> None:
    """02:30 happens twice on 2026-10-25; the first occurrence (CEST) is used."""
    result = local_datetime(date(2026, 10, 25), 150, WARSAW)
    assert (result.hour, result.minute) == (2, 30)
    assert result.utcoffset() == timedelta(hours=2)


def test_timeline_merges_and_collapses_dst_gap() -> None:
    raw = {
        day: [
            {"start": "00:00", "temperature": 18},
            {"start": "02:10", "temperature": 19},
            {"start": "02:40", "temperature": 21},
        ]
        for day in CWU
    }
    changes = timeline(parse_program(raw), None, date(2027, 3, 28), 1, WARSAW)
    assert [(c.at.hour, c.at.minute, c.temperature) for c in changes] == [
        (0, 0, 18),
        (3, 0, 21),
    ]


def test_current_and_next() -> None:
    program = parse_program(CWU)
    now = datetime(2026, 11, 26, 14, 15, tzinfo=WARSAW)
    current, upcoming = current_and_next(program, None, now, WARSAW)
    assert current.temperature == 42
    assert current.at == datetime(2026, 11, 26, 8, 30, tzinfo=WARSAW)
    assert upcoming is not None
    assert upcoming.temperature == 46
    assert upcoming.at == datetime(2026, 11, 26, 18, 30, tzinfo=WARSAW)


def test_current_and_next_across_midnight_with_morning_shift() -> None:
    program = parse_program(CWU)
    now = datetime(2026, 11, 26, 23, 45, tzinfo=WARSAW)
    shifts = MorningShifts(720, {date(2026, 11, 27): -90})
    current, upcoming = current_and_next(program, shifts, now, WARSAW)
    assert current.temperature == 38
    assert current.at == datetime(2026, 11, 26, 23, 30, tzinfo=WARSAW)
    assert upcoming is not None
    assert upcoming.at == datetime(2026, 11, 27, 3, 30, tzinfo=WARSAW)


def test_constant_program_has_no_next_change() -> None:
    current, upcoming = current_and_next(
        WeekProgram.constant(20),
        None,
        datetime(2026, 11, 26, 12, tzinfo=WARSAW),
        WARSAW,
    )
    assert current.temperature == 20
    assert upcoming is None

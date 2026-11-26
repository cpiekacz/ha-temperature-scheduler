"""Tests of the one-time morning shift: actions, attributes and schedules."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.temperature_scheduler.const import DOMAIN

from .conftest import (
    CWU,
    CWU_NEXT,
    CWU_PROGRAM,
    CWU_SWITCH,
    THURSDAY_1415,
    VENT_SWITCH,
    SetupIntegration,
    stored,
)

pytestmark = pytest.mark.usefixtures("targets")


@pytest.fixture
async def loaded(
    hass: HomeAssistant,
    targets: None,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    hass_storage[DOMAIN] = stored({"cwu": {"enabled": True, "program": CWU_PROGRAM}})
    await setup_integration()


async def _set(hass: HomeAssistant, **data: Any) -> None:
    await hass.services.async_call(DOMAIN, "set_morning_shift", data, blocking=True)
    await hass.async_block_till_done()


def _shifts(hass_storage: dict[str, Any]) -> dict[str, int]:
    shifts: dict[str, int] = hass_storage[DOMAIN]["data"]["morning_shifts"]
    return shifts


@pytest.mark.usefixtures("loaded")
async def test_shift_after_the_morning_is_for_tomorrow(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    hass_storage: dict[str, Any],
) -> None:
    await _set(hass, minutes=-90)
    assert _shifts(hass_storage) == {"2026-11-27": -90}
    assert hass.states.get(CWU_SWITCH).attributes["morning_shift"] == 0
    assert number_calls == []

    # Tonight the program is unchanged; tomorrow 46 °C starts at 03:30, not 05:00.
    freezer.move_to("2026-11-26T22:30:00+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(CWU_NEXT).state == "2026-11-27T02:30:00+00:00"
    assert [call.data["value"] for call in number_calls] == [38.0]
    hass.states.async_set(CWU, "38", {"min": 28, "max": 55, "step": 1})  # confirmed
    await hass.async_block_till_done()

    number_calls.clear()
    freezer.move_to("2026-11-27T02:30:00+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [call.data["value"] for call in number_calls] == [46.0]
    assert hass.states.get(CWU_SWITCH).attributes["morning_shift"] == -90


async def test_shift_before_the_end_of_the_morning_applies_today(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    hass_storage: dict[str, Any],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to("2026-11-27T03:00:00+00:00")  # Friday 04:00 in Warsaw
    hass_storage[DOMAIN] = stored({"cwu": {"enabled": True, "program": CWU_PROGRAM}})
    hass.states.async_set(CWU, "38", {"min": 28, "max": 55, "step": 1})
    await setup_integration()
    assert number_calls == []

    await _set(hass, minutes=-90)
    assert _shifts(hass_storage) == {"2026-11-27": -90}
    # 46 °C now starts at 03:30, so the current block changes right away.
    assert [call.data["value"] for call in number_calls] == [46.0]
    assert hass.states.get(CWU_SWITCH).attributes["morning_shift"] == -90


@pytest.mark.usefixtures("loaded")
async def test_replace_zero_and_clear(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    await _set(hass, minutes=-120, date="2026-11-27")
    await _set(hass, minutes=60, date="2026-11-29")
    await _set(hass, minutes=60, date="2026-11-29")  # unchanged
    await _set(hass, minutes=45, date="2026-11-29")
    assert _shifts(hass_storage) == {"2026-11-27": -120, "2026-11-29": 45}

    await _set(hass, minutes=0, date="2026-11-27")
    await _set(hass, minutes=0, date="2026-11-27")  # nothing to remove
    assert _shifts(hass_storage) == {"2026-11-29": 45}

    # Without a date: the nearest morning (tomorrow), which has no shift.
    await hass.services.async_call(DOMAIN, "clear_morning_shift", {}, blocking=True)
    assert _shifts(hass_storage) == {"2026-11-29": 45}
    await hass.services.async_call(
        DOMAIN, "clear_morning_shift", {"date": "2026-11-29"}, blocking=True
    )
    assert _shifts(hass_storage) == {}


@pytest.mark.usefixtures("loaded")
@pytest.mark.parametrize(
    ("data", "key", "placeholders"),
    [
        pytest.param(
            {"minutes": 20},
            "morning_shift_invalid_minutes",
            {"step": "15", "maximum": "360"},
            id="step",
        ),
        pytest.param(
            {"minutes": -375},
            "morning_shift_invalid_minutes",
            {"step": "15", "maximum": "360"},
            id="range",
        ),
        pytest.param(
            {"minutes": -60, "date": "2026-11-25"},
            "morning_shift_invalid_date",
            {"days": "14"},
            id="past",
        ),
        pytest.param(
            {"minutes": -60, "date": "2026-12-11"},
            "morning_shift_invalid_date",
            {"days": "14"},
            id="far",
        ),
    ],
)
async def test_set_morning_shift_validation(
    hass: HomeAssistant,
    data: dict[str, Any],
    key: str,
    placeholders: dict[str, str],
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "set_morning_shift", data, blocking=True)
    assert err.value.translation_key == key
    assert err.value.translation_placeholders == placeholders


@pytest.mark.usefixtures("loaded")
async def test_schedules_that_ignore_the_shift(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    await _set(hass, minutes=60, date="2026-11-26")
    await _set(hass, minutes=-30, date="2026-12-10")
    assert hass.states.get(CWU_SWITCH).attributes["morning_shift"] == 60
    assert hass.states.get(VENT_SWITCH).attributes["morning_shift"] == 0

    response = await hass.services.async_call(
        DOMAIN,
        "get_schedule",
        {"entity_id": [CWU_SWITCH, VENT_SWITCH]},
        blocking=True,
        return_response=True,
    )
    shifts = {"2026-11-26": 60, "2026-12-10": -30}
    assert response[CWU_SWITCH]["morning_shifts"] == shifts
    assert response[CWU_SWITCH]["follow_morning_shift"] is True
    assert response[VENT_SWITCH]["morning_shifts"] == shifts
    assert response[VENT_SWITCH]["follow_morning_shift"] is False


@pytest.mark.usefixtures("loaded")
async def test_past_shifts_are_pruned_at_midnight(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    await _set(hass, minutes=-90, date="2026-11-27")
    await _set(hass, minutes=30, date="2026-11-28")
    freezer.move_to("2026-11-27T23:00:05+00:00")  # Saturday 00:00:05 local
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    freezer.tick(15)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _shifts(hass_storage) == {"2026-11-28": 30}
    assert hass.states.get(CWU_SWITCH).attributes["morning_shift"] == 30


async def test_invalid_stored_shifts_are_ignored_and_pruned(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    hass_storage[DOMAIN] = stored(
        {"cwu": {"enabled": True, "program": CWU_PROGRAM}},
        {"2026-11-26": 20, "2026-11-27": -60, "2026-11-20": 30, "nope": 15},
    )
    hass_storage[DOMAIN]["data"]["morning_shifts"]["2026-11-28"] = "x"
    await setup_integration()
    freezer.tick(15)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(CWU_SWITCH).attributes["morning_shift"] == 0
    assert _shifts(hass_storage) == {"2026-11-26": 20, "2026-11-27": -60}


async def test_actions_need_a_loaded_entry(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    for service, data in (
        ("set_morning_shift", {"minutes": -60}),
        ("clear_morning_shift", {}),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await hass.services.async_call(DOMAIN, service, data, blocking=True)
        assert err.value.translation_key == "not_loaded"

"""Tests of the one-time wake-up shift: actions, entities and schedules."""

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
    THURSDAY_1415,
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


@pytest.mark.usefixtures("loaded")
async def test_wake_up_tomorrow_shifts_the_morning(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    hass_storage: dict[str, Any],
) -> None:
    await hass.services.async_call(
        DOMAIN, "set_wake_up", {"time": "05:00"}, blocking=True
    )
    await hass.async_block_till_done()

    wake_up = hass.states.get("time.wake_up")
    assert wake_up.state == "05:00:00"
    assert wake_up.attributes["date"] == "2026-11-27"
    assert wake_up.attributes["override"] is True
    assert wake_up.attributes["shift_minutes"] == -90
    assert hass_storage[DOMAIN]["data"]["wake_up_overrides"] == {"2026-11-27": "05:00"}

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
    assert hass.states.get("sensor.wake_up_today").state == "2026-11-27T04:00:00+00:00"
    assert hass.states.get("sensor.wake_up_today").attributes["override"] is True


@pytest.mark.usefixtures("loaded")
async def test_typical_time_removes_the_override(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        DOMAIN, "set_wake_up", {"time": "05:00", "date": "2026-11-27"}, blocking=True
    )
    await hass.services.async_call(
        DOMAIN, "set_wake_up", {"time": "06:30", "date": "2026-11-27"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("time.wake_up").attributes["override"] is False


@pytest.mark.usefixtures("loaded")
async def test_clear_and_reset_button(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        DOMAIN, "set_wake_up", {"time": "08:30", "date": "2026-11-27"}, blocking=True
    )
    await hass.services.async_call(
        DOMAIN, "set_wake_up", {"time": "09:00", "date": "2026-11-29"}, blocking=True
    )
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.wake_up_reset"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("time.wake_up").attributes["override"] is False

    await hass.services.async_call(
        DOMAIN, "clear_wake_up", {"date": "2026-11-29"}, blocking=True
    )
    await hass.services.async_call(DOMAIN, "clear_wake_up", {}, blocking=True)
    await hass.services.async_call(
        DOMAIN, "clear_wake_up", {"date": "2026-11-29"}, blocking=True
    )


@pytest.mark.usefixtures("loaded")
async def test_time_entity_sets_the_next_morning(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": "time.wake_up", "time": "07:15"},
        blocking=True,
    )
    await hass.async_block_till_done()
    state = hass.states.get("time.wake_up")
    assert state.state == "07:15:00"
    assert state.attributes["date"] == "2026-11-27"

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "time",
            "set_value",
            {"entity_id": "time.wake_up", "time": "12:30"},
            blocking=True,
        )
    assert err.value.translation_key == "wake_up_after_morning_end"


@pytest.mark.usefixtures("loaded")
@pytest.mark.parametrize(
    ("data", "key"),
    [
        pytest.param(
            {"time": "13:00"}, "wake_up_after_morning_end", id="after-morning"
        ),
        pytest.param(
            {"time": "05:00", "date": "2026-11-25"}, "wake_up_invalid_date", id="past"
        ),
        pytest.param(
            {"time": "05:00", "date": "2026-12-25"}, "wake_up_invalid_date", id="far"
        ),
    ],
)
async def test_set_wake_up_validation(
    hass: HomeAssistant, data: dict[str, str], key: str
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "set_wake_up", data, blocking=True)
    assert err.value.translation_key == key


@pytest.mark.usefixtures("loaded")
async def test_early_morning_defaults_to_today(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-11-27T00:30:00+00:00")  # Friday 01:30 local
    await hass.services.async_call(
        DOMAIN, "set_wake_up", {"time": "05:00"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("time.wake_up").attributes["date"] == "2026-11-27"


@pytest.mark.usefixtures("loaded")
async def test_past_overrides_are_pruned_at_midnight(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    await hass.services.async_call(
        DOMAIN, "set_wake_up", {"time": "05:00", "date": "2026-11-27"}, blocking=True
    )
    freezer.move_to("2026-11-27T23:00:05+00:00")  # Saturday 00:00:05 local
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    freezer.tick(15)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.wake_up_today").state == "2026-11-28T07:30:00+00:00"
    assert hass_storage[DOMAIN]["data"]["wake_up_overrides"] == {}


async def test_actions_need_a_loaded_entry(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "set_wake_up", {"time": "05:00"}, blocking=True
        )
    assert err.value.translation_key == "not_loaded"
    assert CWU

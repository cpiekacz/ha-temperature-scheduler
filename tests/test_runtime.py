"""Tests of how schedules write to their targets."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.temperature_scheduler.const import DOMAIN

from .conftest import (
    CWU,
    CWU_PROGRAM,
    CWU_SETPOINT,
    CWU_SWITCH,
    FLOOR,
    FLOOR_PROGRAM,
    FLOOR_SWITCH,
    THURSDAY_1415,
    VENT,
    SetupIntegration,
    stored,
)

CWU_ATTRS = {"min": 28, "max": 55, "step": 1, "unit_of_measurement": "°C"}
AT_1830 = "2026-11-26T17:30:00+00:00"


async def move_to(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, when: str
) -> None:
    freezer.move_to(when)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: int
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


@pytest.fixture
def cwu_storage(hass_storage: dict[str, Any]) -> dict[str, Any]:
    hass_storage[DOMAIN] = stored({"cwu": {"enabled": True, "program": CWU_PROGRAM}})
    return hass_storage


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_block_boundary_writes_number(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    assert number_calls == []

    await move_to(hass, freezer, AT_1830)
    assert len(number_calls) == 1
    assert number_calls[0].data == {"entity_id": CWU, "value": 46.0}
    assert float(hass.states.get(CWU_SETPOINT).state) == 46


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_no_write_when_target_already_matches(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    hass.states.async_set(CWU, "46", CWU_ATTRS)
    await move_to(hass, freezer, AT_1830)
    assert number_calls == []


@pytest.mark.usefixtures("targets")
async def test_climate_target_uses_set_temperature(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    climate_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    hass_storage[DOMAIN] = stored(
        {"floor": {"enabled": True, "program": FLOOR_PROGRAM}}
    )
    await setup_integration()
    await move_to(hass, freezer, "2026-11-26T18:00:00+00:00")  # 19:00 local
    assert len(climate_calls) == 1
    assert climate_calls[0].data == {"entity_id": FLOOR, "temperature": 19.5}
    assert hass.states.get(FLOOR_SWITCH).attributes["last_error"] is None


@pytest.mark.usefixtures("targets")
async def test_input_number_target_is_updated(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    program = {
        day: [
            {"start": "00:00", "temperature": 20},
            {"start": "22:00", "temperature": 22},
        ]
        for day in CWU_PROGRAM
    }
    hass_storage[DOMAIN] = stored({"vent": {"enabled": True, "program": program}})
    await setup_integration()
    await move_to(hass, freezer, "2026-11-26T21:00:00+00:00")  # 22:00 local
    assert float(hass.states.get(VENT).state) == 22


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_switch_off_and_on(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": CWU_SWITCH}, blocking=True
    )
    assert hass.states.get(CWU_SWITCH).state == "off"
    await move_to(hass, freezer, AT_1830)
    assert number_calls == []
    # The setpoint sensor keeps following the program while the schedule is off.
    assert float(hass.states.get(CWU_SETPOINT).state) == 46

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": CWU_SWITCH}, blocking=True
    )
    await hass.async_block_till_done()
    assert [call.data["value"] for call in number_calls] == [46.0]


@pytest.mark.usefixtures("targets")
@pytest.mark.parametrize(
    ("block_start", "expected"),
    [
        pytest.param("2026-11-26T05:00:00+01:00", [42.0], id="missed-transition"),
        pytest.param("2026-11-26T08:30:00+01:00", [], id="up-to-date"),
    ],
)
async def test_startup_catches_up_only_after_a_missed_transition(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
    block_start: str,
    expected: list[float],
) -> None:
    freezer.move_to(THURSDAY_1415)
    hass.states.async_set(CWU, "46", CWU_ATTRS)
    hass_storage[DOMAIN] = stored(
        {
            "cwu": {
                "enabled": True,
                "program": CWU_PROGRAM,
                "last_applied": {
                    "block_start": block_start,
                    "value": 46,
                    "at": block_start,
                },
            }
        }
    )
    await setup_integration()
    assert [call.data["value"] for call in number_calls] == expected


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_unavailable_target_is_set_when_it_returns(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    hass.states.async_set(CWU, STATE_UNAVAILABLE, CWU_ATTRS)
    await hass.async_block_till_done()
    await move_to(hass, freezer, AT_1830)
    assert number_calls == []

    hass.states.async_set(CWU, "40", CWU_ATTRS)
    await hass.async_block_till_done()
    assert [call.data["value"] for call in number_calls] == [46.0]


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_manual_change_is_respected_after_reconnect(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    await move_to(hass, freezer, AT_1830)
    hass.states.async_set(CWU, "46", CWU_ATTRS)  # the device confirms
    await tick(hass, freezer, 120)
    hass.states.async_set(CWU, "44", CWU_ATTRS)  # someone changes it by hand
    await hass.async_block_till_done()
    hass.states.async_set(CWU, STATE_UNAVAILABLE, CWU_ATTRS)
    await hass.async_block_till_done()
    hass.states.async_set(CWU, "44", CWU_ATTRS)
    await hass.async_block_till_done()
    assert [call.data["value"] for call in number_calls] == [46.0]


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_unconfirmed_write_is_retried_then_reported(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    await move_to(hass, freezer, AT_1830)
    await tick(hass, freezer, 61)
    await tick(hass, freezer, 61)
    await tick(hass, freezer, 61)
    assert [call.data["value"] for call in number_calls] == [46.0, 46.0, 46.0]
    assert hass.states.get(CWU_SWITCH).attributes["last_error"] == "not_confirmed"

    # A later confirmation clears nothing by itself, but the next block works again.
    hass.states.async_set(CWU, "46", CWU_ATTRS)
    await move_to(hass, freezer, "2026-11-26T22:30:00+00:00")  # 23:30 local
    hass.states.async_set(CWU, "38", CWU_ATTRS)
    await hass.async_block_till_done()
    assert hass.states.get(CWU_SWITCH).attributes["last_error"] is None


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_failing_service_is_reported(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    setup_integration: SetupIntegration,
) -> None:
    async def fail(call: ServiceCall) -> None:
        raise HomeAssistantError("device offline")

    hass.services.async_register("number", "set_value", fail)
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    await move_to(hass, freezer, AT_1830)
    assert hass.states.get(CWU_SWITCH).attributes["last_error"] == "device offline"


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_program_change_applies_current_block(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    program = {day: [{"start": "00:00", "temperature": 44.4}] for day in CWU_PROGRAM}
    await hass.services.async_call(
        DOMAIN,
        "set_schedule",
        {"entity_id": CWU_SWITCH, "program": program},
        blocking=True,
    )
    await hass.async_block_till_done()
    # Rounded to the step of the target.
    assert [call.data["value"] for call in number_calls] == [44.0]


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_out_of_range_target_value_is_clamped(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    hass.states.async_set(CWU, "42", {**CWU_ATTRS, "max": 45})
    await hass.async_block_till_done()
    await move_to(hass, freezer, AT_1830)
    assert [call.data["value"] for call in number_calls] == [45.0]


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_reload_does_not_write(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()
    hass.states.async_set(CWU, "40", CWU_ATTRS)  # a manual change
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert number_calls == []


@pytest.mark.usefixtures("targets", "cwu_storage")
async def test_reconnect_without_pending_write_leaves_the_device(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    """A device that was away mid-block keeps the value it reports when it returns."""
    freezer.move_to(THURSDAY_1415)
    hass.states.async_set(CWU, STATE_UNAVAILABLE, CWU_ATTRS)
    await setup_integration()
    hass.states.async_set(CWU, "39", CWU_ATTRS)
    await hass.async_block_till_done()
    assert number_calls == []


@pytest.mark.usefixtures("targets")
async def test_new_schedule_waits_for_the_device_value(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    number_calls: list[ServiceCall],
    setup_integration: SetupIntegration,
) -> None:
    """A schedule created while its device is unknown starts from the device value."""
    freezer.move_to(THURSDAY_1415)
    hass.states.async_set(CWU, "unknown", CWU_ATTRS)
    await setup_integration()
    hass.states.async_set(CWU, "43", CWU_ATTRS)
    await hass.async_block_till_done()
    assert number_calls == []
    assert float(hass.states.get(CWU_SETPOINT).state) == 43
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass_storage[DOMAIN]["data"]["schedules"]["cwu"]["program"]["mon"] == [
        {"start": "00:00", "temperature": 43.0}
    ]

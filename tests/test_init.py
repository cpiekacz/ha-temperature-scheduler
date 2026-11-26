"""Tests of setting up, unloading and removing the integration."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.temperature_scheduler.const import DOMAIN

from .conftest import (
    CWU,
    CWU_NEXT,
    CWU_PROGRAM,
    CWU_SETPOINT,
    CWU_SWITCH,
    FLOOR_SWITCH,
    THURSDAY_1415,
    VENT_SWITCH,
    SetupIntegration,
    stored,
)


@pytest.mark.usefixtures("targets")
async def test_setup_creates_entities_and_devices(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    freezer.move_to(THURSDAY_1415)
    await setup_integration()

    assert config_entry.state is ConfigEntryState.LOADED
    switch = hass.states.get(CWU_SWITCH)
    assert switch is not None
    assert switch.state == "on"
    assert switch.attributes["friendly_name"] == "Harmonogram CWU"
    assert switch.attributes["target_entity_id"] == CWU
    assert switch.attributes["last_error"] is None
    # A new schedule starts with the current value of its target all week.
    assert float(hass.states.get(CWU_SETPOINT).state) == 42
    assert hass.states.get(CWU_NEXT).state == "unknown"
    assert hass.states.get(FLOOR_SWITCH) is not None
    assert hass.states.get(VENT_SWITCH) is not None
    assert hass.states.get("time.wake_up").state == "06:30:00"
    assert hass.states.get("sensor.wake_up_today").state == "2026-11-26T05:30:00+00:00"
    assert hass.states.get("button.wake_up_reset") is not None

    entry = entity_registry.async_get(CWU_SWITCH)
    assert entry is not None
    assert entry.config_subentry_id == "cwu"
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, "cwu"), config_entry.entry_id
    )
    assert device is not None
    assert device.name == "Harmonogram CWU"


@pytest.mark.usefixtures("targets")
async def test_stored_program_is_used(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    setup_integration: SetupIntegration,
) -> None:
    freezer.move_to(THURSDAY_1415)
    hass_storage[DOMAIN] = stored({"cwu": {"enabled": True, "program": CWU_PROGRAM}})
    await setup_integration()

    assert float(hass.states.get(CWU_SETPOINT).state) == 42
    next_change = hass.states.get(CWU_NEXT)
    assert next_change.state == "2026-11-26T17:30:00+00:00"
    assert next_change.attributes["temperature"] == 46


@pytest.mark.usefixtures("targets")
async def test_unload_and_reload(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("targets")
async def test_unreadable_storage(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    config_entry: MockConfigEntry,
) -> None:
    hass_storage[DOMAIN] = {
        "version": 1,
        "minor_version": 1,
        "key": DOMAIN,
        "data": {"schedules": ["broken"]},
    }
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR


@pytest.mark.usefixtures("targets")
async def test_removed_schedules_are_pruned_and_entry_removal_deletes_storage(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    hass_storage[DOMAIN] = stored(
        {
            "cwu": {"enabled": True, "program": CWU_PROGRAM},
            "gone": {"enabled": True, "program": CWU_PROGRAM},
        }
    )
    await setup_integration()
    assert "gone" not in hass_storage[DOMAIN]["data"]["schedules"]

    assert await hass.config_entries.async_remove(config_entry.entry_id)
    await hass.async_block_till_done()
    assert DOMAIN not in hass_storage


@pytest.mark.usefixtures("targets")
async def test_subentry_removal_reloads_entry(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    assert hass.config_entries.async_remove_subentry(config_entry, "vent")
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(VENT_SWITCH) is None
    assert hass.states.get(CWU_SWITCH) is not None

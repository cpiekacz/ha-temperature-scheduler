"""Tests of setting up, unloading and removing the integration."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryDataWithId
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.temperature_scheduler.const import (
    CONF_FOLLOW_MORNING_SHIFT,
    CONF_OBJECT_ID,
    CONF_TARGET,
    DOMAIN,
    SUBENTRY_SCHEDULE,
)

from .conftest import (
    CWU,
    CWU_NEXT,
    CWU_PROGRAM,
    CWU_SETPOINT,
    CWU_SWITCH,
    FLOOR,
    FLOOR_SWITCH,
    THURSDAY_1415,
    VENT,
    VENT_SWITCH,
    SetupIntegration,
    stored,
)

LEGACY_ENTITIES = (
    ("time", "wake_up"),
    ("sensor", "wake_up_today"),
    ("button", "wake_up_reset"),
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
    assert switch.attributes["morning_shift"] == 0
    # A new schedule starts with the current value of its target all week.
    assert float(hass.states.get(CWU_SETPOINT).state) == 42
    assert hass.states.get(CWU_NEXT).state == "unknown"
    assert hass.states.get(FLOOR_SWITCH) is not None
    assert hass.states.get(VENT_SWITCH) is not None
    assert hass.states.async_entity_ids("time") == []
    assert hass.states.async_entity_ids("button") == []
    assert len(hass.states.async_entity_ids("sensor")) == 6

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


def _legacy_subentry(
    subentry_id: str, name: str, target: str, follow: bool
) -> ConfigSubentryDataWithId:
    return ConfigSubentryDataWithId(
        data={
            CONF_NAME: name,
            CONF_OBJECT_ID: f"harmonogram_{subentry_id}",
            CONF_TARGET: target,
            "follow_wake_up": follow,
        },
        subentry_id=subentry_id,
        subentry_type=SUBENTRY_SCHEDULE,
        title=name,
        unique_id=target,
    )


def _legacy_entry(hass: HomeAssistant, options: dict[str, Any]) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Harmonogramy temperatur",
        version=1,
        minor_version=1,
        options=options,
        subentries_data=[
            _legacy_subentry("cwu", "Harmonogram CWU", CWU, False),
            _legacy_subentry("floor", "Harmonogram podłogówki", FLOOR, True),
            ConfigSubentryDataWithId(
                data={
                    CONF_NAME: "Harmonogram rekuperacji",
                    CONF_OBJECT_ID: "harmonogram_rekuperacji",
                    CONF_TARGET: VENT,
                },
                subentry_id="vent",
                subentry_type=SUBENTRY_SCHEDULE,
                title="Harmonogram rekuperacji",
                unique_id=VENT,
            ),
        ],
    )
    entry.add_to_hass(hass)
    return entry


@pytest.mark.usefixtures("targets")
async def test_migration_from_wake_up_times(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    entity_registry: er.EntityRegistry,
) -> None:
    """Wake-up times of 0.1 become morning shifts; the wake-up entities go away."""
    freezer.move_to(THURSDAY_1415)
    entry = _legacy_entry(
        hass,
        {
            "typical_wake_up": {"fri": "07:00", "sat": "late"},
            "morning_end": "12:00",
        },
    )
    hass_storage[DOMAIN] = {
        "version": 1,
        "minor_version": 1,
        "key": DOMAIN,
        "data": {
            "schedules": {"cwu": {"enabled": True, "program": CWU_PROGRAM}},
            "wake_up_overrides": {
                "2026-11-27": "05:00",  # Friday, typical 07:00
                "2026-11-28": "08:38",  # Saturday, default 08:30: +8 rounds to +15
                "2026-11-29": "08:35",  # Sunday, +5 rounds to no shift
                "2026-12-01": "00:00",  # Tuesday, -390 is limited to -6 h
                "2026-12-02": "noon",
                "someday": "05:00",
            },
        },
    }
    for domain, key in LEGACY_ENTITIES:
        entity_registry.async_get_or_create(
            domain,
            DOMAIN,
            f"{entry.entry_id}_{key}",
            config_entry=entry,
            suggested_object_id=key,
        )
    kept = entity_registry.async_get_or_create(
        "switch",
        DOMAIN,
        "cwu_enabled",
        config_entry=entry,
        config_subentry_id="cwu",
        suggested_object_id="harmonogram_cwu",
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert (entry.version, entry.minor_version) == (1, 2)
    assert dict(entry.options) == {"morning_end": "12:00"}
    assert entry.subentries["cwu"].data[CONF_FOLLOW_MORNING_SHIFT] is False
    assert entry.subentries["floor"].data[CONF_FOLLOW_MORNING_SHIFT] is True
    assert "follow_wake_up" not in entry.subentries["floor"].data
    assert CONF_FOLLOW_MORNING_SHIFT not in entry.subentries["vent"].data
    data = hass_storage[DOMAIN]["data"]
    assert data["morning_shifts"] == {
        "2026-11-27": -120,
        "2026-11-28": 15,
        "2026-12-01": -360,
    }
    assert "wake_up_overrides" not in data
    assert hass_storage[DOMAIN]["minor_version"] == 2
    for domain, key in LEGACY_ENTITIES:
        assert entity_registry.async_get(f"{domain}.{key}") is None
        assert hass.states.get(f"{domain}.{key}") is None
    assert entity_registry.async_get(kept.entity_id) is not None
    assert hass.states.get(CWU_SWITCH).attributes["morning_shift"] == 0
    assert hass.states.get("switch.harmonogram_floor").attributes["morning_shift"] == 0
    assert hass.states.get(VENT_SWITCH) is not None


@pytest.mark.usefixtures("targets")
async def test_migration_without_storage_or_wake_ups(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    entry = _legacy_entry(hass, {"typical_wake_up": "broken", "morning_end": "10:00"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert dict(entry.options) == {"morning_end": "10:00"}
    assert entry.minor_version == 2


@pytest.mark.usefixtures("targets")
async def test_migration_with_unreadable_storage(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    entry = _legacy_entry(hass, {"morning_end": "12:00"})
    hass_storage[DOMAIN] = {
        "version": 1,
        "minor_version": 1,
        "key": DOMAIN,
        "data": {"schedules": ["broken"]},
    }
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.minor_version == 2
    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_downgrade_is_refused(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, version=2, options={"morning_end": "12:00"})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.MIGRATION_ERROR

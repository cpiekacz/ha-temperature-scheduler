"""Tests of the config flow, options flow and schedule subentry flow."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.temperature_scheduler.config_flow import _hub_options
from custom_components.temperature_scheduler.const import (
    CONF_FOLLOW_MORNING_SHIFT,
    CONF_MORNING_END,
    CONF_OBJECT_ID,
    CONF_TARGET,
    DOMAIN,
    SUBENTRY_SCHEDULE,
)
from custom_components.temperature_scheduler.targets import target_error

from .conftest import CWU, CWU_SWITCH, FLOOR, HUB_OPTIONS, SetupIntegration

HUB_INPUT = {CONF_MORNING_END: "11:30:00"}


async def test_hub_flow_creates_entry(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert list(result["data_schema"].schema) == [CONF_MORNING_END]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], HUB_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Temperature Scheduler"
    assert result["data"] == {}
    assert result["options"] == {CONF_MORNING_END: "11:30"}
    assert result["result"].minor_version == 2


async def test_hub_flow_polish_title(hass: HomeAssistant) -> None:
    hass.config.language = "pl"
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], HUB_INPUT
    )
    assert result["title"] == "Harmonogramy temperatur"


async def test_hub_flow_errors_and_recovery(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MORNING_END: "00:00:00"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_MORNING_END: "invalid_morning_end"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], HUB_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    "user_input", [pytest.param({CONF_MORNING_END: "noon"}, id="bad"), {}]
)
def test_hub_options_invalid_time(user_input: dict[str, Any]) -> None:
    assert _hub_options(user_input) == ({}, {CONF_MORNING_END: "invalid_time"})


@pytest.mark.usefixtures("targets")
async def test_target_error_unsupported_domain(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.outside", "3")
    assert target_error(hass, "sensor.outside") == "unsupported_entity"
    assert target_error(hass, CWU) is None


async def test_hub_flow_single_instance(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


@pytest.mark.usefixtures("targets")
async def test_options_flow(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert list(result["data_schema"].schema) == [CONF_MORNING_END]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MORNING_END: "00:00:00"}
    )
    assert result["errors"] == {CONF_MORNING_END: "invalid_morning_end"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], HUB_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert dict(config_entry.options) == {CONF_MORNING_END: "11:30"}
    assert config_entry.state is ConfigEntryState.LOADED
    assert config_entry.runtime_data.morning_end == 690


async def _start_subentry(
    hass: HomeAssistant, entry: MockConfigEntry
) -> dict[str, Any]:
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_SCHEDULE), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return result


@pytest.mark.usefixtures("targets")
async def test_add_schedule(
    hass: HomeAssistant, entity_registry: er.EntityRegistry
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, minor_version=2, options=HUB_OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await _start_subentry(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: " Harmonogram CWU ",
            CONF_TARGET: CWU,
            CONF_FOLLOW_MORNING_SHIFT: True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Harmonogram CWU"
    await hass.async_block_till_done()

    subentry = next(iter(entry.subentries.values()))
    assert subentry.unique_id == CWU
    assert subentry.data == {
        CONF_NAME: "Harmonogram CWU",
        CONF_OBJECT_ID: "harmonogram_cwu",
        CONF_TARGET: CWU,
        CONF_FOLLOW_MORNING_SHIFT: True,
    }
    assert hass.states.get(CWU_SWITCH) is not None
    assert hass.states.get("sensor.harmonogram_cwu_next_change") is not None


@pytest.mark.usefixtures("targets")
@pytest.mark.parametrize(
    ("user_input", "errors"),
    [
        pytest.param(
            {CONF_NAME: "  ", CONF_OBJECT_ID: "ok", CONF_TARGET: "number.free"},
            {CONF_NAME: "invalid_name"},
            id="name",
        ),
        pytest.param(
            {CONF_NAME: "X", CONF_OBJECT_ID: "Bad Id", CONF_TARGET: "number.free"},
            {CONF_OBJECT_ID: "invalid_object_id"},
            id="object-id",
        ),
        pytest.param(
            {
                CONF_NAME: "X",
                CONF_OBJECT_ID: "harmonogram_cwu",
                CONF_TARGET: "number.free",
            },
            {CONF_OBJECT_ID: "entity_id_in_use"},
            id="in-use",
        ),
        pytest.param(
            {CONF_NAME: "X", CONF_TARGET: "number.missing"},
            {CONF_TARGET: "entity_not_found"},
            id="missing",
        ),
        pytest.param(
            {CONF_NAME: "X", CONF_TARGET: "climate.fan_only"},
            {CONF_TARGET: "no_target_temperature"},
            id="climate-feature",
        ),
        pytest.param(
            {CONF_NAME: "X", CONF_TARGET: "number.no_range"},
            {CONF_TARGET: "no_temperature_range"},
            id="range",
        ),
        pytest.param(
            {CONF_NAME: "X", CONF_TARGET: CWU},
            {CONF_TARGET: "target_in_use"},
            id="target-in-use",
        ),
    ],
)
async def test_add_schedule_errors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
    user_input: dict[str, Any],
    errors: dict[str, str],
) -> None:
    hass.states.async_set(
        "climate.fan_only",
        "fan_only",
        {"min_temp": 7, "max_temp": 35, "supported_features": 0},
    )
    hass.states.async_set("number.no_range", "5", {})
    hass.states.async_set("number.free", "30", {"min": 20, "max": 40, "step": 1})
    await setup_integration()

    result = await _start_subentry(hass, config_entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors

    hass.states.async_set("number.extra", "30", {"min": 20, "max": 40, "step": 1})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NAME: "Extra", CONF_TARGET: "number.extra"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("targets")
async def test_reconfigure_schedule_renames_entities(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
    entity_registry: er.EntityRegistry,
) -> None:
    await setup_integration()
    result = await config_entry.start_subentry_reconfigure_flow(hass, "cwu")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Ciepła woda",
            CONF_OBJECT_ID: "ciepla_woda",
            CONF_TARGET: CWU,
            CONF_FOLLOW_MORNING_SHIFT: False,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert config_entry.subentries["cwu"].title == "Ciepła woda"
    assert config_entry.subentries["cwu"].data[CONF_FOLLOW_MORNING_SHIFT] is False
    assert entity_registry.async_get("switch.ciepla_woda") is not None
    assert entity_registry.async_get("sensor.ciepla_woda_next_change") is not None
    assert entity_registry.async_get(CWU_SWITCH) is None
    assert hass.states.get("switch.ciepla_woda") is not None


@pytest.mark.usefixtures("targets")
async def test_reconfigure_schedule_errors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    result = await config_entry.start_subentry_reconfigure_flow(hass, "cwu")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "CWU", CONF_OBJECT_ID: "harmonogram_cwu", CONF_TARGET: FLOOR},
    )
    assert result["errors"] == {CONF_TARGET: "target_in_use"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "CWU", CONF_OBJECT_ID: "harmonogram_cwu", CONF_TARGET: CWU},
    )
    assert result["type"] is FlowResultType.ABORT


@pytest.mark.usefixtures("targets")
async def test_add_schedule_entity_id_taken_outside_registry(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    """An entity without a unique ID (for example from YAML) also blocks the name."""
    await setup_integration()
    hass.states.async_set("switch.nowy", "off")
    hass.states.async_set("number.free", "30", {"min": 20, "max": 40, "step": 1})

    result = await _start_subentry(hass, config_entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "Nowy", CONF_OBJECT_ID: "nowy", CONF_TARGET: "number.free"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_OBJECT_ID: "entity_id_in_use"}


@pytest.mark.usefixtures("targets")
async def test_reconfigure_keeps_entity_ids_changed_by_the_user(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
    entity_registry: er.EntityRegistry,
) -> None:
    """Only entities that still have the generated ID follow a new entity name."""
    await setup_integration()
    entity_registry.async_update_entity(
        "sensor.harmonogram_cwu_next_change",
        new_entity_id="sensor.cwu_kolejna_zmiana",
    )
    await hass.async_block_till_done()

    result = await config_entry.start_subentry_reconfigure_flow(hass, "cwu")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "Ciepła woda", CONF_OBJECT_ID: "ciepla_woda", CONF_TARGET: CWU},
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()

    assert entity_registry.async_get("switch.ciepla_woda") is not None
    assert entity_registry.async_get("sensor.cwu_kolejna_zmiana") is not None
    assert entity_registry.async_get("sensor.ciepla_woda_next_change") is None

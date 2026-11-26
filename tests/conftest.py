"""Fixtures for the Temperature Scheduler tests."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from homeassistant.config_entries import ConfigSubentryDataWithId
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.temperature_scheduler.const import (
    CONF_FOLLOW_WAKE_UP,
    CONF_MORNING_END,
    CONF_OBJECT_ID,
    CONF_TARGET,
    CONF_TYPICAL_WAKE_UP,
    DEFAULT_TYPICAL_WAKE_UP,
    DOMAIN,
    SUBENTRY_SCHEDULE,
)

CWU = "number.dhw_target"
FLOOR = "climate.floor_heating"
VENT = "input_number.ventilation"

CWU_SWITCH = "switch.harmonogram_cwu"
CWU_SETPOINT = "sensor.harmonogram_cwu"
CWU_NEXT = "sensor.harmonogram_cwu_next_change"
FLOOR_SWITCH = "switch.harmonogram_podlogowki"
VENT_SWITCH = "switch.harmonogram_rekuperacji"

# Thursday 2026-11-26 14:15 in Warsaw.
THURSDAY_1415 = "2026-11-26T13:15:00+00:00"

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
CWU_PROGRAM: dict[str, list[dict[str, Any]]] = {
    **dict.fromkeys(("mon", "tue", "wed", "thu", "fri"), CWU_WEEKDAY),
    "sat": CWU_WEEKEND,
    "sun": CWU_WEEKEND,
}
FLOOR_PROGRAM: dict[str, list[dict[str, Any]]] = {
    day: [
        {"start": "00:00", "temperature": 19.5},
        {
            "start": "06:00" if day not in ("sat", "sun") else "08:00",
            "temperature": 21.5,
        },
        {"start": "19:00", "temperature": 19.5},
    ]
    for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
}

HUB_OPTIONS = {
    CONF_TYPICAL_WAKE_UP: dict(DEFAULT_TYPICAL_WAKE_UP),
    CONF_MORNING_END: "12:00",
}


def schedule_subentry(
    subentry_id: str, name: str, object_id: str, target: str, follow: bool = True
) -> ConfigSubentryDataWithId:
    """Return the data of a schedule subentry."""
    return ConfigSubentryDataWithId(
        data={
            CONF_NAME: name,
            CONF_OBJECT_ID: object_id,
            CONF_TARGET: target,
            CONF_FOLLOW_WAKE_UP: follow,
        },
        subentry_id=subentry_id,
        subentry_type=SUBENTRY_SCHEDULE,
        title=name,
        unique_id=target,
    )


def stored(
    schedules: dict[str, dict[str, Any]], overrides: dict[str, str] | None = None
) -> dict[str, Any]:
    """Return the content of the storage file."""
    return {
        "version": 1,
        "minor_version": 1,
        "key": DOMAIN,
        "data": {"schedules": schedules, "wake_up_overrides": overrides or {}},
    }


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow loading the custom integration."""


@pytest.fixture
async def warsaw(hass: HomeAssistant) -> None:
    """Use the time zone of the household."""
    await hass.config.async_set_time_zone("Europe/Warsaw")


@pytest.fixture
def number_calls(hass: HomeAssistant) -> list[ServiceCall]:
    """Capture number.set_value calls."""
    return async_mock_service(hass, "number", "set_value")


@pytest.fixture
def climate_calls(hass: HomeAssistant) -> list[ServiceCall]:
    """Capture climate.set_temperature calls."""
    return async_mock_service(hass, "climate", "set_temperature")


@pytest.fixture
async def targets(hass: HomeAssistant, warsaw: None) -> None:
    """Create the three kinds of target entities."""
    hass.states.async_set(
        CWU, "42", {"min": 28, "max": 55, "step": 1, "unit_of_measurement": "°C"}
    )
    hass.states.async_set(
        FLOOR,
        "heat",
        {
            "min_temp": 18,
            "max_temp": 22,
            "target_temp_step": 0.5,
            "temperature": 20,
            "supported_features": 1,
        },
    )
    assert await async_setup_component(
        hass,
        "input_number",
        {
            "input_number": {
                "ventilation": {
                    "min": 7,
                    "max": 35,
                    "step": 0.5,
                    "initial": 20,
                    "unit_of_measurement": "°C",
                }
            }
        },
    )


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return the hub entry with three schedules."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Harmonogramy temperatur",
        options=HUB_OPTIONS,
        subentries_data=[
            schedule_subentry("cwu", "Harmonogram CWU", "harmonogram_cwu", CWU),
            schedule_subentry(
                "floor", "Harmonogram podłogówki", "harmonogram_podlogowki", FLOOR
            ),
            schedule_subentry(
                "vent",
                "Harmonogram rekuperacji",
                "harmonogram_rekuperacji",
                VENT,
                False,
            ),
        ],
    )
    entry.add_to_hass(hass)
    return entry


type SetupIntegration = Callable[[], Coroutine[Any, Any, None]]


@pytest.fixture
def setup_integration(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> SetupIntegration:
    """Return a function that sets up the config entry."""

    async def _setup() -> None:
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()

    return _setup

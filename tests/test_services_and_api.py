"""Tests of the schedule actions, the WebSocket API and diagnostics."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.temperature_scheduler.const import DOMAIN
from custom_components.temperature_scheduler.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import (
    CWU,
    CWU_PROGRAM,
    CWU_SWITCH,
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
async def test_get_schedule(hass: HomeAssistant) -> None:
    response = await hass.services.async_call(
        DOMAIN,
        "get_schedule",
        {"entity_id": CWU_SWITCH},
        blocking=True,
        return_response=True,
    )
    result = response[CWU_SWITCH]
    assert result["program"]["fri"][1] == {"start": "05:00", "temperature": 46.0}
    assert result["enabled"] is True
    assert result["target_entity_id"] == CWU
    assert result["temperature"] == 42
    assert result["next_change"] == "2026-11-26T18:30:00+01:00"
    assert result["next_temperature"] == 46
    assert result["follow_morning_shift"] is True
    assert result["morning_shifts"] == {}


@pytest.mark.usefixtures("loaded")
@pytest.mark.parametrize(
    ("program", "key"),
    [
        pytest.param(
            {**CWU_PROGRAM, "mon": [{"start": "01:00", "temperature": 40}]},
            "program_first_block_not_midnight",
            id="first-block",
        ),
        pytest.param(
            {**CWU_PROGRAM, "mon": [{"start": "00:00", "temperature": 70}]},
            "program_out_of_range",
            id="range",
        ),
    ],
)
async def test_set_schedule_validation(
    hass: HomeAssistant, program: dict[str, Any], key: str
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "set_schedule",
            {"entity_id": CWU_SWITCH, "program": program},
            blocking=True,
        )
    assert err.value.translation_key == key


@pytest.mark.usefixtures("loaded")
async def test_websocket_subscribe_and_update(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator
) -> None:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/subscribe", "entity_id": CWU_SWITCH}
    )
    result = await client.receive_json()
    assert result["success"]
    event = (await client.receive_json())["event"]
    assert event["available"] is True
    assert event["entity_id"] == CWU_SWITCH
    assert event["name"] == "Harmonogram CWU"
    assert event["target"] == {
        "entity_id": CWU,
        "available": True,
        "value": 42.0,
        "min": 28.0,
        "max": 55.0,
        "step": 1.0,
        "unit": "°C",
    }
    assert event["current"] == {
        "temperature": 42.0,
        "since": "2026-11-26T08:30:00+01:00",
    }
    assert event["next"] == {"temperature": 46.0, "at": "2026-11-26T18:30:00+01:00"}
    assert [day["date"] for day in event["upcoming"]][:2] == [
        "2026-11-26",
        "2026-11-27",
    ]
    assert event["follow_morning_shift"] is True
    assert event["morning_shift"] == {
        "morning_end": "12:00",
        "shifts": {},
        "nearest": "2026-11-27",
        "days_ahead": 14,
        "step": 15,
        "max": 360,
    }
    assert {day["shift"] for day in event["upcoming"]} == {None}

    program = {day: [{"start": "00:00", "temperature": 41}] for day in CWU_PROGRAM}
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/update", "entity_id": CWU_SWITCH, "program": program}
    )
    # The subscription sends new snapshots; the update returns one too.
    update = await client.receive_json()
    while update["type"] != "result":
        update = await client.receive_json()
    assert update["success"]
    assert update["result"]["program"]["mon"] == [
        {"start": "00:00", "temperature": 41.0}
    ]


@pytest.mark.usefixtures("loaded")
async def test_websocket_errors(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator
) -> None:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/subscribe", "entity_id": "switch.other"}
    )
    result = await client.receive_json()
    assert not result["success"]
    assert result["error"]["code"] == "not_found"

    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/update",
            "entity_id": "switch.other",
            "program": CWU_PROGRAM,
        }
    )
    assert (await client.receive_json())["error"]["code"] == "not_found"

    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/update",
            "entity_id": CWU_SWITCH,
            "program": {**CWU_PROGRAM, "tue": []},
        }
    )
    error = (await client.receive_json())["error"]
    assert error["code"] == "invalid_program"
    assert error["translation_key"] == "program_empty_day"

    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/morning_shift/preview", "date": "2026-11-27", "minutes": 7}
    )
    assert (await client.receive_json())["error"]["code"] == "invalid_morning_shift"


@pytest.mark.usefixtures("loaded")
async def test_websocket_requires_control_permission(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/update", "entity_id": CWU_SWITCH, "program": CWU_PROGRAM}
    )
    assert (await client.receive_json())["error"]["code"] == "unauthorized"


@pytest.mark.usefixtures("loaded")
async def test_websocket_morning_shift_preview(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator
) -> None:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/morning_shift/preview",
            "date": "2026-11-27",
            "minutes": -90,
        }
    )
    result = (await client.receive_json())["result"]
    assert result["date"] == "2026-11-27"
    assert result["minutes"] == -90
    assert result["saved"] == 0
    assert result["morning_end"] == "12:00"
    by_name = {item["name"]: item for item in result["schedules"]}
    cwu = by_name["Harmonogram CWU"]
    assert cwu["follow_morning_shift"] is True
    assert cwu["unit"] == "°C"
    assert cwu["moves"] == [
        {"temperature": 46.0, "from": "05:00", "to": "03:30"},
        {"temperature": 42.0, "from": "08:30", "to": "07:00"},
    ]
    assert cwu["blocks"][1] == {"start": "03:30", "temperature": 46.0}
    assert by_name["Harmonogram rekuperacji"]["follow_morning_shift"] is False
    assert by_name["Harmonogram rekuperacji"]["moves"] == []


@pytest.mark.usefixtures("loaded")
async def test_websocket_pushes_shifts_and_the_nearest_morning(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
) -> None:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/subscribe", "entity_id": CWU_SWITCH}
    )
    await client.receive_json()
    await client.receive_json()
    await hass.services.async_call(
        DOMAIN,
        "set_morning_shift",
        {"minutes": -90, "date": "2026-11-27"},
        blocking=True,
    )
    event = (await client.receive_json())["event"]
    assert event["morning_shift"]["shifts"] == {"2026-11-27": -90}
    assert event["upcoming"][1]["shift"] == -90
    assert event["upcoming"][1]["blocks"][1] == {"start": "03:30", "temperature": 46.0}

    # Friday after the end of the morning, the nearest morning is Saturday.
    freezer.move_to("2026-11-27T11:00:01+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    events = []
    while len(events) < 10:
        message = await client.receive_json()
        events.append(message["event"])
        if message["event"]["morning_shift"]["nearest"] == "2026-11-28":
            break
    assert events[-1]["morning_shift"]["nearest"] == "2026-11-28"


async def test_websocket_snapshot_after_unload(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    config_entry: MockConfigEntry,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/subscribe", "entity_id": CWU_SWITCH}
    )
    await client.receive_json()
    await client.receive_json()
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/morning_shift/preview", "date": "2026-11-27", "minutes": 0}
    )
    assert (await client.receive_json())["error"]["code"] == "not_found"


@pytest.mark.usefixtures("loaded")
async def test_diagnostics(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    result = await async_get_config_entry_diagnostics(hass, config_entry)
    assert result["options"]["morning_end"] == "12:00"
    assert result["morning_shift"]["shifts"] == {}
    cwu = result["schedules"]["cwu"]
    assert cwu["config"]["target_entity_id"] == CWU
    assert cwu["current"]["temperature"] == 42
    assert cwu["program"]["sat"][1]["start"] == "07:00"

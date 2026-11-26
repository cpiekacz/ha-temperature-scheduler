"""WebSocket commands used by the Lovelace card."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components.websocket_api import async_register_command
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.const import ERR_NOT_FOUND
from homeassistant.components.websocket_api.decorators import (
    async_response,
    websocket_command,
)
from homeassistant.components.websocket_api.messages import event_message
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
import probatio

from .const import DOMAIN, SIGNAL_HUB_UPDATED, schedule_signal
from .model import InvalidProgramError, valid_shift
from .runtime import HubRuntime, ScheduleRuntime

ERR_INVALID_PROGRAM = "invalid_program"
ERR_INVALID_MORNING_SHIFT = "invalid_morning_shift"


@callback
def async_setup_websocket_api(hass: HomeAssistant) -> None:
    """Register the WebSocket commands."""
    async_register_command(hass, ws_subscribe)
    async_register_command(hass, ws_update)
    async_register_command(hass, ws_morning_shift_preview)


def _hub(hass: HomeAssistant, config_entry_id: str | None) -> HubRuntime | None:
    if config_entry_id is None:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        entry = entries[0] if entries else None
    else:
        entry = hass.config_entries.async_get_entry(config_entry_id)
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        return None
    hub: HubRuntime = entry.runtime_data
    return hub


def _locate(hass: HomeAssistant, entity_id: str) -> tuple[str, str] | None:
    """Return the config entry and subentry IDs of a schedule entity."""
    entry = er.async_get(hass).async_get(entity_id)
    if (
        entry is None
        or entry.platform != DOMAIN
        or entry.config_entry_id is None
        or entry.config_subentry_id is None
    ):
        return None
    return entry.config_entry_id, entry.config_subentry_id


def _schedule(
    hass: HomeAssistant, config_entry_id: str, subentry_id: str
) -> ScheduleRuntime | None:
    if (hub := _hub(hass, config_entry_id)) is None:
        return None
    return hub.schedules.get(subentry_id)


@websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/subscribe",
        probatio.Required("entity_id"): cv.entity_id,
    }
)
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send a snapshot of a schedule now and after every change."""
    entity_id = msg["entity_id"]
    if not connection.user.permissions.check_entity(entity_id, POLICY_READ):
        raise Unauthorized(entity_id=entity_id, permission=POLICY_READ)
    if (location := _locate(hass, entity_id)) is None:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "Not a schedule entity")
        return
    config_entry_id, subentry_id = location

    @callback
    def forward() -> None:
        schedule = _schedule(hass, config_entry_id, subentry_id)
        connection.send_message(
            event_message(
                msg["id"],
                schedule.snapshot() if schedule else {"available": False},
            )
        )

    unsubscribers = [
        async_dispatcher_connect(hass, schedule_signal(subentry_id), forward),
        async_dispatcher_connect(hass, SIGNAL_HUB_UPDATED, forward),
    ]

    @callback
    def unsubscribe() -> None:
        for unsubscriber in unsubscribers:
            unsubscriber()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    forward()


@websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/update",
        probatio.Required("entity_id"): cv.entity_id,
        probatio.Required("program"): dict,
    }
)
@async_response
async def ws_update(
    hass: HomeAssistant,
    connection: ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Replace the weekly program of a schedule."""
    entity_id = msg["entity_id"]
    if not connection.user.permissions.check_entity(entity_id, POLICY_CONTROL):
        raise Unauthorized(entity_id=entity_id, permission=POLICY_CONTROL)
    location = _locate(hass, entity_id)
    if location is None or (schedule := _schedule(hass, *location)) is None:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "Not a schedule entity")
        return
    try:
        await schedule.async_set_program(msg["program"])
    except InvalidProgramError as err:
        connection.send_error(
            msg["id"],
            ERR_INVALID_PROGRAM,
            str(err),
            translation_domain=DOMAIN,
            translation_key=f"program_{err.reason}",
            translation_placeholders=err.placeholders,
        )
        return
    connection.send_result(msg["id"], schedule.snapshot())


@websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/morning_shift/preview",
        probatio.Required("date"): cv.date,
        probatio.Required("minutes"): int,
    }
)
@callback
def ws_morning_shift_preview(
    hass: HomeAssistant,
    connection: ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Describe how a morning shift would change every schedule."""
    if (hub := _hub(hass, None)) is None:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "Not loaded")
        return
    minutes: int = msg["minutes"]
    if not valid_shift(minutes):
        connection.send_error(
            msg["id"], ERR_INVALID_MORNING_SHIFT, "Invalid morning shift"
        )
        return
    day: date = msg["date"]
    connection.send_result(msg["id"], hub.preview(day, minutes))

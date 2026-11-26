"""Diagnostics of the Temperature Scheduler integration."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .runtime import SchedulerConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SchedulerConfigEntry
) -> dict[str, Any]:
    """Return the configuration and runtime state of every schedule."""
    hub = entry.runtime_data
    schedules: dict[str, Any] = {}
    for subentry_id, schedule in hub.schedules.items():
        snapshot = schedule.snapshot()
        schedules[subentry_id] = {
            "config": dict(entry.subentries[subentry_id].data),
            "enabled": schedule.enabled,
            "program": schedule.program.as_dict(),
            "last_applied": schedule.last_applied,
            "last_error": schedule.last_error,
            "current": snapshot["current"],
            "next": snapshot["next"],
            "target": snapshot["target"],
        }
    return {
        "options": dict(entry.options),
        "morning_shift": hub.snapshot(),
        "schedules": schedules,
    }

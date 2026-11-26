"""Constants for the Temperature Scheduler integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "temperature_scheduler"
VERSION: Final = "0.2.0"

SUBENTRY_SCHEDULE: Final = "schedule"

CONF_OBJECT_ID: Final = "object_id"
CONF_TARGET: Final = "target_entity_id"
CONF_FOLLOW_MORNING_SHIFT: Final = "follow_morning_shift"
CONF_MORNING_END: Final = "morning_end"

DEFAULT_MORNING_END: Final = "12:00"
DEFAULT_TEMPERATURE: Final = 20.0

SUPPORTED_DOMAINS: Final = ("climate", "number", "input_number")

SHIFT_DAYS_AHEAD: Final = 14
CONFIRM_TIMEOUT: Final = timedelta(seconds=60)
MANUAL_CHANGE_SETTLE: Final = timedelta(seconds=60)
MAX_RETRIES: Final = 2
SAVE_DELAY: Final = 10

ATTR_PROGRAM: Final = "program"
ATTR_TARGET_ENTITY_ID: Final = "target_entity_id"
ATTR_LAST_ERROR: Final = "last_error"
ATTR_MORNING_SHIFT: Final = "morning_shift"
ATTR_DATE: Final = "date"
ATTR_MINUTES: Final = "minutes"

SERVICE_SET_SCHEDULE: Final = "set_schedule"
SERVICE_GET_SCHEDULE: Final = "get_schedule"
SERVICE_SET_MORNING_SHIFT: Final = "set_morning_shift"
SERVICE_CLEAR_MORNING_SHIFT: Final = "clear_morning_shift"

SIGNAL_HUB_UPDATED: Final = f"{DOMAIN}_hub_updated"

SUFFIX_NEXT_CHANGE: Final = "_next_change"

FRONTEND_URL_BASE: Final = f"/{DOMAIN}/frontend"
CARD_FILENAME: Final = "temperature-scheduler-card.js"

# Settings of version 0.1, only read to migrate them.
LEGACY_CONF_FOLLOW_WAKE_UP: Final = "follow_wake_up"
LEGACY_CONF_TYPICAL_WAKE_UP: Final = "typical_wake_up"
LEGACY_DEFAULT_TYPICAL_WAKE_UP: Final[dict[str, str]] = {
    "mon": "06:30",
    "tue": "06:30",
    "wed": "06:30",
    "thu": "06:30",
    "fri": "06:30",
    "sat": "08:30",
    "sun": "08:30",
}
LEGACY_HUB_ENTITY_KEYS: Final = ("wake_up", "wake_up_today", "wake_up_reset")


def schedule_signal(subentry_id: str) -> str:
    """Return the dispatcher signal sent when a schedule changes."""
    return f"{DOMAIN}_schedule_updated_{subentry_id}"

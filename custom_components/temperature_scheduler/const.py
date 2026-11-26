"""Constants for the Temperature Scheduler integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "temperature_scheduler"
VERSION: Final = "0.1.2"

SUBENTRY_SCHEDULE: Final = "schedule"

CONF_OBJECT_ID: Final = "object_id"
CONF_TARGET: Final = "target_entity_id"
CONF_FOLLOW_WAKE_UP: Final = "follow_wake_up"
CONF_TYPICAL_WAKE_UP: Final = "typical_wake_up"
CONF_MORNING_END: Final = "morning_end"

DEFAULT_TYPICAL_WAKE_UP: Final[dict[str, str]] = {
    "mon": "06:30",
    "tue": "06:30",
    "wed": "06:30",
    "thu": "06:30",
    "fri": "06:30",
    "sat": "08:30",
    "sun": "08:30",
}
DEFAULT_MORNING_END: Final = "12:00"
DEFAULT_TEMPERATURE: Final = 20.0

SUPPORTED_DOMAINS: Final = ("climate", "number", "input_number")

WAKE_UP_DAYS_AHEAD: Final = 14
CONFIRM_TIMEOUT: Final = timedelta(seconds=60)
MANUAL_CHANGE_SETTLE: Final = timedelta(seconds=60)
MAX_RETRIES: Final = 2
SAVE_DELAY: Final = 10

ATTR_PROGRAM: Final = "program"
ATTR_TARGET_ENTITY_ID: Final = "target_entity_id"
ATTR_LAST_ERROR: Final = "last_error"
ATTR_DATE: Final = "date"
ATTR_TIME: Final = "time"
ATTR_TYPICAL: Final = "typical"
ATTR_OVERRIDE: Final = "override"
ATTR_SHIFT: Final = "shift_minutes"

SERVICE_SET_SCHEDULE: Final = "set_schedule"
SERVICE_GET_SCHEDULE: Final = "get_schedule"
SERVICE_SET_WAKE_UP: Final = "set_wake_up"
SERVICE_CLEAR_WAKE_UP: Final = "clear_wake_up"

SIGNAL_HUB_UPDATED: Final = f"{DOMAIN}_hub_updated"

SUFFIX_NEXT_CHANGE: Final = "_next_change"
OBJECT_ID_WAKE_UP: Final = "wake_up"
OBJECT_ID_WAKE_UP_TODAY: Final = "wake_up_today"
OBJECT_ID_WAKE_UP_RESET: Final = "wake_up_reset"

FRONTEND_URL_BASE: Final = f"/{DOMAIN}/frontend"
CARD_FILENAME: Final = "temperature-scheduler-card.js"


def schedule_signal(subentry_id: str) -> str:
    """Return the dispatcher signal sent when a schedule changes."""
    return f"{DOMAIN}_schedule_updated_{subentry_id}"

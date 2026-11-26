"""Persistent storage of the weekly programs and morning shifts."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN, SAVE_DELAY

STORAGE_KEY = DOMAIN
STORAGE_VERSION = 1
# 1.2: one-time morning shifts (minutes) replace the wake-up overrides of 1.1.
STORAGE_MINOR_VERSION = 2


@dataclass(slots=True)
class ScheduleData:
    """The stored state of one schedule."""

    enabled: bool = True
    program: dict[str, Any] | None = None
    last_applied: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ScheduleData:
        """Create from the stored dictionary, ignoring malformed parts."""
        program = raw.get("program")
        last_applied = raw.get("last_applied")
        return cls(
            enabled=bool(raw.get("enabled", True)),
            program=program if isinstance(program, dict) else None,
            last_applied=last_applied if isinstance(last_applied, dict) else None,
        )

    def as_dict(self) -> dict[str, Any]:
        """Return the dictionary that is stored."""
        return {
            "enabled": self.enabled,
            "program": self.program,
            "last_applied": self.last_applied,
        }


class SchedulerStore:
    """Wraps the Home Assistant store of the integration."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Create the store."""
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, STORAGE_KEY, minor_version=STORAGE_MINOR_VERSION
        )
        self.schedules: dict[str, ScheduleData] = {}
        self.morning_shifts: dict[str, int] = {}
        # Wake-up times of version 0.1 by date, only read to migrate them.
        self.legacy_wake_up_overrides: dict[str, str] = {}

    async def async_load(self) -> None:
        """Load the stored data. Raises ValueError when it is not readable."""
        raw = await self._store.async_load()
        if raw is None:
            return
        if not isinstance(raw, dict):
            raise ValueError("Unexpected storage format")
        schedules = raw.get("schedules") or {}
        shifts = raw.get("morning_shifts") or {}
        overrides = raw.get("wake_up_overrides") or {}
        if not all(isinstance(item, dict) for item in (schedules, shifts, overrides)):
            raise ValueError("Unexpected storage format")
        self.schedules = {
            str(key): ScheduleData.from_dict(value)
            for key, value in schedules.items()
            if isinstance(value, dict)
        }
        self.morning_shifts = {
            str(key): value
            for key, value in shifts.items()
            if isinstance(value, int) and not isinstance(value, bool)
        }
        self.legacy_wake_up_overrides = {
            str(key): str(value) for key, value in overrides.items()
        }

    def schedule(self, subentry_id: str) -> ScheduleData:
        """Return the data of a schedule, creating it when missing."""
        return self.schedules.setdefault(subentry_id, ScheduleData())

    def prune(self, keep: Iterable[str]) -> bool:
        """Drop the data of schedules that no longer exist."""
        stale = set(self.schedules) - set(keep)
        for subentry_id in stale:
            del self.schedules[subentry_id]
        return bool(stale)

    def _data(self) -> dict[str, Any]:
        return {
            "schedules": {
                key: value.as_dict() for key, value in self.schedules.items()
            },
            "morning_shifts": dict(sorted(self.morning_shifts.items())),
        }

    async def async_save(self) -> None:
        """Save now."""
        await self._store.async_save(self._data())

    @callback
    def async_schedule_save(self) -> None:
        """Save soon, coalescing bursts of changes."""
        self._store.async_delay_save(self._data, SAVE_DELAY)

    async def async_remove(self) -> None:
        """Delete the stored file."""
        await self._store.async_remove()

"""Time entity with the next wake-up; changing it sets a one-time override."""

from __future__ import annotations

from datetime import time
from typing import Any

from homeassistant.components.time import TimeEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    ATTR_DATE,
    ATTR_OVERRIDE,
    ATTR_SHIFT,
    ATTR_TYPICAL,
    DOMAIN,
    OBJECT_ID_WAKE_UP,
)
from .entity import HubEntity
from .model import parse_time
from .runtime import HubRuntime, SchedulerConfigEntry, WakeUpError

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SchedulerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the wake-up time entity."""
    async_add_entities([NextWakeUpTime(entry.runtime_data)])


class NextWakeUpTime(HubEntity, TimeEntity):
    """The next wake-up time; setting it shifts that morning once."""

    def __init__(self, hub: HubRuntime) -> None:
        """Create the wake-up time entity."""
        super().__init__(hub, OBJECT_ID_WAKE_UP, Platform.TIME)

    @property
    def native_value(self) -> time:
        """Return the time of the next wake-up."""
        minutes = parse_time(self.hub.wake_up_info(self.hub.next_wake_up())["time"])
        return time(minutes // 60, minutes % 60)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the date of the next wake-up and whether it is overridden."""
        info = self.hub.wake_up_info(self.hub.next_wake_up())
        return {
            ATTR_DATE: info["date"],
            ATTR_TYPICAL: info["typical"],
            ATTR_OVERRIDE: info["override"],
            ATTR_SHIFT: info["shift"],
        }

    async def async_set_value(self, value: time) -> None:
        """Set a one-time wake-up for the next morning."""
        try:
            await self.hub.async_set_wake_up(parse_time(value))
        except WakeUpError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key=f"wake_up_{err.reason}",
                translation_placeholders=err.placeholders,
            ) from err

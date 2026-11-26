"""Button that restores the typical wake-up time."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import OBJECT_ID_WAKE_UP_RESET
from .entity import HubEntity
from .runtime import HubRuntime, SchedulerConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SchedulerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the reset button."""
    async_add_entities([ResetWakeUpButton(entry.runtime_data)])


class ResetWakeUpButton(HubEntity, ButtonEntity):
    """Removes the next one-time wake-up override."""

    def __init__(self, hub: HubRuntime) -> None:
        """Create the reset button."""
        super().__init__(hub, OBJECT_ID_WAKE_UP_RESET, Platform.BUTTON)

    async def async_press(self) -> None:
        """Restore the typical wake-up time of the next overridden morning."""
        await self.hub.async_clear_wake_up()

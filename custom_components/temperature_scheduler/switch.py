"""Switch that turns a schedule on and off."""

from __future__ import annotations

from typing import Any, cast

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ATTR_LAST_ERROR, ATTR_MORNING_SHIFT, ATTR_TARGET_ENTITY_ID, DOMAIN
from .entity import ScheduleEntity
from .model import InvalidProgramError
from .runtime import SchedulerConfigEntry, ScheduleRuntime

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SchedulerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one switch per schedule."""
    for runtime in entry.runtime_data.schedules.values():
        async_add_entities(
            [ScheduleSwitch(runtime)], config_subentry_id=runtime.subentry_id
        )


class ScheduleSwitch(ScheduleEntity, SwitchEntity):
    """Turns a schedule on and off; off leaves the device as it is."""

    _attr_name = None
    _attr_translation_key = "schedule"
    _unrecorded_attributes = frozenset({ATTR_TARGET_ENTITY_ID})

    def __init__(self, runtime: ScheduleRuntime) -> None:
        """Create the switch of a schedule."""
        super().__init__(runtime, "enabled", Platform.SWITCH)

    async def async_added_to_hass(self) -> None:
        """Tell the runtime which entity ID represents it."""
        await super().async_added_to_hass()
        self.runtime.switch_entity_id = self.entity_id

    @property
    def is_on(self) -> bool:
        """Return whether the schedule controls its target."""
        return self.runtime.enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the target, today's morning shift and the last error."""
        return {
            ATTR_TARGET_ENTITY_ID: self.runtime.target_entity_id,
            ATTR_MORNING_SHIFT: self.runtime.morning_shift,
            ATTR_LAST_ERROR: self.runtime.last_error,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the schedule on; the current block is applied right away."""
        await self.runtime.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the schedule off; the device keeps its last value."""
        await self.runtime.async_set_enabled(False)

    async def async_set_program(self, program: dict[str, Any]) -> None:
        """Handle the set_schedule action."""
        try:
            await self.runtime.async_set_program(program)
        except InvalidProgramError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key=f"program_{err.reason}",
                translation_placeholders=err.placeholders,
            ) from err

    async def async_get_program(self) -> ServiceResponse:
        """Handle the get_schedule action."""
        runtime = self.runtime
        return cast(
            "ServiceResponse",
            {
                "program": runtime.program.as_dict(),
                "enabled": runtime.enabled,
                "target_entity_id": runtime.target_entity_id,
                "temperature": runtime.scheduled_value(),
                "next_change": runtime.next.at.isoformat() if runtime.next else None,
                "next_temperature": runtime.next.temperature if runtime.next else None,
                "follow_morning_shift": runtime.follow_morning_shift,
                "morning_shifts": {
                    day.isoformat(): minutes
                    for day, minutes in runtime.hub.shifts().items()
                },
            },
        )

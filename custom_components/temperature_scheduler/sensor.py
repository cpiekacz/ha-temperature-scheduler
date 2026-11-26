"""Sensors: scheduled setpoint and next change."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SUFFIX_NEXT_CHANGE
from .entity import ScheduleEntity
from .model import step_decimals
from .runtime import SchedulerConfigEntry, ScheduleRuntime

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SchedulerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of every schedule."""
    for runtime in entry.runtime_data.schedules.values():
        async_add_entities(
            [SetpointSensor(runtime), NextChangeSensor(runtime)],
            config_subentry_id=runtime.subentry_id,
        )


class SetpointSensor(ScheduleEntity, SensorEntity):
    """The temperature the program asks for right now."""

    _attr_translation_key = "setpoint"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, runtime: ScheduleRuntime) -> None:
        """Create the setpoint sensor of a schedule."""
        super().__init__(runtime, "setpoint", Platform.SENSOR)

    @property
    def native_value(self) -> float | None:
        """Return the scheduled temperature."""
        return self.runtime.scheduled_value()

    @property
    def native_unit_of_measurement(self) -> str:
        """Return the unit of the target."""
        return self.runtime.unit()

    @property
    def suggested_display_precision(self) -> int:
        """Show as many decimals as the step of the target needs."""
        rng = self.runtime.target_range()
        return step_decimals(rng.step) if rng else 1


class NextChangeSensor(ScheduleEntity, SensorEntity):
    """When the scheduled temperature changes next."""

    _attr_translation_key = "next_change"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, runtime: ScheduleRuntime) -> None:
        """Create the next-change sensor of a schedule."""
        super().__init__(runtime, "next_change", Platform.SENSOR, SUFFIX_NEXT_CHANGE)

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the next change."""
        return self.runtime.next.at if self.runtime.next else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the temperature that applies from the next change."""
        return {
            "temperature": self.runtime.next.temperature if self.runtime.next else None
        }

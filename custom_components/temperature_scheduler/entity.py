"""Base entities of the Temperature Scheduler integration."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_HUB_UPDATED
from .runtime import HubRuntime, ScheduleRuntime


class TemperatureSchedulerEntity(Entity):
    """An entity that refreshes when its runtime sends a dispatcher signal."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, signal: str) -> None:
        """Remember the signal to listen to."""
        self._signal = signal

    async def async_added_to_hass(self) -> None:
        """Subscribe to updates of the runtime."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self._signal, self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


class ScheduleEntity(TemperatureSchedulerEntity):
    """An entity that belongs to one schedule (and its device)."""

    def __init__(
        self,
        runtime: ScheduleRuntime,
        key: str,
        platform_domain: str,
        object_id_suffix: str = "",
    ) -> None:
        """Set up the unique ID, the device and the requested entity ID."""
        super().__init__(runtime.signal)
        self.runtime = runtime
        self._attr_unique_id = f"{runtime.subentry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, runtime.subentry_id)},
            name=runtime.name,
            entry_type=DeviceEntryType.SERVICE,
        )
        # Requested entity ID from the configured name; only used when the entity
        # is registered for the first time, later renames in the UI are kept.
        self.entity_id = f"{platform_domain}.{runtime.object_id}{object_id_suffix}"


class HubEntity(TemperatureSchedulerEntity):
    """An entity of the integration as a whole (the wake-up controls)."""

    def __init__(self, hub: HubRuntime, key: str, platform_domain: str) -> None:
        """Set up the unique ID, translation key and requested entity ID."""
        super().__init__(SIGNAL_HUB_UPDATED)
        self.hub = hub
        self._attr_unique_id = f"{hub.entry.entry_id}_{key}"
        self._attr_translation_key = key
        self.entity_id = f"{platform_domain}.{key}"

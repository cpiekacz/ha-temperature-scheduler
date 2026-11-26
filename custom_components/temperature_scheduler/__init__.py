"""The Temperature Scheduler integration."""

from __future__ import annotations

from pathlib import Path

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CARD_FILENAME, DOMAIN, FRONTEND_URL_BASE, SUBENTRY_SCHEDULE, VERSION
from .runtime import HubRuntime, SchedulerConfigEntry, ScheduleRuntime
from .services import async_setup_services
from .storage import SchedulerStore
from .websocket_api import async_setup_websocket_api

PLATFORMS = [Platform.BUTTON, Platform.SENSOR, Platform.SWITCH, Platform.TIME]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
FRONTEND_URL = f"{FRONTEND_URL_BASE}/{VERSION}"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the card, and register actions and WebSocket commands."""
    if hass.http is not None:
        # Exported by homeassistant.components.http since 2026.11.
        from homeassistant.components.http import (  # type: ignore[attr-defined,unused-ignore]  # noqa: PLC0415
            StaticPathConfig,
        )

        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    FRONTEND_URL, str(Path(__file__).parent / "frontend"), True
                )
            ]
        )
    if "frontend" in hass.config.components:
        from homeassistant.components.frontend import add_extra_js_url  # noqa: PLC0415

        # The version in the path busts browser caches after an update.
        add_extra_js_url(hass, f"{FRONTEND_URL}/{CARD_FILENAME}")
    async_setup_services(hass)
    async_setup_websocket_api(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SchedulerConfigEntry) -> bool:
    """Set up the schedules of the config entry."""
    store = SchedulerStore(hass)
    try:
        await store.async_load()
    except ValueError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="storage_unreadable"
        ) from err
    hub = HubRuntime(hass, entry, store)
    hub.schedules = {
        subentry_id: ScheduleRuntime(hass, hub, subentry)
        for subentry_id, subentry in entry.subentries.items()
        if subentry.subentry_type == SUBENTRY_SCHEDULE
    }
    if store.prune(hub.schedules):
        await store.async_save()
    entry.runtime_data = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await hub.async_start()
    entry.async_on_unload(hub.async_stop)
    # Subentries (schedules) and options change through updates of the entry.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: SchedulerConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SchedulerConfigEntry) -> bool:
    """Unload the schedules."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: SchedulerConfigEntry) -> None:
    """Delete the stored programs together with the config entry."""
    await SchedulerStore(hass).async_remove()

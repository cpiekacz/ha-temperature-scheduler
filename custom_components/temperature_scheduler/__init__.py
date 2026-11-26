"""The Temperature Scheduler integration."""

from __future__ import annotations

from datetime import date
import logging
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .const import (
    CARD_FILENAME,
    CONF_FOLLOW_MORNING_SHIFT,
    DOMAIN,
    FRONTEND_URL_BASE,
    LEGACY_CONF_FOLLOW_WAKE_UP,
    LEGACY_CONF_TYPICAL_WAKE_UP,
    LEGACY_DEFAULT_TYPICAL_WAKE_UP,
    LEGACY_HUB_ENTITY_KEYS,
    SUBENTRY_SCHEDULE,
    VERSION,
)
from .model import WEEKDAYS, parse_time, round_shift
from .runtime import HubRuntime, SchedulerConfigEntry, ScheduleRuntime
from .services import async_setup_services
from .storage import SchedulerStore
from .websocket_api import async_setup_websocket_api

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.SWITCH]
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


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate the config entry from older versions."""
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        await _async_migrate_wake_up(hass, entry)
    return True


def _legacy_typical_wake_up(options: dict[str, Any]) -> tuple[int, ...]:
    raw = options.get(LEGACY_CONF_TYPICAL_WAKE_UP)
    typical = raw if isinstance(raw, dict) else {}
    result: list[int] = []
    for day in WEEKDAYS:
        try:
            result.append(parse_time(typical[day]))
        except (KeyError, ValueError):
            result.append(parse_time(LEGACY_DEFAULT_TYPICAL_WAKE_UP[day]))
    return tuple(result)


async def _async_migrate_wake_up(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Replace the wake-up times of version 0.1 with morning shifts.

    A one-time wake-up time becomes the shift from the typical wake-up time of
    its weekday. Typical wake-up times and the wake-up entities are removed.
    """
    typical = _legacy_typical_wake_up(dict(entry.options))
    store = SchedulerStore(hass)
    try:
        await store.async_load()
    except ValueError:
        pass  # Setting up the entry reports the unreadable storage.
    else:
        if overrides := store.legacy_wake_up_overrides:
            for key, value in overrides.items():
                try:
                    day = date.fromisoformat(key)
                    minutes = parse_time(value)
                except ValueError:
                    continue
                if shift := round_shift(minutes - typical[day.weekday()]):
                    store.morning_shifts[key] = shift
            _LOGGER.info(
                "Converted one-time wake-up times to morning shifts: %s",
                store.morning_shifts,
            )
            store.legacy_wake_up_overrides = {}
            await store.async_save()

    for subentry in list(entry.subentries.values()):
        if LEGACY_CONF_FOLLOW_WAKE_UP not in subentry.data:
            continue
        data = {
            key: value
            for key, value in subentry.data.items()
            if key != LEGACY_CONF_FOLLOW_WAKE_UP
        }
        data[CONF_FOLLOW_MORNING_SHIFT] = bool(
            subentry.data[LEGACY_CONF_FOLLOW_WAKE_UP]
        )
        hass.config_entries.async_update_subentry(entry, subentry, data=data)

    registry = er.async_get(hass)
    legacy = {f"{entry.entry_id}_{key}" for key in LEGACY_HUB_ENTITY_KEYS}
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id in legacy:
            registry.async_remove(entity.entity_id)

    options = {
        key: value
        for key, value in entry.options.items()
        if key != LEGACY_CONF_TYPICAL_WAKE_UP
    }
    hass.config_entries.async_update_entry(entry, options=options, minor_version=2)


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

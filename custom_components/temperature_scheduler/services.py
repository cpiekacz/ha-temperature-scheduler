"""Actions of the Temperature Scheduler integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, service
import probatio

from .const import (
    ATTR_DATE,
    ATTR_MINUTES,
    ATTR_PROGRAM,
    DOMAIN,
    SERVICE_CLEAR_MORNING_SHIFT,
    SERVICE_GET_SCHEDULE,
    SERVICE_SET_MORNING_SHIFT,
    SERVICE_SET_SCHEDULE,
)
from .runtime import HubRuntime, ShiftError

SET_MORNING_SHIFT_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_MINUTES): probatio.Coerce(int),
        probatio.Optional(ATTR_DATE): cv.date,
    }
)
CLEAR_MORNING_SHIFT_SCHEMA = probatio.Schema({probatio.Optional(ATTR_DATE): cv.date})


def loaded_hub(hass: HomeAssistant) -> HubRuntime:
    """Return the runtime of the loaded config entry."""
    if not (entries := hass.config_entries.async_loaded_entries(DOMAIN)):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    hub: HubRuntime = entries[0].runtime_data
    return hub


async def _async_set_morning_shift(call: ServiceCall) -> None:
    hub = loaded_hub(call.hass)
    try:
        await hub.async_set_morning_shift(
            call.data[ATTR_MINUTES], call.data.get(ATTR_DATE)
        )
    except ShiftError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=f"morning_shift_{err.reason}",
            translation_placeholders=err.placeholders,
        ) from err


async def _async_clear_morning_shift(call: ServiceCall) -> None:
    await loaded_hub(call.hass).async_clear_morning_shift(call.data.get(ATTR_DATE))


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions of the integration."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_SCHEDULE,
        entity_domain=Platform.SWITCH,
        schema={probatio.Required(ATTR_PROGRAM): dict},
        func="async_set_program",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_GET_SCHEDULE,
        entity_domain=Platform.SWITCH,
        schema={},
        func="async_get_program",
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_MORNING_SHIFT,
        _async_set_morning_shift,
        schema=SET_MORNING_SHIFT_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CLEAR_MORNING_SHIFT,
        _async_clear_morning_shift,
        schema=CLEAR_MORNING_SHIFT_SCHEMA,
    )

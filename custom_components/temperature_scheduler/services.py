"""Actions of the Temperature Scheduler integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, service
import probatio

from .const import (
    ATTR_DATE,
    ATTR_PROGRAM,
    ATTR_TIME,
    DOMAIN,
    SERVICE_CLEAR_WAKE_UP,
    SERVICE_GET_SCHEDULE,
    SERVICE_SET_SCHEDULE,
    SERVICE_SET_WAKE_UP,
)
from .model import parse_time
from .runtime import HubRuntime, WakeUpError

SET_WAKE_UP_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_TIME): cv.time,
        probatio.Optional(ATTR_DATE): cv.date,
    }
)
CLEAR_WAKE_UP_SCHEMA = probatio.Schema({probatio.Optional(ATTR_DATE): cv.date})


def loaded_hub(hass: HomeAssistant) -> HubRuntime:
    """Return the runtime of the loaded config entry."""
    if not (entries := hass.config_entries.async_loaded_entries(DOMAIN)):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    hub: HubRuntime = entries[0].runtime_data
    return hub


def _wake_up_error(err: WakeUpError) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=f"wake_up_{err.reason}",
        translation_placeholders=err.placeholders,
    )


async def _async_set_wake_up(call: ServiceCall) -> None:
    hub = loaded_hub(call.hass)
    try:
        await hub.async_set_wake_up(
            parse_time(call.data[ATTR_TIME]), call.data.get(ATTR_DATE)
        )
    except WakeUpError as err:
        raise _wake_up_error(err) from err


async def _async_clear_wake_up(call: ServiceCall) -> None:
    await loaded_hub(call.hass).async_clear_wake_up(call.data.get(ATTR_DATE))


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
        DOMAIN, SERVICE_SET_WAKE_UP, _async_set_wake_up, schema=SET_WAKE_UP_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CLEAR_WAKE_UP,
        _async_clear_wake_up,
        schema=CLEAR_WAKE_UP_SCHEMA,
    )

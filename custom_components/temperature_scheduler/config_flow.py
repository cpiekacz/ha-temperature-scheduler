"""Config flow, options flow and schedule subentry flow."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.util import slugify
import probatio

from .const import (
    CONF_FOLLOW_WAKE_UP,
    CONF_MORNING_END,
    CONF_OBJECT_ID,
    CONF_TARGET,
    CONF_TYPICAL_WAKE_UP,
    DEFAULT_MORNING_END,
    DEFAULT_TYPICAL_WAKE_UP,
    DOMAIN,
    SUBENTRY_SCHEDULE,
    SUFFIX_NEXT_CHANGE,
    SUPPORTED_DOMAINS,
)
from .model import WEEKDAYS, format_time, parse_time
from .targets import target_error

OBJECT_ID_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
SCHEDULE_ENTITY_IDS = (
    ("switch", ""),
    ("sensor", ""),
    ("sensor", SUFFIX_NEXT_CHANGE),
)

HUB_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_TYPICAL_WAKE_UP): section(
            probatio.Schema(
                {probatio.Required(day): selector.TimeSelector() for day in WEEKDAYS}
            ),
            {"collapsed": False},
        ),
        probatio.Required(CONF_MORNING_END): selector.TimeSelector(),
    }
)

SCHEDULE_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_NAME): selector.TextSelector(),
        probatio.Optional(CONF_OBJECT_ID): selector.TextSelector(),
        probatio.Required(CONF_TARGET): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=list(SUPPORTED_DOMAINS))
        ),
        probatio.Required(
            CONF_FOLLOW_WAKE_UP, default=True
        ): selector.BooleanSelector(),
    }
)


def _hub_suggestions(options: dict[str, Any]) -> dict[str, Any]:
    typical = options.get(CONF_TYPICAL_WAKE_UP) or DEFAULT_TYPICAL_WAKE_UP
    return {
        CONF_TYPICAL_WAKE_UP: {
            day: f"{typical.get(day, DEFAULT_TYPICAL_WAKE_UP[day])}:00"
            for day in WEEKDAYS
        },
        CONF_MORNING_END: f"{options.get(CONF_MORNING_END, DEFAULT_MORNING_END)}:00",
    }


def _hub_options(user_input: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate the wake-up settings and return them as stored options."""
    try:
        morning_end = parse_time(user_input[CONF_MORNING_END])
        typical = {
            day: parse_time(user_input[CONF_TYPICAL_WAKE_UP][day]) for day in WEEKDAYS
        }
    except (KeyError, ValueError):
        return {}, {"base": "invalid_time"}
    if morning_end == 0:
        return {}, {CONF_MORNING_END: "invalid_morning_end"}
    if any(minute >= morning_end for minute in typical.values()):
        return {}, {"base": "wake_up_after_morning_end"}
    return {
        CONF_TYPICAL_WAKE_UP: {
            day: format_time(minute) for day, minute in typical.items()
        },
        CONF_MORNING_END: format_time(morning_end),
    }, {}


def _entity_ids_in_use(
    hass: HomeAssistant, object_id: str, current: ConfigSubentry | None
) -> bool:
    registry = er.async_get(hass)
    for domain, suffix in SCHEDULE_ENTITY_IDS:
        entity_id = f"{domain}.{object_id}{suffix}"
        entry = registry.async_get(entity_id)
        if entry is not None:
            if current is None or entry.config_subentry_id != current.subentry_id:
                return True
        elif hass.states.get(entity_id) is not None:
            return True
    return False


def _schedule_data(
    hass: HomeAssistant,
    entry: ConfigEntry,
    user_input: dict[str, Any],
    current: ConfigSubentry | None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate the input of the schedule form."""
    errors: dict[str, str] = {}
    name = str(user_input.get(CONF_NAME, "")).strip()
    object_id = str(user_input.get(CONF_OBJECT_ID) or "").strip() or slugify(name)
    target = user_input[CONF_TARGET]
    if not name:
        errors[CONF_NAME] = "invalid_name"
    if not OBJECT_ID_RE.fullmatch(object_id):
        errors[CONF_OBJECT_ID] = "invalid_object_id"
    elif _entity_ids_in_use(hass, object_id, current):
        errors[CONF_OBJECT_ID] = "entity_id_in_use"
    if error := target_error(hass, target):
        errors[CONF_TARGET] = error
    elif any(
        subentry.unique_id == target
        and (current is None or subentry.subentry_id != current.subentry_id)
        for subentry in entry.subentries.values()
    ):
        errors[CONF_TARGET] = "target_in_use"
    data = {
        CONF_NAME: name,
        CONF_OBJECT_ID: object_id,
        CONF_TARGET: target,
        CONF_FOLLOW_WAKE_UP: bool(user_input.get(CONF_FOLLOW_WAKE_UP, True)),
    }
    return data, errors


@callback
def _rename_entities(
    hass: HomeAssistant, subentry: ConfigSubentry, object_id: str
) -> None:
    """Follow a changed entity name, unless the user renamed an entity already."""
    old = subentry.data[CONF_OBJECT_ID]
    if old == object_id:
        return
    registry = er.async_get(hass)
    for domain, suffix in SCHEDULE_ENTITY_IDS:
        old_id, new_id = f"{domain}.{old}{suffix}", f"{domain}.{object_id}{suffix}"
        entry = registry.async_get(old_id)
        if entry is not None and entry.config_subentry_id == subentry.subentry_id:
            registry.async_update_entity(old_id, new_entity_id=new_id)


class TemperatureSchedulerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create the single config entry that holds the schedules."""

    VERSION = 1
    MINOR_VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the typical wake-up times."""
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = _hub_options(user_input)
            if not errors:
                title = (
                    "Harmonogramy temperatur"
                    if self.hass.config.language.startswith("pl")
                    else "Temperature Scheduler"
                )
                return self.async_create_entry(title=title, data={}, options=options)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                HUB_SCHEMA, user_input or _hub_suggestions({})
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return TemperatureSchedulerOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Schedules are added as subentries."""
        return {SUBENTRY_SCHEDULE: ScheduleSubentryFlow}


class TemperatureSchedulerOptionsFlow(OptionsFlow):
    """Change the typical wake-up times (the entry reloads on update)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the wake-up settings."""
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = _hub_options(user_input)
            if not errors:
                return self.async_create_entry(data=options)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                HUB_SCHEMA,
                user_input or _hub_suggestions(dict(self.config_entry.options)),
            ),
            errors=errors,
        )


class ScheduleSubentryFlow(ConfigSubentryFlow):
    """Add or change a schedule."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a schedule."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _schedule_data(
                self.hass, self._get_entry(), user_input, None
            )
            if not errors:
                return self.async_create_entry(
                    title=data[CONF_NAME], data=data, unique_id=data[CONF_TARGET]
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                SCHEDULE_SCHEMA, user_input or {}
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a schedule."""
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _schedule_data(self.hass, entry, user_input, subentry)
            if not errors:
                _rename_entities(self.hass, subentry, data[CONF_OBJECT_ID])
                return self.async_update_and_abort(
                    entry,
                    subentry,
                    title=data[CONF_NAME],
                    data=data,
                    unique_id=data[CONF_TARGET],
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                SCHEDULE_SCHEMA, user_input or dict(subentry.data)
            ),
            errors=errors,
        )

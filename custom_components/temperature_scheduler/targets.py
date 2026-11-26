"""Helpers for the entities a schedule controls (climate, number, input_number)."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from homeassistant.components.climate.const import (
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_TARGET_TEMP_STEP,
    SERVICE_SET_TEMPERATURE,
    ClimateEntityFeature,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, State, split_entity_id

from .const import SUPPORTED_DOMAINS

CLIMATE = "climate"
ATTR_MIN = "min"
ATTR_MAX = "max"
ATTR_STEP = "step"
ATTR_VALUE = "value"
SERVICE_SET_VALUE = "set_value"
TEMPERATURE_UNITS = {unit.value for unit in UnitOfTemperature}


@dataclass(frozen=True, slots=True)
class TargetRange:
    """The temperatures a target entity accepts."""

    minimum: float
    maximum: float
    step: float
    unit: str


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def is_available(state: State | None) -> bool:
    """Return whether the target can be read and written right now."""
    return state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)


def target_range(hass: HomeAssistant, state: State | None) -> TargetRange | None:
    """Read min, max, step and unit from the attributes of a target."""
    if state is None:
        return None
    attributes = state.attributes
    default_unit: str = hass.config.units.temperature_unit
    unit: str
    if split_entity_id(state.entity_id)[0] == CLIMATE:
        minimum = _number(attributes.get(ATTR_MIN_TEMP))
        maximum = _number(attributes.get(ATTR_MAX_TEMP))
        step = _number(attributes.get(ATTR_TARGET_TEMP_STEP)) or (
            0.5 if default_unit == UnitOfTemperature.CELSIUS else 1.0
        )
        unit = default_unit
    else:
        minimum = _number(attributes.get(ATTR_MIN))
        maximum = _number(attributes.get(ATTR_MAX))
        step = _number(attributes.get(ATTR_STEP)) or 1.0
        reported = attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        unit = reported if reported in TEMPERATURE_UNITS else default_unit
    if minimum is None or maximum is None or minimum >= maximum or step <= 0:
        return None
    return TargetRange(minimum, maximum, step, unit)


def target_value(state: State | None) -> float | None:
    """Return the current setpoint of a target."""
    if state is None or not is_available(state):
        return None
    if split_entity_id(state.entity_id)[0] == CLIMATE:
        return _number(state.attributes.get(ATTR_TEMPERATURE))
    return _number(state.state)


def target_error(hass: HomeAssistant, entity_id: str) -> str | None:
    """Return why an entity cannot be a target, or None when it can."""
    domain = split_entity_id(entity_id)[0]
    if domain not in SUPPORTED_DOMAINS:
        return "unsupported_entity"
    if (state := hass.states.get(entity_id)) is None:
        return "entity_not_found"
    if domain == CLIMATE and not (
        int(state.attributes.get(ATTR_SUPPORTED_FEATURES) or 0)
        & ClimateEntityFeature.TARGET_TEMPERATURE
    ):
        return "no_target_temperature"
    if target_range(hass, state) is None:
        return "no_temperature_range"
    return None


def set_value_call(entity_id: str, value: float) -> tuple[str, str, dict[str, Any]]:
    """Return the domain, action and data that set a target to a value."""
    domain = split_entity_id(entity_id)[0]
    if domain == CLIMATE:
        return (
            domain,
            SERVICE_SET_TEMPERATURE,
            {
                ATTR_ENTITY_ID: entity_id,
                ATTR_TEMPERATURE: value,
            },
        )
    return domain, SERVICE_SET_VALUE, {ATTR_ENTITY_ID: entity_id, ATTR_VALUE: value}

"""Stable integration entry point for conservative HA action validation."""
from homeassistant.helpers import entity_registry as er

from .policy import validate_sequence


def validate_hass_sequence(hass, sequence):
    """Inspect the live automation action graph, failing closed when unavailable."""
    registry = er.async_get(hass)

    def resolve_automation(entity_id):
        from homeassistant.components.automation import DATA_COMPONENT

        component = hass.data.get(DATA_COMPONENT)
        entity = component.get_entity(entity_id) if component else None
        return getattr(getattr(entity, "action_script", None), "sequence", None)

    return validate_sequence(sequence, registry.async_get, resolve_automation)

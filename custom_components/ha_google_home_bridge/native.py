"""Capability checks using the same Home Assistant implementation as Google SYNC."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er

from . import DOMAIN
from .actions import validate_hass_sequence
from .policy import supports_target


async def provider_config(hass, provider):
    """Find the running provider configuration without reading secrets."""
    if provider == "link":
        from homeassistant.components.cloud.const import DATA_CLOUD

        cloud = hass.data.get(DATA_CLOUD)
        if cloud and cloud.is_logged_in:
            return await cloud.client.get_google_config()
        return None
    return next(
        (entry.runtime_data for entry in hass.config_entries.async_entries("google_assistant")
         if entry.state is ConfigEntryState.LOADED),
        None,
    )


def capabilities(hass, state, config=None):
    """Return the type and supported traits, or None when HA cannot export this entity."""
    from homeassistant.components.google_assistant.helpers import (
        GoogleEntity, get_google_type, supported_traits_for_state,
    )

    if state is None or not _safe_activation(hass, state):
        return None
    try:
        device_type = get_google_type(state.domain, state.attributes.get("device_class"))
    except KeyError:
        return None
    if config is not None:
        traits = GoogleEntity(hass, config, state).traits()
    else:
        traits = supported_traits_for_state(state)
        if not any(not getattr(trait, "depends_on_entity", False) for trait in traits):
            # A stream, for example, needs the actual entity inspected. This
            # probe never runs commands or builds the public capability data.
            traits = [trait for trait in traits if trait(hass, state, None).supported_by_entity()]
    if not traits:
        return None
    return {
        "type": device_type.rsplit(".", 1)[-1],
        "traits": sorted(trait.name.rsplit(".", 1)[-1] for trait in traits),
        "can_control": state.domain not in {"sensor", "binary_sensor", "event"}
        and any(trait.commands for trait in traits),
    }


def _safe_activation(hass, state):
    """Review native action wrappers before offering a new voice exposure."""
    if state.domain not in {"script", "scene"}:
        return True
    registry = er.async_get(hass)
    entry = registry.async_get(state.entity_id)
    if entry and entry.platform == DOMAIN:
        return True
    if state.domain == "script":
        component = hass.data.get("script")
        entity = component.get_entity(state.entity_id) if component else None
        sequence = getattr(getattr(entity, "script", None), "sequence", None)
        return bool(sequence) and validate_hass_sequence(hass, sequence)
    targets = state.attributes.get("entity_id")
    if not isinstance(targets, (list, tuple)) or not targets:
        return False
    for target in targets:
        if not isinstance(target, str) or not (record := registry.async_get(target)):
            return False
        domain = record.entity_id.partition(".")[0]
        if domain not in {"light", "switch", "fan", "input_boolean", "input_number"} or not supports_target(domain, record.platform):
            return False
    return True

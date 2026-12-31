"""Inspect HA actions through the same policy at save and execution."""
import json

from homeassistant.const import CONF_DEVICE_ID
from homeassistant.helpers import entity_registry as er

from .policy import SAFE_SERVICES, sequence_issue, supports_target


def automation_sequence(hass, entity_id):
    from homeassistant.components.automation import DATA_COMPONENT

    component = hass.data.get(DATA_COMPONENT)
    entity = component.get_entity(entity_id) if component else None
    return getattr(getattr(entity, "action_script", None), "sequence", None)


def hass_sequence_issue(hass, sequence):
    return sequence_issue(sequence, er.async_get(hass).async_get, lambda entity: automation_sequence(hass, entity))


def validate_hass_sequence(hass, sequence):
    return hass_sequence_issue(hass, sequence) is None


def import_automation_actions(hass, entity_id):
    """Make an editable copy. Suggest an explicit entity only for unambiguous targets."""
    sequence = automation_sequence(hass, entity_id)
    if not isinstance(sequence, list) or not sequence:
        return None
    registry = er.async_get(hass)

    def suggest(actions):
        for step in actions:
            if not isinstance(step, dict):
                continue
            for branch in ("then", "else"):
                if isinstance(step.get(branch), list):
                    suggest(step[branch])
            target = step.get("target")
            service = step.get("action", step.get("service"))
            if not isinstance(target, dict) or set(target) != {CONF_DEVICE_ID} or not isinstance(service, str):
                continue
            domain, _, action = service.partition(".")
            device_id = target[CONF_DEVICE_ID]
            if isinstance(device_id, list) and len(device_id) == 1:
                device_id = device_id[0]
            if not isinstance(device_id, str) or action not in SAFE_SERVICES.get(domain, ()):
                continue
            candidates = [
                item.entity_id for item in er.async_entries_for_device(registry, device_id)
                if item.domain == domain and not item.disabled_by
            ]
            if len(candidates) == 1 and supports_target(domain, registry.async_get(candidates[0]).platform):
                step["target"] = {"entity_id": candidates[0]}

    try:
        # A UI action editor can only review serializable action data.
        copied = json.loads(json.dumps(sequence))
    except (TypeError, ValueError):
        return None
    suggest(copied)
    return copied

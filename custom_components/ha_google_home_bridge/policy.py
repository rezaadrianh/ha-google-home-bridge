"""Conservative validation for remotely callable action mappings."""

from math import isfinite

SAFE_SERVICES = {
    "button": {"press"},
    "light": {"turn_on", "turn_off"},
    "switch": {"turn_on", "turn_off"},
    "fan": {"turn_on", "turn_off", "set_percentage"},
    "input_boolean": {"turn_on", "turn_off"},
    "input_number": {"set_value"},
}

# Explicitly reviewed platforms. Helpers have no arbitrary action implementation.
SAFE_PLATFORMS = {"input_boolean", "input_number", "hue", "zha", "zwave_js", "esphome"}
EXTRA_PLATFORMS_BY_DOMAIN = {"light": {"tuya"}}


def supports_target(domain, platform):
    """Check whether a native platform is approved for this action domain."""
    if domain == "button":
        return platform == "wake_on_lan"
    return platform in SAFE_PLATFORMS or platform in EXTRA_PLATFORMS_BY_DOMAIN.get(domain, ())


def validate_sequence(sequence, lookup, resolve_automation=None):
    """Reject opaque services, templates, dynamic targets and indirect calls."""
    return sequence_issue(sequence, lookup, resolve_automation) is None


def sequence_issue(sequence, lookup, resolve_automation=None):
    """Return a translation code and the first invalid action's one-based path."""
    return _validate(sequence, lookup, (), [0, 0.0], resolve_automation)


def _validate(sequence, lookup, path, budget, resolve_automation):
    depth = len(path) // 2
    if not isinstance(sequence, list) or depth > 3:
        return ("action_structure", path)
    for index, step in enumerate(sequence, 1):
        location = (*path, index)
        budget[0] += 1
        if budget[0] > 24 or not isinstance(step, dict):
            return ("action_structure", location)
        if type(step.get("enabled", True)) is not bool:
            return ("action_structure", location)
        fields = step.keys() - {"alias", "enabled"}
        if fields == {"delay"}:
            delay = step["delay"]
            if isinstance(delay, dict) and set(delay) == {"seconds"}:
                delay = delay["seconds"]
            if type(delay) not in (int, float) or not isfinite(delay) or not 0 <= delay <= 5:
                return ("action_delay", location)
            budget[1] += delay
            if budget[1] > 10:
                return ("action_delay", location)
            continue
        if "if" in fields and fields <= {"if", "then", "else"} and "then" in fields:
            conditions = step["if"]
            if isinstance(conditions, dict):
                conditions = [conditions]
            if not isinstance(conditions, list) or not conditions or len(conditions) > 8:
                return ("action_structure", location)
            if not all(_safe_condition(item) for item in conditions):
                return ("action_structure", location)
            for branch in ("then", "else"):
                if issue := _validate(step.get(branch, []), lookup, (*location, branch), budget, resolve_automation):
                    return issue
            continue
        if not fields <= {"action", "service", "target", "data"}:
            return ("action_structure", location)
        service = step.get("action", step.get("service", ""))
        if not isinstance(service, str) or "." not in service or {"action", "service"} <= fields:
            return ("action_service", location)
        domain, action = service.split(".", 1)
        automation = domain == "automation" and action == "trigger" and resolve_automation is not None
        if not automation and action not in SAFE_SERVICES.get(domain, ()):
            return ("action_service", location)
        target = step.get("target", {})
        if not isinstance(target, dict) or set(target) != {"entity_id"}:
            return ("action_target", location)
        ids = target["entity_id"]
        if isinstance(ids, str):
            ids = [ids]
        if not isinstance(ids, list) or not ids:
            return ("action_target", location)
        if automation:
            if len(ids) != 1 or step.get("data") != {"skip_condition": False}:
                return ("action_conditions", location)
            entity_id = ids[0]
            if not isinstance(entity_id, str) or not entity_id.startswith("automation."):
                return ("action_target", location)
            nested = resolve_automation(entity_id)
            if issue := _validate(nested, lookup, (*location, entity_id), budget, None):
                return issue
            continue
        for entity_id in ids:
            if not isinstance(entity_id, str) or not entity_id.startswith(domain + "."):
                return ("action_target", location)
            entry = lookup(entity_id)
            if entry is None or getattr(entry, "disabled_by", None) or not supports_target(domain, entry.platform):
                return ("action_platform", location)
        data = step.get("data", {})
        if not isinstance(data, dict):
            return ("action_data", location)
        for key, value in data.items():
            if key == "rgb_color":
                if not isinstance(value, (list, tuple)) or len(value) != 3 or any(
                    type(channel) is not int or not 0 <= channel <= 255 for channel in value
                ):
                    return ("action_data", location)
            elif key not in {"brightness", "percentage", "value", "color_temp_kelvin"} or type(value) not in (int, float) or not isfinite(value):
                return ("action_data", location)
            elif (
                (key == "brightness" and not 0 <= value <= 255)
                or (key == "percentage" and not 0 <= value <= 100)
                or (key == "color_temp_kelvin" and (service != "light.turn_on" or type(value) is not int or not 1000 <= value <= 40000))
            ):
                return ("action_data", location)
    return None


def _safe_condition(condition):
    if not isinstance(condition, dict) or condition.keys() - {"condition", "entity_id", "state"}:
        return False
    if condition.get("condition") != "state":
        return False
    entity = condition.get("entity_id")
    state = condition.get("state")
    return (
        isinstance(entity, str) and "." in entity and all(char.isalnum() or char in "_." for char in entity)
        and isinstance(state, str) and len(state) <= 64 and "{" not in state
    )

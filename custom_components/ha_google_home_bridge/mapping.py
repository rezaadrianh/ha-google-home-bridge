"""Typed advanced mapping configuration, independent of HA imports."""
import json
import math
import re

ACTIONS = {
    "cover": {"open_cover": {}, "close_cover": {}, "stop_cover": {}, "set_cover_position": {"position": "percent"}},
    "climate": {"set_hvac_mode": {"hvac_mode": "option"}, "set_temperature": {
        "temperature": "number", "target_temp_low": "number", "target_temp_high": "number", "hvac_mode": "option"}},
    "humidifier": {"turn_on": {}, "turn_off": {}, "set_humidity": {"humidity": "percent"}, "set_mode": {"mode": "option"}},
    "select": {"select_option": {"option": "option"}},
    "media_player": {"turn_on": {}, "turn_off": {}, "volume_set": {"volume_level": "ratio"},
        "volume_mute": {"is_volume_muted": "boolean"}, "media_play": {}, "media_pause": {}, "select_source": {"source": "option"}},
    "vacuum": {"start": {}, "stop": {}, "pause": {}, "return_to_base": {}, "locate": {}},
}

FEEDBACK = {
    "cover": {"state", "current_position"},
    "climate": {"state", "current_temperature", "temperature", "target_temp_low", "target_temp_high"},
    "humidifier": {"state", "humidity", "current_humidity", "mode"},
    "select": {"state"},
    "media_player": {"state", "source", "volume_level", "is_volume_muted"},
    "vacuum": {"state"},
}

ENTITY_ID = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
ATTRIBUTE = re.compile(r"[a-z0-9_]+")


def _finite_number(value):
    """Accept numeric state strings while rejecting booleans and nulls."""
    if type(value) not in (int, float, str):
        raise ValueError("Expected numeric feedback")
    try:
        number = float(value)
    except (ValueError, OverflowError) as err:
        raise ValueError("Expected finite numeric feedback") from err
    if not math.isfinite(number):
        raise ValueError("Expected finite numeric feedback")
    return number


def _parse(text):
    if not text:
        return {}
    if not isinstance(text, str) or len(text) > 8192:
        raise ValueError("Mapping must be a JSON object under 8192 characters")
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("Mapping must be a JSON object")
    return value


def parse(profile, command_text, feedback_text):
    """Resolve explicit command targets and independent state/attribute sources."""
    commands, feedback = _parse(command_text), _parse(feedback_text)
    if commands.keys() - ACTIONS[profile].keys() or feedback.keys() - FEEDBACK[profile]:
        raise ValueError("The selected profile does not support the mapped field")
    for command, target in commands.items():
        if not isinstance(target, str) or not ENTITY_ID.fullmatch(target) or not target.startswith(profile + "."):
            raise ValueError(f"Invalid target for {command}")
    for field, binding in feedback.items():
        if isinstance(binding, str):
            binding = {"source": binding}
        if not isinstance(binding, dict) or binding.keys() - {"source", "scale", "offset", "map"}:
            raise ValueError(f"Invalid feedback for {field}")
        source = binding.get("source")
        if not isinstance(source, str):
            raise ValueError(f"Invalid feedback source for {field}")
        entity_id, sep, attribute = source.partition(":")
        if not ENTITY_ID.fullmatch(entity_id) or (sep and not ATTRIBUTE.fullmatch(attribute)):
            raise ValueError(f"Invalid feedback for {field}")
        result = {"entity_id": entity_id, "attribute": attribute or None}
        for key in ("scale", "offset"):
            if key in binding:
                value = binding[key]
                if type(value) not in (int, float):
                    raise ValueError(f"Invalid numeric transform for {field}")
                result[key] = _finite_number(value)
        if "map" in binding:
            options = binding["map"]
            if not isinstance(options, dict) or not options or len(options) > 24:
                raise ValueError(f"Invalid value map for {field}")
            result["map"] = options
            for option in options:
                transform_feedback(field, result, option)
        feedback[field] = result
    return commands, feedback


def valid_arguments(profile, action, data):
    """Check that a projected adapter can only forward typed native parameters."""
    contract = ACTIONS[profile].get(action)
    if contract is None or data.keys() - contract.keys():
        return False
    if action != "set_temperature" and data.keys() != contract.keys():
        return False
    if action == "set_temperature" and (("target_temp_low" in data) != ("target_temp_high" in data) or not data):
        return False
    for key, value in data.items():
        kind = contract[key]
        if kind == "boolean":
            if type(value) is not bool:
                return False
        elif kind == "option":
            if not isinstance(value, str) or not value or len(value) > 128:
                return False
        else:
            if type(value) not in (int, float):
                return False
            try:
                number = _finite_number(value)
            except ValueError:
                return False
            if (kind == "percent" and not 0 <= number <= 100) or (kind == "ratio" and not 0 <= number <= 1):
                return False
    return True


def feedback_value(field, value):
    """Keep text selectors, numeric values and binary values distinct."""
    if field in {"state", "source", "mode"}:
        if not isinstance(value, str) or value in {"unknown", "unavailable", ""}:
            raise ValueError("Invalid textual feedback")
        return value
    if field == "is_volume_muted":
        if type(value) is bool:
            return value
        if value in ("on", "off"):
            return value == "on"
        raise ValueError("Expected binary feedback")
    number = _finite_number(value)
    if field in {"humidity", "current_humidity", "current_position"} and not 0 <= number <= 100:
        raise ValueError("Expected a percentage")
    if field == "volume_level" and not 0 <= number <= 1:
        raise ValueError("Expected volume from 0 to 1")
    return number


def transform_feedback(field, binding, value):
    """Transform explicit feedback before validating its capability range."""
    if "map" in binding:
        if str(value) not in binding["map"]:
            raise ValueError("Unmapped feedback")
        value = binding["map"][str(value)]
    if "scale" in binding or "offset" in binding:
        value = _finite_number(value) * binding.get("scale", 1) + binding.get("offset", 0)
    return feedback_value(field, value)

"""Export capability counts without entity names, credentials or action data."""
from collections import Counter

from .devices import definitions


async def async_get_config_entry_diagnostics(hass, entry):
    devices = definitions(entry).values()
    profiles = Counter(device["profile"] for device in devices)
    return {
        "definition_count": sum(profiles.values()),
        "profiles": dict(profiles),
        "commands_enabled": sum(device["enabled"] for device in devices),
        "independent_command_maps": sum(bool(device.get("command_targets")) for device in devices),
        "independent_feedback_maps": sum(bool(device.get("feedback")) for device in devices),
        "manual_component_loaded": "google_assistant" in hass.config.components,
        "link_component_loaded": "cloud" in hass.config.components,
    }

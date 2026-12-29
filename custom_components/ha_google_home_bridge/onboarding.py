"""Track verified onboarding steps for one registered test switch."""

from hashlib import sha256
import json

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import DOMAIN

FINISH = ("discovery", "control", "feedback")
LOCAL_STEPS = ("device", "test", "exposure")
STEPS = {
    "manual": (*LOCAL_STEPS, "connection", *FINISH),
    "link_new": (*LOCAL_STEPS, "connection", *FINISH),
    "link_existing": (*LOCAL_STEPS, *FINISH),
}
CONFIRM_STEPS = {"connection", *FINISH}
TEST_COMMANDS = {"turn_on": STATE_ON, "turn_off": STATE_OFF}


def current_entry(hass):
    """Return the bridge's single config entry."""
    return next(iter(hass.config_entries.async_entries(DOMAIN)), None)


def test_switch(hass, entry, key):
    """Return the selected enabled switch with authoritative, available feedback."""
    device = entry.options.get("devices", {}).get(key) if entry else None
    if (
        not device or not device["enabled"] or device.get("optimistic")
        or device["profile"] not in {"switch", "outlet"}
        or entry.state is not ConfigEntryState.LOADED
    ):
        return None
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("switch", DOMAIN, key)
    registered = registry.async_get(entity_id) if entity_id else None
    if not registered or registered.config_entry_id != entry.entry_id:
        return None
    state = hass.states.get(entity_id) if entity_id else None
    if not state or state.state not in {STATE_ON, STATE_OFF}:
        return None
    return state


def test_signature(entry, key, entity_id):
    """Bind test observations to the saved definition and its exact exported ID."""
    definition = entry.options.get("devices", {}).get(key)
    return sha256(json.dumps([entry.entry_id, key, entity_id, definition], sort_keys=True).encode()).hexdigest()


async def provider_status(hass, provider, entity_id=None):
    """Return observable readiness and exposure from the native provider."""
    if provider == "link":
        from homeassistant.components.cloud.const import DATA_CLOUD

        cloud = hass.data.get(DATA_CLOUD)
        if not cloud or not cloud.is_logged_in:
            return {}
        try:
            config = await cloud.client.get_google_config()
            editable = cloud.client.google_user_config["filter"].empty_filter
            enabled = config.enabled
            return {
                "enabled": enabled,
                "linked": enabled and config.has_registered_user_agent,
                "editable": enabled and editable,
                "exposed": bool(enabled and entity_id and config.should_expose(entity_id)),
            }
        except HomeAssistantError:
            return {}

    for entry in hass.config_entries.async_entries("google_assistant"):
        if entry.state is ConfigEntryState.LOADED:
            config = entry.runtime_data
            return {
                "enabled": config.enabled,
                "linked": bool(config.enabled and config.async_get_agent_users()),
                "exposed": bool(config.enabled and entity_id and config.should_expose(entity_id)),
            }
    return {}


def load_draft(saved):
    """Keep the RC1 provider preference without treating its checkboxes as evidence."""
    if saved and saved.get("route") in STEPS:
        return saved
    return {"provider": (saved or {}).get("provider", "manual"), "route": None, "completed": []}


def blocker(step, device, tested, provider):
    """Explain the first incomplete local prerequisite for a checkpoint."""
    if step is None:
        return None
    if step in {"device", "test", "exposure", "connection", *FINISH} and not device:
        return "Select an enabled, available bridge switch or outlet with real state feedback."
    if step in {"test", "exposure", "connection", *FINISH} and set(tested) != TEST_COMMANDS.keys():
        return "Use the test buttons and observe both ON and OFF transitions on the selected proxy."
    if step in {"exposure", "connection", *FINISH} and not provider.get("exposed"):
        return "Expose the selected proxy through the active provider, then refresh."
    if step in {"connection", *FINISH} and not provider.get("linked"):
        return "Complete Google account linking and initial sync, then refresh."
    return None

"""Track onboarding evidence for the exact Home Assistant entity exported to Google."""

from hashlib import sha256
import json

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.exceptions import HomeAssistantError

from . import DOMAIN
from .devices import definitions, exported_entity
from .native import capabilities, provider_config

FINISH = ("discovery", "control", "feedback")
LOCAL_STEPS = ("device", "test", "exposure")
STEPS = {
    "manual": (*LOCAL_STEPS, "connection", *FINISH),
    "manual_existing": (*LOCAL_STEPS, *FINISH),
    "link_new": (*LOCAL_STEPS, "connection", *FINISH),
    "link_existing": (*LOCAL_STEPS, *FINISH),
}
CONFIRM_STEPS = {"connection", *FINISH}
TEST_COMMANDS = {"turn_on": STATE_ON, "turn_off": STATE_OFF}
POWER_DOMAINS = {"light", "switch", "input_boolean", "fan", "humidifier"}


def current_entry(hass):
    """Return the bridge's single config entry."""
    return next(iter(hass.config_entries.async_entries(DOMAIN)), None)


def test_target(hass, entry, key, config=None):
    """Return an available entity and the local test required for onboarding."""
    device = definitions(entry).get(key) if entry else None
    if (
        not device or entry.state is not ConfigEntryState.LOADED
        or (not device["enabled"] and device["profile"] not in {"sensor", "binary_sensor"})
    ):
        return None
    registered = exported_entity(hass, entry, key, device)
    if not registered or registered.disabled_by:
        return None
    state = hass.states.get(registered.entity_id)
    if not state or state.state in {"unknown", "unavailable"}:
        return None
    support = capabilities(hass, state, config)
    if support is None:
        return None
    if device.get("optimistic") or device["profile"] in {"momentary", "scene"} or support["type"] == "SCENE":
        return state, "trigger"
    if state.domain in POWER_DOMAINS and "OnOff" in support["traits"]:
        return state, "power"
    return state, "command" if support["can_control"] else "state"


def test_signature(entry, key, entity_id):
    """Bind observations to the saved definition and its exact exported ID."""
    definition = dict(definitions(entry).get(key, {}))
    return sha256(json.dumps([entry.entry_id, key, entity_id, definition], sort_keys=True).encode()).hexdigest()


async def provider_status(hass, provider, entity_id=None, *, config=None):
    """Return observable readiness and exposure from the native provider."""
    try:
        config = config if config is not None else await provider_config(hass, provider)
        if not config:
            return {}
        if provider == "link":
            from homeassistant.components.cloud.const import DATA_CLOUD

            cloud = hass.data[DATA_CLOUD]
            linked = config.has_registered_user_agent
            editable = cloud.client.google_user_config["filter"].empty_filter
        else:
            linked = bool(config.async_get_agent_users())
            editable = True
        return {
            "enabled": config.enabled, "linked": config.enabled and linked,
            "editable": config.enabled and editable,
            "exposed": bool(config.enabled and entity_id and config.should_expose(entity_id)),
        }
    except HomeAssistantError:
        return {}


def load_draft(saved):
    """Keep the older provider preference without treating its checkboxes as evidence."""
    if saved and saved.get("route") in STEPS:
        return saved
    saved = saved or {}
    return {
        "provider": saved.get("provider", "manual"), "route": None, "completed": [],
        **{field: saved[field] for field in ("history", "manual_setup", "pending_exposure") if field in saved},
    }


def steps_for(route, kind):
    """Only require Google checks that apply to this device."""
    skipped = "control" if kind == "state" else "feedback" if kind == "trigger" else None
    return tuple(step for step in STEPS.get(route, ()) if step != skipped)


def blocker(step, target, tested, provider, manual_test=False):
    """Explain the first incomplete prerequisite for a checkpoint."""
    if step is None:
        return None
    if not target:
        return "Select a compatible, available device."
    if step in {"test", "exposure", "connection", *FINISH}:
        if target[1] == "power" and set(tested) != TEST_COMMANDS.keys():
            return "Verify both ON and OFF in Home Assistant."
        if target[1] != "power" and not manual_test:
            return "Confirm the local test before continuing."
    if step in {"exposure", "connection", *FINISH} and not provider.get("exposed"):
        return "Expose this device through the selected connection."
    if step in {"connection", *FINISH} and not provider.get("linked"):
        return "Link Home Assistant in Google Home, then check again."
    return None

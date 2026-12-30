"""Admin panel and persisted onboarding checkpoints."""
from asyncio import Lock, get_running_loop, wait_for
import json
from pathlib import Path
from uuid import uuid4

import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import KEY_HASS, KEY_HASS_USER, HomeAssistantView, StaticPathConfig, require_admin
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store

from . import DOMAIN
from .actions import validate_hass_sequence
from .manual_config import ManualConfigError, apply as apply_manual, prepare as prepare_manual
from .policy import supports_target
from .onboarding import (
    CONFIRM_STEPS, STEPS, TEST_COMMANDS, blocker, current_entry,
    load_draft, provider_status, test_signature, test_switch,
)

URL = "/ha_google_home_bridge_assets/panel.js"
PANEL = "ha-google-home-bridge"
LOCK = DOMAIN + ".onboarding_lock"
TEST_SOURCE_DOMAINS = {"light", "switch", "input_boolean"}


async def async_register(hass):
    if DOMAIN in hass.data:
        return
    hass.data[DOMAIN] = Store(hass, 1, DOMAIN + ".onboarding")
    hass.data[LOCK] = Lock()
    websocket_api.async_register_command(hass, status)
    websocket_api.async_register_command(hass, save)
    websocket_api.async_register_command(hass, bulk)
    websocket_api.async_register_command(hass, test_device)
    websocket_api.async_register_command(hass, create_test_switch)
    websocket_api.async_register_command(hass, request_sync)
    hass.http.register_view(ManualExposureView())
    await hass.http.async_register_static_paths([
        StaticPathConfig(URL, str(Path(__file__).with_name("panel.js")), False),
    ])


async def async_show(hass):
    await panel_custom.async_register_panel(
        hass, webcomponent_name="ha-google-home-bridge", frontend_url_path=PANEL,
        sidebar_title="Google Home Bridge", sidebar_icon="mdi:google-home",
        module_url=URL, require_admin=True,
    )


def hide(hass):
    frontend.async_remove_panel(hass, PANEL)


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/status"})
@websocket_api.require_admin
@websocket_api.async_response
async def status(hass, connection, msg):
    entry = current_entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Set up the integration first.")
        return
    registry = er.async_get(hass)
    projections = {
        entity.unique_id: entity.entity_id
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    devices = [
        {"key": key, "name": device["name"], "profile": device["profile"], "enabled": device["enabled"],
         "entity_id": projections.get(key)}
        for key, device in entry.options.get("devices", {}).items()
    ]
    async with hass.data[LOCK]:
        draft = load_draft(await hass.data[DOMAIN].async_load())
        progress = await _progress(hass, entry, draft)
    connection.send_result(msg["id"], {
        "entry_id": entry.entry_id, "devices": devices,
        "test_sources": [
            {"entity_id": state.entity_id, "name": state.name}
            for state in hass.states.async_all()
            if _test_source(registry, state)
        ],
        "areas": [{"id": area.id, "name": area.name} for area in ar.async_get(hass).async_list_areas()],
        "manual_available": "google_assistant" in hass.config.components,
        "manual_sync_available": hass.services.has_service("google_assistant", "request_sync"),
        "link_available": "cloud" in hass.config.components,
        "draft": progress,
    })


async def _progress(hass, entry, draft):
    """Only show checkpoints that still match the target and native state."""
    key = draft.get("key")
    selected = test_switch(hass, entry, key)
    provider = await provider_status(hass, draft["provider"], selected.entity_id if selected else None)
    tested = []
    if selected and draft.get("signature") == test_signature(entry, key, selected.entity_id):
        tested = draft.get("tested", [])
    steps = STEPS.get(draft["route"], ())
    completed = []
    for step, saved in zip(steps, draft["completed"]):
        if step != saved or blocker(step, selected, tested, provider):
            break
        completed.append(step)
    next_step = steps[len(completed)] if len(completed) < len(steps) else None
    return {
        "provider": draft["provider"], "route": draft["route"], "key": key,
        "steps": steps, "completed": completed, "next_step": next_step,
        "tested": tested, "blocker": blocker(next_step, selected, tested, provider),
        "link_editable": bool(provider.get("editable")),
        "linked": bool(provider.get("linked")),
        "selected_exposed": bool(provider.get("exposed")),
    }


def _apply_manual_configuration(config_dir, entity_id, project, key):
    """Use the native YAML loader and validate the exact Google configuration."""
    from homeassistant.components.google_assistant import CONFIG_SCHEMA
    from homeassistant.util.yaml import Secrets, load_yaml_dict

    secrets = Secrets(config_dir)

    def loader(path):
        return load_yaml_dict(path, secrets)

    edit = prepare_manual(config_dir, loader, entity_id, project=project, key=key)
    backup = apply_manual(config_dir, edit, loader, CONFIG_SCHEMA)
    return {"backup": backup, "created": bool(edit.credential)}


class ManualExposureView(HomeAssistantView):
    """Explicitly authorized native YAML changes for the selected tested proxy."""

    url = "/api/ha_google_home_bridge/manual_exposure"
    name = "api:ha_google_home_bridge:manual_exposure"

    @require_admin
    async def post(self, request):
        """Apply one exposure change, using the HTTP body for any new key."""
        data = bytearray()
        async for chunk in request.content.iter_chunked(8192):
            data.extend(chunk)
            if len(data) > 16384:
                return self.json_message("The service account JSON file is too large.", 400)
        try:
            payload = json.loads(data)
        except (ValueError, UnicodeError):
            return self.json_message("The request or JSON key is invalid.", 400)
        if (
            not isinstance(payload, dict) or payload.get("confirm") is not True
            or payload.keys() - {"confirm", "project", "key"}
        ):
            return self.json_message("Review and confirm the configuration change first.", 400)
        if payload.get("key") is not None and not request.secure:
            return self.json_message("Open Home Assistant over HTTPS to upload a Google service account key.", 400)
        hass = request.app[KEY_HASS]
        async with hass.data[LOCK]:
            entry = current_entry(hass)
            draft = load_draft(await hass.data[DOMAIN].async_load())
            if not entry or draft["provider"] != "manual":
                return self.json_message("Select the manual Google Home route first.", 400)
            progress = await _progress(hass, entry, draft)
            switch = test_switch(hass, entry, draft.get("key"))
            if progress["next_step"] != "exposure" or switch is None:
                return self.json_message("Finish ON and OFF testing for the selected switch first.", 400)
            if progress["selected_exposed"]:
                return self.json({"exposed": True, "restart_needed": False})
            try:
                result = await hass.async_add_executor_job(
                    _apply_manual_configuration, Path(hass.config.config_dir).resolve(),
                    switch.entity_id, payload.get("project"), payload.get("key"),
                )
            except ManualConfigError as err:
                return self.json_message(str(err), 400)
            except Exception:
                # Do not echo YAML, file contents, or native schema exceptions containing secrets.
                return self.json_message("Native configuration validation failed. No change was applied.", 400)
            if not result["created"] and hass.services.has_service("google_assistant", "reload"):
                try:
                    await hass.services.async_call(
                        "google_assistant", "reload", {},
                        blocking=True, context=Context(user_id=request[KEY_HASS_USER].id),
                    )
                except HomeAssistantError:
                    pass
            native = await provider_status(hass, "manual", switch.entity_id)
            return self.json({
                "exposed": bool(native.get("exposed")), "restart_needed": not native.get("exposed"),
                "backup": result["backup"],
            })


@websocket_api.websocket_command({
    vol.Required("type"): DOMAIN + "/save_onboarding",
    vol.Required("action"): vol.In(("start", "select", "advance", "back")),
    vol.Optional("provider"): vol.In(("manual", "link")),
    vol.Optional("key"): str,
    vol.Optional("step"): str,
    vol.Optional("confirmed", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def save(hass, connection, msg):
    entry = current_entry(hass)
    if not entry:
        connection.send_error(msg["id"], "not_loaded", "Set up the integration first.")
        return
    action = msg["action"]
    async with hass.data[LOCK]:
        draft = load_draft(await hass.data[DOMAIN].async_load())
        if action == "start":
            provider = msg.get("provider")
            if not provider:
                connection.send_error(msg["id"], "invalid_progress", "Select a connection method first.")
                return
            native = await provider_status(hass, provider)
            route = "manual" if provider == "manual" else "link_existing" if native.get("linked") else "link_new"
            draft = {"provider": provider, "route": route, "completed": []}
        elif not draft["route"]:
            connection.send_error(msg["id"], "invalid_progress", "Select a connection method first.")
            return
        elif action == "select":
            key = msg.get("key")
            if not test_switch(hass, entry, key):
                connection.send_error(msg["id"], "unavailable", "Select an enabled, available switch with real feedback.")
                return
            if draft.get("key") != key:
                draft.update(key=key, completed=[], tested=[], signature=None)
        else:
            progress = await _progress(hass, entry, draft)
            completed = progress["completed"]
            if action == "back":
                if completed:
                    draft["completed"] = completed[:-1]
                else:
                    draft["route"] = None
                    draft["completed"] = []
            else:
                step = progress["next_step"]
                if not step or msg.get("step") != step:
                    connection.send_error(msg["id"], "invalid_progress", "Refresh and complete the current step.")
                    return
                if progress["blocker"]:
                    connection.send_error(msg["id"], "prerequisite", progress["blocker"])
                    return
                if step in CONFIRM_STEPS and not msg["confirmed"]:
                    connection.send_error(msg["id"], "confirmation_required", "Confirm the result you observed in Google Home.")
                    return
                draft["completed"] = [*completed, step]
        await hass.data[DOMAIN].async_save(draft)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): DOMAIN + "/bulk",
    vol.Required("operation"): vol.In(("enable", "disable", "duplicate", "area", "delete")),
    vol.Required("devices"): vol.All([str], vol.Length(min=1, max=100)),
    vol.Optional("area_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def bulk(hass, connection, msg):
    """Change bridge-owned definitions in one native entry update."""
    entry = next(iter(hass.config_entries.async_entries(DOMAIN)), None)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Set up the integration first.")
        return
    devices = dict(entry.options.get("devices", {}))
    result = {}
    operation = msg["operation"]
    if operation == "area" and not ar.async_get(hass).async_get_area(msg.get("area_id")):
        connection.send_error(msg["id"], "invalid_area", "Select an existing area.")
        return
    for key in dict.fromkeys(msg["devices"]):
        device = devices.get(key)
        if device is None:
            result[key] = "missing"
            continue
        if operation == "enable" and not validate_hass_sequence(
            hass, device["on"] + device["off"] + list(device.get("adjustments", {}).values()),
        ):
            result[key] = "needs_review"
            continue
        if operation == "delete":
            del devices[key]
        elif operation == "duplicate":
            devices[uuid4().hex] = {**device, "name": device["name"] + " copy", "enabled": False}
        elif operation == "area":
            device_registry = dr.async_get(hass)
            registered = device_registry.async_get_device(identifiers={(DOMAIN, key)})
            if registered is None:
                result[key] = "not_registered"
                continue
            device_registry.async_update_device(registered.id, area_id=msg["area_id"])
        else:
            devices[key] = {**device, "enabled": operation == "enable"}
        result[key] = "updated"
    hass.config_entries.async_update_entry(entry, options={**entry.options, "devices": devices})
    connection.send_result(msg["id"], result)


def _test_source(registry, state):
    """Accept approved registered binary-feedback sources for quick setup."""
    if state is None or state.domain not in TEST_SOURCE_DOMAINS or state.state not in {"on", "off"}:
        return None
    entry = registry.async_get(state.entity_id)
    return entry if entry and supports_target(state.domain, entry.platform) else None


@websocket_api.websocket_command({
    vol.Required("type"): DOMAIN + "/create_test_switch",
    vol.Required("source"): str,
    vol.Required("name"): vol.All(str, vol.Strip, vol.Length(min=1, max=120)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def create_test_switch(hass, connection, msg):
    """Create an ON/OFF proxy for one native source without exposing it."""
    entry = current_entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Set up the integration first.")
        return
    state = hass.states.get(msg["source"])
    registry_entry = _test_source(er.async_get(hass), state)
    if registry_entry is None:
        connection.send_error(msg["id"], "invalid_source", "Select a supported light, switch or Toggle helper that is available.")
        return

    def action(command):
        return {"action": f"{state.domain}.{command}", "target": {"entity_id": state.entity_id}}

    devices = dict(entry.options.get("devices", {}))
    key = uuid4().hex
    devices[key] = {
        "name": msg["name"], "profile": "switch", "source": state.entity_id,
        "source_registry_id": registry_entry.id, "enabled": True,
        "on": [action("turn_on")], "off": [action("turn_off")],
    }
    hass.config_entries.async_update_entry(entry, options={**entry.options, "devices": devices})
    connection.send_result(msg["id"], {"key": key})


@websocket_api.websocket_command({
    vol.Required("type"): DOMAIN + "/test_device",
    vol.Required("key"): str,
    vol.Required("command"): vol.In(("turn_on", "turn_off")),
})
@websocket_api.require_admin
@websocket_api.async_response
async def test_device(hass, connection, msg):
    """Exercise an enabled bridge switch using the normal HA service path."""
    entry = current_entry(hass)
    key = msg["key"]
    before = test_switch(hass, entry, key)
    if before is None:
        connection.send_error(msg["id"], "unavailable", "Select an enabled, available switch with real feedback.")
        return
    entity_id = before.entity_id
    expected = TEST_COMMANDS[msg["command"]]
    signature = test_signature(entry, key, entity_id)
    observed = get_running_loop().create_future()

    @callback
    def state_changed(event):
        new_state = event.data["new_state"]
        if new_state and new_state.state == expected and not observed.done():
            observed.set_result(True)

    unsubscribe = async_track_state_change_event(hass, [entity_id], state_changed)
    try:
        await hass.services.async_call(
            "switch", msg["command"], {"entity_id": entity_id},
            blocking=True, context=Context(user_id=connection.user.id),
        )
        if before.state != expected:
            try:
                await wait_for(observed, timeout=5)
            except TimeoutError:
                pass
    except HomeAssistantError:
        connection.send_error(msg["id"], "action_failed", "The switch action failed. Check the configured target and feedback.")
        return
    finally:
        unsubscribe()
        observed.cancel()
    after = test_switch(hass, entry, key)
    verified = bool(
        before.state != expected and after and after.entity_id == entity_id
        and after.state == expected and test_signature(entry, key, entity_id) == signature
    )
    if verified:
        async with hass.data[LOCK]:
            draft = load_draft(await hass.data[DOMAIN].async_load())
            if draft.get("key") == key:
                tested = draft.get("tested", []) if draft.get("signature") == signature else []
                draft.update(signature=signature, tested=sorted({*tested, msg["command"]}))
                await hass.data[DOMAIN].async_save(draft)
    connection.send_result(msg["id"], {"state": after.state if after else "unavailable", "verified": verified})


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/request_sync"})
@websocket_api.require_admin
@websocket_api.async_response
async def request_sync(hass, connection, msg):
    """Relay the native manual sync request under the active HA user."""
    if not hass.services.has_service("google_assistant", "request_sync"):
        connection.send_error(msg["id"], "unavailable", "Native manual sync is unavailable.")
        return
    try:
        await hass.services.async_call(
            "google_assistant", "request_sync", {},
            blocking=True, context=Context(user_id=connection.user.id),
        )
    except HomeAssistantError:
        connection.send_error(msg["id"], "sync_failed", "The native sync action reported an error.")
        return
    connection.send_result(msg["id"], {"status": "requested"})

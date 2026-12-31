"""Admin panel and persisted onboarding checkpoints."""
from asyncio import Lock, get_running_loop, wait_for
import json
from pathlib import Path
from time import monotonic
from uuid import uuid4

import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.google_assistant.const import DATA_CONFIG as GOOGLE_YAML_CONFIG
from homeassistant.components.http import KEY_HASS, KEY_HASS_USER, HomeAssistantView, StaticPathConfig, require_admin
from homeassistant.core import Context, Event, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .actions import validate_hass_sequence
from .devices import add_device, exported_entity, source_entry, subentries
from .manual_config import ManualConfigError, apply as apply_manual, prepare as prepare_manual
from .native import capabilities, provider_config
from .policy import supports_target
from .proxy import COMMAND_RESULTS
from .onboarding import (
    CONFIRM_STEPS, TEST_COMMANDS, blocker, current_entry,
    load_draft, provider_status, steps_for, test_signature, test_target,
)

URL = "/ha_google_home_bridge_assets/panel.js"
PANEL = "ha-google-home-bridge"
LOCK = DOMAIN + ".onboarding_lock"
RECEIPTS = DOMAIN + ".google_receipts"
SYNC_COOLDOWN = DOMAIN + ".sync_cooldown"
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
    websocket_api.async_register_command(hass, save_manual_progress)
    hass.http.register_view(ManualExposureView())
    await hass.http.async_register_static_paths([
        StaticPathConfig(URL, str(Path(__file__).with_name("panel.js")), False),
    ])


async def async_show(hass):
    await panel_custom.async_register_panel(
        hass, webcomponent_name="ha-google-home-bridge", frontend_url_path=PANEL,
        module_url=URL + "?v=8", require_admin=True, config_panel_domain=DOMAIN,
    )


def listen_for_google_commands(hass, entry):
    """Record received commands without handling them or saving Google payloads."""
    from homeassistant.components.google_assistant import const

    if not (event_type := getattr(const, "EVENT_COMMAND_RECEIVED", None)):
        return
    registry = er.async_get(hass)
    receipts = hass.data[RECEIPTS] = {}

    @callback
    def received(event: Event):
        ids = event.data.get("entity_id")
        if not isinstance(ids, (list, tuple)):
            return
        records = subentries(entry)
        for entity_id in ids:
            if not isinstance(entity_id, str) or not (item := registry.async_get(entity_id)):
                continue
            key = item.unique_id if item.platform == DOMAIN else "native:" + item.id
            if key in records and exported_entity(hass, entry, key, records[key].data) == item:
                receipts[key] = {
                    "at": event.time_fired.isoformat(),
                    "signature": test_signature(entry, key, entity_id),
                }

    @callback
    def clear():
        hass.data.pop(RECEIPTS, None)

    entry.async_on_unload(hass.bus.async_listen(event_type, received))
    entry.async_on_unload(clear)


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
    async with hass.data[LOCK]:
        draft = load_draft(await hass.data[DOMAIN].async_load())
        config = await _provider_config(hass, draft["provider"])
        progress = await _progress(hass, entry, draft, config)
        manual = config if draft["provider"] == "manual" else await _provider_config(hass, "manual")
        pending = draft.get("pending_exposure", {})
        restart_needed = bool(pending) and (
            not manual or any(manual.should_expose(entity_id) != expose for entity_id, expose in pending.items())
        )
        if pending and not restart_needed:
            draft.pop("pending_exposure")
            await hass.data[DOMAIN].async_save(draft)
    provider = await provider_status(hass, draft["provider"], config=config) if config else {}
    history = _archive(draft)
    devices = []
    for key, item in subentries(entry).items():
        definition = item.data
        registered = exported_entity(hass, entry, key, definition)
        entity_id = registered.entity_id if registered else None
        state = hass.states.get(entity_id) if entity_id else None
        target = test_target(hass, entry, key, config)
        source = source_entry(hass, definition)
        exposed = bool(config and config.enabled and entity_id and config.should_expose(entity_id))
        signature = test_signature(entry, key, entity_id) if entity_id else None
        evidence = history.get(draft["provider"] + ":" + key) or {}
        checks = (evidence.get("completed") or []) if (
            exposed and provider.get("linked") and signature and signature == evidence.get("target_signature")
        ) else []
        sync = evidence.get("sync_request") or {}
        receipt = hass.data.get(RECEIPTS, {}).get(key) or {}
        devices.append({
            "key": key, "name": item.title, "profile": definition["profile"],
            "mode": definition.get("mode", "proxy"), "enabled": definition["enabled"],
            "entity_id": entity_id, "test": target[1] if target else None,
            "state": state.state if state else None,
            "source": source.entity_id if source else None,
            "exposed": exposed,
            "verification": {
                "discovered": "discovery" in checks, "control": "control" in checks, "feedback": "feedback" in checks,
                "sync_at": sync.get("at") if exposed and provider.get("linked") and signature and signature == sync.get("signature") else None,
                "received_at": receipt.get("at") if signature and signature == receipt.get("signature") else None,
                "bridge_result": hass.data.get(COMMAND_RESULTS, {}).get(key) if definition.get("mode") != "native" else None,
            },
            "capabilities": capabilities(hass, state, config),
        })
    connection.send_result(msg["id"], {
        "entry_id": entry.entry_id, "devices": devices,
        "test_sources": [
            {"entity_id": state.entity_id, "name": state.name}
            for state in hass.states.async_all()
            if _test_source(registry, state)
        ],
        "areas": [{"id": area.id, "name": area.name} for area in ar.async_get(hass).async_list_areas()],
        "manual_available": manual is not None or GOOGLE_YAML_CONFIG in hass.data,
        "manual_linked": bool((await provider_status(hass, "manual")).get("linked")),
        "manual_sync_available": hass.services.has_service("google_assistant", "request_sync"),
        "link_available": "cloud" in hass.config.components,
        "link_linked": bool((await provider_status(hass, "link")).get("linked")),
        "restart_needed": restart_needed,
        "draft": progress,
    })


async def _provider_config(hass, provider):
    try:
        return await provider_config(hass, provider)
    except HomeAssistantError:
        return None


async def _progress(hass, entry, draft, config=None):
    """Only show checkpoints that still match the target and native state."""
    key = draft.get("key")
    config = config if config is not None else await _provider_config(hass, draft["provider"])
    selected = test_target(hass, entry, key, config)
    entity_id = selected[0].entity_id if selected else None
    provider = await provider_status(hass, draft["provider"], entity_id, config=config)
    signature = test_signature(entry, key, entity_id) if selected else None
    saved_target = draft.get("target_signature") or draft.get("signature")
    target_changed = saved_target is not None and saved_target != signature
    tested = []
    manual_test = False
    if signature is not None and draft.get("signature") == signature:
        tested = draft.get("tested", [])
        manual_test = draft.get("manual_test", False)
    kind = selected[1] if selected else None
    steps = steps_for(draft["route"], kind)
    completed = []
    for step, saved in zip(steps, draft["completed"]):
        missing = blocker(step, selected, provider)
        if step != saved or missing or (step == "exposure" and target_changed):
            break
        completed.append(step)
    next_step = steps[len(completed)] if len(completed) < len(steps) else None
    return {
        "provider": draft["provider"], "route": draft["route"], "key": key,
        "steps": steps, "completed": completed, "next_step": next_step,
        "tested": tested, "blocker": blocker(next_step, selected, provider),
        "test": kind, "manual_test": manual_test, "manual_setup": draft.get("manual_setup", {}),
        "link_editable": draft["provider"] == "link" and bool(provider.get("editable")),
        "linked": bool(provider.get("linked")),
        "selected_exposed": bool(provider.get("exposed")),
    }


@websocket_api.websocket_command({
    vol.Required("type"): DOMAIN + "/save_manual_progress",
    vol.Required("stage"): vol.All(int, vol.Range(min=0, max=9)),
    vol.Optional("project"): vol.All(str, vol.Match(r"[a-z][a-z0-9-]{4,28}[a-z0-9]\Z")),
    vol.Optional("origin"): vol.All(str, vol.Length(max=255), vol.Match(r"https://[a-zA-Z0-9.\-]+(?::[0-9]{1,5})?\Z")),
})
@websocket_api.require_admin
@websocket_api.async_response
async def save_manual_progress(hass, connection, msg):
    """Persist only the public origin, project ID, and current instruction step."""
    async with hass.data[LOCK]:
        draft = load_draft(await hass.data[DOMAIN].async_load())
        if draft["route"] not in {"manual", "manual_existing"}:
            connection.send_error(msg["id"], "invalid_progress", "Select the Google project connection first.")
            return
        draft["manual_setup"] = {
            **draft.get("manual_setup", {}),
            **{field: msg[field] for field in ("stage", "project", "origin") if field in msg},
        }
        await hass.data[DOMAIN].async_save(draft)
    connection.send_result(msg["id"])


def _apply_manual_configuration(config_dir, entity_id, project, key, expose=True):
    """Use the native YAML loader and validate the exact Google configuration."""
    from homeassistant.components.google_assistant import CONFIG_SCHEMA
    from homeassistant.util.yaml import Secrets, load_yaml_dict

    secrets = Secrets(config_dir)

    def loader(path):
        return load_yaml_dict(path, secrets)

    edit = prepare_manual(config_dir, loader, entity_id, project=project, key=key, expose=expose)
    backup = apply_manual(config_dir, edit, loader, CONFIG_SCHEMA)
    return {"backup": backup, "created": bool(edit.credential)}


class ManualExposureView(HomeAssistantView):
    """Explicitly authorized native YAML changes for selected devices."""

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
            or payload.keys() - {"confirm", "project", "key", "devices", "expose", "target"}
            or type(payload.get("expose", True)) is not bool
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
            expose = payload.get("expose", True)
            keys = payload.get("devices")
            if keys is not None:
                config = await _provider_config(hass, "manual")
                if not config or not config.enabled or payload.get("key") is not None:
                    return self.json_message("Finish Google Home setup before changing a device selection.", 400)
                if not isinstance(keys, list) or not 1 <= len(keys) <= 100 or any(not isinstance(key, str) for key in keys):
                    return self.json_message("Select between 1 and 100 bridge devices.", 400)
                items = subentries(entry)
                entity_ids = []
                for key in dict.fromkeys(keys):
                    if key not in items:
                        return self.json_message("A selected device has been removed. Refresh and try again.", 400)
                    registered = exported_entity(hass, entry, key, items[key].data)
                    if not registered or (expose and not test_target(hass, entry, key, config)):
                        return self.json_message("A selected device is unavailable or incompatible.", 400)
                    if config.should_expose(registered.entity_id) != expose:
                        entity_ids.append(registered.entity_id)
            else:
                progress = await _progress(hass, entry, draft)
                target = test_target(hass, entry, draft.get("key"))
                if progress["next_step"] != "exposure" or target is None or not expose:
                    return self.json_message("Continue to the exposure step with an available device first.", 400)
                if payload.get("target", target[0].entity_id) != target[0].entity_id:
                    return self.json_message("The selected device changed. Refresh and try again.", 409)
                entity_ids = [] if progress["selected_exposed"] else [target[0].entity_id]
            if not entity_ids:
                return self.json({"exposed": expose, "restart_needed": False})
            try:
                result = await hass.async_add_executor_job(
                    _apply_manual_configuration, Path(hass.config.config_dir).resolve(),
                    entity_ids, payload.get("project"), payload.get("key"), expose,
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
            config = await _provider_config(hass, "manual")
            applied = bool(config and all(config.should_expose(entity_id) == expose for entity_id in entity_ids))
            if not applied:
                draft["pending_exposure"] = {
                    **draft.get("pending_exposure", {}), **dict.fromkeys(entity_ids, expose),
                }
                await hass.data[DOMAIN].async_save(draft)
            return self.json({
                "exposed": expose if applied else None, "restart_needed": not applied, "changed": entity_ids,
                "backup": result["backup"],
            })


@websocket_api.websocket_command({
    vol.Required("type"): DOMAIN + "/save_onboarding",
    vol.Required("action"): vol.In(("start", "select", "connect", "advance", "back")),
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
            route = ("manual_existing" if native.get("linked") else "manual") if provider == "manual" else (
                "link_existing" if native.get("linked") else "link_new"
            )
            if msg.get("key") and not test_target(hass, entry, msg["key"]):
                connection.send_error(msg["id"], "unavailable", "Select a compatible, available device.")
                return
            draft = {
                "provider": provider, "route": route, "completed": [], "key": msg.get("key"),
                "history": _archive(draft), "manual_setup": draft.get("manual_setup", {}),
                "pending_exposure": draft.get("pending_exposure", {}),
            }
            _resume(draft, msg.get("key"))
            if native.get("linked") and draft["key"] and not draft["completed"]:
                draft["completed"] = ["device", "test"]
            elif not native.get("linked") and draft["route"].endswith("_existing"):
                draft.update(route=route, completed=[])
        elif not draft["route"]:
            connection.send_error(msg["id"], "invalid_progress", "Select a connection method first.")
            return
        elif action in {"select", "connect"}:
            key = msg.get("key")
            if not test_target(hass, entry, key):
                connection.send_error(msg["id"], "unavailable", "Select a compatible, available device.")
                return
            if draft.get("key") != key:
                draft["history"] = _archive(draft)
                _resume(draft, key)
            if action == "connect" and draft["completed"] in ([], ["device"]):
                if (await provider_status(hass, draft["provider"])).get("linked"):
                    draft["completed"] = ["device", "test"]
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
                local_confirmation = step == "test" and msg["confirmed"] and progress["test"] != "power"
                if step == "exposure" or local_confirmation:
                    target = test_target(hass, entry, draft.get("key"))
                    if not target:
                        connection.send_error(msg["id"], "unavailable", "The device is no longer available.")
                        return
                    signature = test_signature(entry, draft["key"], target[0].entity_id)
                    if step == "exposure":
                        draft["target_signature"] = signature
                    else:
                        draft.update(signature=signature, manual_test=True)
                draft["completed"] = [*completed, step]
        await hass.data[DOMAIN].async_save(draft)
    connection.send_result(msg["id"])


def _archive(draft):
    """Keep the latest completed checks for other devices on this connection."""
    history = dict(draft.get("history", {}))
    if draft.get("key") and draft.get("route"):
        history[draft["provider"] + ":" + draft["key"]] = {
            field: draft.get(field)
            for field in ("completed", "tested", "signature", "target_signature", "manual_test", "route", "sync_request")
        }
    return history


def _resume(draft, key):
    saved = draft.get("history", {}).get(draft["provider"] + ":" + key) if key else None
    draft.update(key=key, completed=[], tested=[], signature=None, target_signature=None, manual_test=False, sync_request=None)
    if saved:
        route = draft["route"]
        draft.update(saved)
        if route and route.endswith("_existing") and saved.get("route") != route:
            draft.update(route=route, completed=[])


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
    devices = subentries(entry)
    result = {}
    operation = msg["operation"]
    if operation == "area" and not ar.async_get(hass).async_get_area(msg.get("area_id")):
        connection.send_error(msg["id"], "invalid_area", "Select an existing area.")
        return
    for key in dict.fromkeys(msg["devices"]):
        item = devices.get(key)
        if item is None:
            result[key] = "missing"
            continue
        device = item.data
        if device.get("mode") == "native" and operation != "delete":
            result[key] = "native_entity"
            continue
        if operation == "enable" and not validate_hass_sequence(
            hass, device["on"] + device["off"] + list(device.get("adjustments", {}).values()),
        ):
            result[key] = "needs_review"
            continue
        if operation == "delete":
            hass.config_entries.async_remove_subentry(entry, item.subentry_id)
        elif operation == "duplicate":
            add_device(hass, entry, uuid4().hex, {**device, "name": item.title + " copy", "enabled": False})
        elif operation == "area":
            device_registry = dr.async_get(hass)
            registered = device_registry.async_get_device(identifiers={(DOMAIN, key)})
            if registered is None:
                result[key] = "not_registered"
                continue
            device_registry.async_update_device(registered.id, area_id=msg["area_id"])
        else:
            hass.config_entries.async_update_subentry(entry, item, data={**device, "enabled": operation == "enable"})
        result[key] = "updated"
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

    key = uuid4().hex
    add_device(hass, entry, key, {
        "name": msg["name"], "profile": "switch", "source": state.entity_id,
        "source_registry_id": registry_entry.id, "enabled": True,
        "on": [action("turn_on")], "off": [action("turn_off")],
    })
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
    target = test_target(hass, entry, key)
    if target is None or target[1] != "power":
        connection.send_error(msg["id"], "unavailable", "Select a device with ON and OFF feedback.")
        return
    before = target[0]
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
            before.domain, msg["command"], {"entity_id": entity_id},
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
    current = test_target(hass, entry, key)
    after = current[0] if current else None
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


@websocket_api.websocket_command({
    vol.Required("type"): DOMAIN + "/request_sync", vol.Required("key"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def request_sync(hass, connection, msg):
    """Relay native sync and record the request, never claim discovery."""
    if not hass.services.has_service("google_assistant", "request_sync"):
        connection.send_error(msg["id"], "unavailable", "Native manual sync is unavailable.")
        return
    entry = current_entry(hass)
    key = msg["key"]
    async with hass.data[LOCK]:
        draft = load_draft(await hass.data[DOMAIN].async_load())
        target = test_target(hass, entry, key)
        if draft.get("key") != key or draft["provider"] != "manual" or not target:
            connection.send_error(msg["id"], "unavailable", "Select an available device on the Google Developer project connection.")
            return
        provider = await provider_status(hass, "manual", target[0].entity_id)
        if not provider.get("linked") or not provider.get("exposed"):
            connection.send_error(msg["id"], "prerequisite", "Expose the device and link your Google Home account first.")
            return
        now = monotonic()
        if now < hass.data.get(SYNC_COOLDOWN, 0):
            connection.send_error(msg["id"], "sync_cooldown", "Wait 30 seconds before requesting another sync.")
            return
        hass.data[SYNC_COOLDOWN] = now + 30
        signature = test_signature(entry, key, target[0].entity_id)
    try:
        await hass.services.async_call(
            "google_assistant", "request_sync", {},
            blocking=True, context=Context(user_id=connection.user.id),
        )
    except HomeAssistantError:
        connection.send_error(msg["id"], "sync_failed", "The native sync action reported an error.")
        return
    at = dt_util.utcnow().isoformat()
    async with hass.data[LOCK]:
        draft = load_draft(await hass.data[DOMAIN].async_load())
        if draft.get("key") == key and draft["provider"] == "manual":
            draft["sync_request"] = {"signature": signature, "at": at}
            await hass.data[DOMAIN].async_save(draft)
        elif current_entry(hass) is entry and key in subentries(entry):
            history = draft.setdefault("history", {})
            saved = history.get("manual:" + key)
            if saved:
                saved["sync_request"] = {"signature": signature, "at": at}
                await hass.data[DOMAIN].async_save(draft)
    connection.send_result(msg["id"], {"status": "requested", "at": at})

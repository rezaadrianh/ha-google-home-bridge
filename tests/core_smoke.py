"""Run an isolated smoke test against installed Home Assistant Core."""
import asyncio
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import ClientSession
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.components.cloud.const import DATA_CLOUD
from homeassistant.components.google_assistant.const import DATA_CONFIG as GOOGLE_YAML_CONFIG
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.components.light import DATA_COMPONENT as DATA_LIGHT, ColorMode, LightEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry, entity_registry

DOMAIN = "ha_google_home_bridge"
ROOT = Path(__file__).resolve().parents[1]


async def wizard_smoke(hass, entry, entity_id):
    """Exercise real admin WebSocket authentication and stored wizard progress."""
    user = await hass.auth.async_create_user("Bridge smoke admin", group_ids=[GROUP_ID_ADMIN])
    refresh = await hass.auth.async_create_refresh_token(user, "http://localhost:18123")
    token = hass.auth.async_create_access_token(refresh)
    async with ClientSession() as session:
        async with session.get("http://127.0.0.1:18123/ha_google_home_bridge_assets/panel.js") as response:
            assert response.status == 200
            assert 'customElements.define("ha-google-home-bridge"' in await response.text()

        async def fulfill(intent, payload=None):
            message = {"requestId": "ghb-smoke-" + intent, "inputs": [
                {"intent": "action.devices." + intent, **({"payload": payload} if payload else {})}
            ]}
            async with session.post(
                "http://127.0.0.1:18123/api/google_assistant", json=message,
                headers={"Authorization": "Bearer " + token},
            ) as response:
                assert response.status == 200, await response.text()
                return (await response.json())["payload"]

        async with session.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
            assert (await ws.receive_json())["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": token})
            assert (await ws.receive_json())["type"] == "auth_ok"

            next_id = 0

            async def call(command, *, namespace=DOMAIN, **data):
                nonlocal next_id
                next_id += 1
                await ws.send_json({"id": next_id, "type": namespace + "/" + command, **data})
                result = await ws.receive_json()
                assert result["id"] == next_id, result
                return result

            result = await call("status")
            assert result["success"], result
            assert result["result"]["manual_available"]
            [device] = result["result"]["devices"]
            assert device["entity_id"] == entity_id
            # Core can still mark the integration loaded after its YAML entry
            # has been removed. A component marker must not hide fresh setup.
            yaml_config = hass.data.pop(GOOGLE_YAML_CONFIG, None)
            try:
                assert "google_assistant" in hass.config.components
                with patch("custom_components.ha_google_home_bridge.panel.provider_config", return_value=None):
                    reset = (await call("status"))["result"]
                    assert not reset["manual_available"], reset
            finally:
                if yaml_config is not None:
                    hass.data[GOOGLE_YAML_CONFIG] = yaml_config
            next_id += 1
            await ws.send_json({"id": next_id, "type": "get_panels"})
            panels = (await ws.receive_json())["result"]
            bridge_panel = panels["ha-google-home-bridge"]
            assert bridge_panel["require_admin"] and bridge_panel["config_panel_domain"] == DOMAIN, bridge_panel
            assert bridge_panel["title"] is None, bridge_panel
            result = await call(
                "expose_entity", namespace="homeassistant",
                assistants=["cloud.google_assistant"], entity_ids=[entity_id], should_expose=True,
            )
            assert result["success"], result
            result = await call("expose_entity/list", namespace="homeassistant")
            assert result["result"]["exposed_entities"][entity_id]["cloud.google_assistant"] is True
            result = await call("bulk", operation="disable", devices=[device["key"], "missing"])
            assert result["result"] == {device["key"]: "updated", "missing": "missing"}
            result = await call("create", namespace="input_boolean", name="Smoke power source")
            assert result["success"], result
            source = "input_boolean." + result["result"]["id"]
            result = await call("bulk", operation="duplicate", devices=[device["key"]])
            assert result["result"][device["key"]] == "updated"
            result = await call("status")
            [duplicate] = [item for item in result["result"]["devices"] if item["key"] != device["key"]]
            assert not duplicate["enabled"]
            result = await call("bulk", operation="delete", devices=[duplicate["key"]])
            assert result["result"][duplicate["key"]] == "updated"
        await hass.async_block_till_done()
        await non_admin_smoke(hass, session)
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        response = await hass.config_entries.options.async_configure(flow["flow_id"], {
            "operation": "create", "name": "Smoke power proxy", "profile": "switch",
            "source": source, "enabled": True,
            "on": [{"action": "input_boolean.turn_on", "target": {"entity_id": source}}],
            "off": [{"action": "input_boolean.turn_off", "target": {"entity_id": source}}],
        })
        assert response["type"] == "create_entry", response
        await hass.async_block_till_done()
        registry = entity_registry.async_get(hass)
        switch = next(
            projection.entity_id for projection in entity_registry.async_entries_for_config_entry(registry, entry.entry_id)
            if projection.entity_id.startswith("switch.")
        )
        assert registry.async_get(entity_id).hidden_by is not None
        assert registry.async_get(switch).hidden_by is not None
        hass.states.async_set("switch.audit_unlisted", "off")
        await onboarding_smoke(hass, session, token, switch, fulfill)
        sync = await fulfill("SYNC")
        assert {device["id"] for device in sync["devices"]} == {entity_id, switch}, sync
        exported = next(device for device in sync["devices"] if device["id"] == entity_id)
        assert exported["type"] == "action.devices.types.SENSOR", exported
        query = await fulfill("QUERY", {"devices": [{"id": entity_id}]})
        assert query["devices"][entity_id]["online"] is True, query
        result = await fulfill("EXECUTE", {"commands": [{
            "devices": [{"id": switch}],
            "execution": [{"command": "action.devices.commands.OnOff", "params": {"on": True}}],
        }]})
        assert result["commands"][0]["status"] == "SUCCESS", result
        await hass.async_block_till_done()
        assert hass.states.get(source).state == "on"
        async with session.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": token})
            assert (await ws.receive_json())["type"] == "auth_ok"
            await ws.send_json({"id": 1, "type": DOMAIN + "/status"})
            devices = (await ws.receive_json())["result"]["devices"]
            evidence = next(device["verification"] for device in devices if device["entity_id"] == switch)
            assert evidence["received_at"] and evidence["bridge_result"]["result"] == "completed", evidence
            assert evidence["discovered"] and evidence["control"] and evidence["feedback"], evidence
        await hass.services.async_call("input_boolean", "turn_off", {"entity_id": source}, blocking=True)
        await hass.async_block_till_done()
        query = await fulfill("QUERY", {"devices": [{"id": switch}]})
        assert query["devices"][switch]["on"] is False, query
        scene_exposure_smoke(hass, source)
        await manual_apply_smoke(hass, session, token, source)
        await native_light_smoke(hass, entry, session, token, fulfill)
        await guided_mapping_smoke(hass, entry, source)


async def guided_mapping_smoke(hass, entry, source):
    """Exercise both guided paths and review before a config subentry exists."""
    from custom_components.ha_google_home_bridge.actions import import_automation_actions

    manager = hass.config_entries.subentries
    registry = entity_registry.async_get(hass)
    automation = "automation.smoke_turn_on"
    on = {"action": "input_boolean.turn_on", "target": {"entity_id": source}}
    off = {"action": "input_boolean.turn_off", "target": {"entity_id": source}}
    await hass.services.async_call("input_boolean", "turn_off", {"entity_id": source}, blocking=True)
    assert import_automation_actions(hass, automation)

    async def configure(flow, values):
        return await manager.async_configure(flow["flow_id"], values)

    async def start(mode, entity=None):
        flow = await manager.async_init((entry.entry_id, "device"), context={"source": "user"})
        return await configure(flow, {"mode": mode, **({"entity": entity} if entity else {})})

    async def switch_command(entity_id, command):
        await hass.services.async_call("switch", command, {"entity_id": entity_id}, blocking=True)
        await hass.async_block_till_done()

    flow = await start("routine")
    assert flow["step_id"] == "guided", flow
    wrong_on = {"action": "input_boolean.turn_on", "target": {"device_id": "0123456789abcdef0123456789abcdef"}}
    values = {"name": "Gaming Routine Fixture", "on": [wrong_on], "off": [off], "power_mode": "command",
              "state_sources": [], "aggregation": "all"}
    flow = await configure(flow, values)
    assert flow["errors"] == {"on": "action_target"}, flow
    assert flow["description_placeholders"]["action_path"] == "1", flow
    assert {marker.schema: marker.description["suggested_value"] for marker in flow["data_schema"].schema
            if marker.schema in values} == values
    values["on"] = [on]
    flow = await configure(flow, values)
    assert flow["step_id"] == "review", flow
    flow = await configure(flow, {"edit_mapping": True, "enabled": False})
    assert flow["step_id"] == "guided", flow
    flow = await configure(flow, values)
    flow = await configure(flow, {"enabled": True})
    assert flow["type"] == "create_entry", flow
    await hass.async_block_till_done()
    [routine] = [item for item in entry.subentries.values() if item.title == values["name"]]
    switch = registry.async_get_entity_id("switch", DOMAIN, routine.unique_id)
    assert hass.states.get(switch).state == "off" and hass.states.get(source).state == "off"
    await switch_command(switch, "turn_on")
    assert hass.states.get(switch).state == hass.states.get(source).state == "on"
    await hass.services.async_call("input_boolean", "turn_off", {"entity_id": source}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "on"
    # Unload/reload simulates entity reconstruction without executing ON.
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass.states.get(switch).state == "on" and hass.states.get(source).state == "off"
    await switch_command(switch, "turn_off")
    assert hass.states.get(switch).state == "off"

    flow = await start("momentary", automation)
    assert flow["step_id"] == "automation_mapping", flow
    flow = await configure(flow, {"automation_mapping": "run"})
    fields = {marker.schema: marker.description for marker in flow["data_schema"].schema}
    assert "off" not in fields and "power_mode" not in fields
    activate = fields["on"]["suggested_value"]
    assert activate[0]["data"] == {"skip_condition": False}
    flow = await configure(flow, {"name": "Momentary Fixture", "on": activate})
    assert flow["step_id"] == "review", flow
    flow = await configure(flow, {"enabled": True})
    assert flow["type"] == "create_entry", flow
    await hass.async_block_till_done()
    [pulse] = [item for item in entry.subentries.values() if item.title == "Momentary Fixture"]
    momentary = registry.async_get_entity_id("switch", DOMAIN, pulse.unique_id)
    for _ in range(2):
        await hass.services.async_call("input_boolean", "turn_off", {"entity_id": source}, blocking=True)
        await switch_command(momentary, "turn_on")
        assert hass.states.get(source).state == hass.states.get(momentary).state == "on"
        await asyncio.sleep(1.1)
        assert hass.states.get(momentary).state == "off" and hass.states.get(source).state == "on"
    await hass.services.async_call("input_boolean", "turn_off", {"entity_id": source}, blocking=True)
    with patch("custom_components.ha_google_home_bridge.actions.automation_sequence", return_value=[
        {"action": "lock.unlock", "target": {"entity_id": "lock.test"}},
    ]):
        try:
            await switch_command(momentary, "turn_on")
        except HomeAssistantError as err:
            assert "requires review" in str(err)
        else:
            raise AssertionError("Bridge accepted an automation changed to a protected action")
    assert hass.states.get(source).state == "off"
    flow = await start("routine")
    flow = await configure(flow, {"name": "Use a native helper", "existing_helper": source, "power_mode": "command"})
    assert flow["step_id"] == "native", flow
    flow = await start("routine")
    feedback = {
        "name": "Real State Fixture", "on": [on], "off": [off], "power_mode": "feedback",
        "state_sources": [source], "aggregation": "any",
    }
    flow = await configure(flow, feedback)
    assert flow["step_id"] == "review", flow
    assert source in flow["description_placeholders"]["feedback"], flow
    flow = await configure(flow, {"enabled": True})
    assert flow["type"] == "create_entry", flow
    await hass.async_block_till_done()
    [physical] = [item for item in entry.subentries.values() if item.title == feedback["name"]]
    physical_id = registry.async_get_entity_id("switch", DOMAIN, physical.unique_id)
    assert hass.states.get(physical_id).state == "off"
    hass.states.async_set(source, "on")
    await hass.async_block_till_done()
    assert hass.states.get(physical_id).state == "on"
    hass.states.async_set(source, "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(physical_id).state == "unavailable"
    await hass.services.async_call("input_boolean", "turn_off", {"entity_id": source}, blocking=True)


def scene_exposure_smoke(hass, source):
    """Only offer an original scene when its targets can safely be reviewed."""
    from custom_components.ha_google_home_bridge.native import capabilities

    safe = core.State("scene.smoke_light", "2026-12-29T00:00:00Z", {"entity_id": [source]})
    blocked = core.State("scene.smoke_protected", "2026-12-29T00:00:00Z", {"entity_id": ["lock.test_lock"]})
    assert capabilities(hass, safe)["type"] == "SCENE"
    assert capabilities(hass, blocked) is None


async def non_admin_smoke(hass, session):
    """The custom configuration and exposure endpoints are admin-only."""
    user = await hass.auth.async_create_user("Bridge non-admin", group_ids=[GROUP_ID_USER])
    refresh = await hass.auth.async_create_refresh_token(user, "http://localhost:18123")
    token = hass.auth.async_create_access_token(refresh)
    async with session.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
        assert (await ws.receive_json())["type"] == "auth_required"
        await ws.send_json({"type": "auth", "access_token": token})
        assert (await ws.receive_json())["type"] == "auth_ok"
        await ws.send_json({"id": 1, "type": "get_panels"})
        assert "ha-google-home-bridge" not in (await ws.receive_json())["result"]
        await ws.send_json({"id": 2, "type": DOMAIN + "/status"})
        assert not (await ws.receive_json())["success"]
    async with session.post(
        "http://127.0.0.1:18123/api/ha_google_home_bridge/manual_exposure",
        headers={"Authorization": "Bearer " + token}, json={"confirm": True},
    ) as response:
        assert response.status in {401, 403}, await response.text()


class DeskLightFixture(LightEntity):
    """A real HA light entity with controllable color and brightness."""

    _attr_name = "Smoke Desk Lamp"
    _attr_unique_id = "ghb-smoke-native-desk-lamp"
    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.COLOR_TEMP}
    _attr_color_mode = ColorMode.RGB
    _attr_is_on = False
    _attr_brightness = 128
    _attr_rgb_color = (255, 100, 20)

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        if "brightness" in kwargs:
            self._attr_brightness = kwargs["brightness"]
        if "rgb_color" in kwargs:
            self._attr_rgb_color = kwargs["rgb_color"]
            self._attr_color_mode = ColorMode.RGB
        if "color_temp_kelvin" in kwargs:
            self._attr_color_temp_kelvin = kwargs["color_temp_kelvin"]
            self._attr_color_mode = ColorMode.COLOR_TEMP
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self.async_write_ha_state()


async def native_light_smoke(hass, entry, session, token, fulfill):
    """Add an original light from the native Add service flow and exercise Google traits."""
    fixture = DeskLightFixture()
    await hass.data[DATA_LIGHT].async_add_entities([fixture])
    await hass.async_block_till_done()
    entity_id = fixture.entity_id
    registry = entity_registry.async_get(hass)
    original = registry.async_get(entity_id)
    assert original is not None and original.platform != DOMAIN
    manager = hass.config_entries.subentries
    flow = await manager.async_init((entry.entry_id, "device"), context={"source": "user"})
    assert flow["step_id"] == "user", flow
    flow = await manager.async_configure(flow["flow_id"], {"entity": entity_id, "mode": "auto"})
    assert flow["step_id"] == "native" and flow["description_placeholders"]["type"] == "Light", flow
    assert "Brightness" in flow["description_placeholders"]["traits"], flow
    flow = await manager.async_configure(flow["flow_id"], {"mode": "native"})
    assert flow["type"] == "create_entry", flow
    await hass.async_block_till_done()
    [item] = [item for item in entry.subentries.values() if item.data.get("mode") == "native"]
    assert item.data["source_registry_id"] == original.id and item.data["source"] == entity_id
    assert registry.async_get(entity_id) == original

    headers = {"Authorization": "Bearer " + token}
    url = "http://127.0.0.1:18123/api/ha_google_home_bridge/manual_exposure"
    async with session.post(url, headers=headers, json={"confirm": True, "devices": [item.unique_id]}) as response:
        assert response.status == 200, await response.text()
        result = await response.json()
    if result["restart_needed"]:
        manual = next(iter(hass.config_entries.async_entries("google_assistant")))
        edit = yaml.safe_load(Path(hass.config.path("configuration.yaml")).read_text(encoding="utf-8"))
        # Older Core builds require the wizard's documented Restart step.
        manually_loaded = manual.runtime_data
        manually_loaded.entity_config[entity_id] = edit["google_assistant"]["entity_config"][entity_id]
    sync = await fulfill("SYNC")
    [device] = [device for device in sync["devices"] if device["id"] == entity_id]
    assert device["type"] == "action.devices.types.LIGHT", device
    assert {"Brightness", "ColorSetting", "OnOff"} <= {trait.rsplit(".", 1)[-1] for trait in device["traits"]}, device

    async def execute(command, params):
        result = await fulfill("EXECUTE", {"commands": [{
            "devices": [{"id": entity_id}],
            "execution": [{"command": "action.devices.commands." + command, "params": params}],
        }]})
        assert result["commands"][0]["status"] == "SUCCESS", result
        await hass.async_block_till_done()

    await execute("BrightnessAbsolute", {"brightness": 50})
    assert fixture.is_on and abs(fixture.brightness - 128) <= 1
    await execute("ColorAbsolute", {"color": {"spectrumRGB": 0x33AAFF}})
    assert fixture.rgb_color == (51, 170, 255)
    await execute("ColorAbsolute", {"color": {"temperature": 3000}})
    assert fixture.color_temp_kelvin == 3000
    await hass.services.async_call("light", "turn_on", {"entity_id": entity_id, "brightness_pct": 35}, blocking=True)
    query = await fulfill("QUERY", {"devices": [{"id": entity_id}]})
    assert query["devices"][entity_id]["brightness"] == 35, query
    async with session.post(url, headers=headers, json={
        "confirm": True, "devices": [item.unique_id], "expose": False,
    }) as response:
        assert response.status == 200, await response.text()
    hass.config_entries.async_remove_subentry(entry, item.subentry_id)
    await hass.async_block_till_done()
    assert registry.async_get(entity_id) == original
    assert hass.states.get(entity_id).state == "on"


async def manual_apply_smoke(hass, session, token, source):
    """Apply manual exposure using the authenticated wizard and actual HA YAML."""
    headers = {"Authorization": "Bearer " + token}
    async with session.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
        assert (await ws.receive_json())["type"] == "auth_required"
        await ws.send_json({"type": "auth", "access_token": token})
        assert (await ws.receive_json())["type"] == "auth_ok"
        message_id = 0

        async def call(kind, **values):
            nonlocal message_id
            message_id += 1
            await ws.send_json({"id": message_id, "type": DOMAIN + "/" + kind, **values})
            result = await ws.receive_json()
            assert result["id"] == message_id and result["success"], result
            return result.get("result")

        created = await call("create_test_switch", source=source, name="Wizard YAML Test")
        await call("save_onboarding", action="start", provider="manual")
        for _ in range(20):
            devices = (await call("status"))["devices"]
            created_device = next(device for device in devices if device["key"] == created["key"])
            if created_device["test"]:
                break
            await asyncio.sleep(0.02)
        else:
            bridge_entry, = hass.config_entries.async_entries(DOMAIN)
            raise AssertionError((created_device, bridge_entry.state, bridge_entry.reason, hass.states.get(source).state))
        await call("save_onboarding", action="select", key=created["key"])
        await call("save_onboarding", action="advance", step="device")
        original_state = hass.states.get(source).state
        await call("save_onboarding", action="advance", step="test")
        draft = (await call("status"))["draft"]
        assert draft["next_step"] == "exposure" and not draft["selected_exposed"], draft
        assert draft["tested"] == [] and hass.states.get(source).state == original_state, draft
        endpoint = "http://127.0.0.1:18123/api/ha_google_home_bridge/manual_exposure"
        async with session.post(endpoint, headers=headers, json={}) as response:
            assert response.status == 400
        async with session.post(endpoint, headers=headers, json={"confirm": True, "key": {}}) as response:
            assert response.status == 400
            assert "HTTPS" in (await response.text())
        async with session.post(endpoint, headers=headers, json={"confirm": True}) as response:
            assert response.status == 200, await response.text()
            result = await response.json()
        assert result["exposed"] is not result["restart_needed"], result
        file = Path(hass.config.path("configuration.yaml"))
        backup = Path(hass.config.path(result["backup"]))
        previous = yaml.safe_load(backup.read_text(encoding="utf-8"))
        updated = yaml.safe_load(file.read_text(encoding="utf-8"))
        assert "switch.wizard_yaml_test" not in previous["google_assistant"]["entity_config"]
        previous["google_assistant"]["entity_config"]["switch.wizard_yaml_test"] = {"expose": True}
        assert previous == updated, updated


async def onboarding_smoke(hass, session, token, entity_id, fulfill):
    """Exercise both Link routes, the manual route and the evidence gates."""
    async with session.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
        assert (await ws.receive_json())["type"] == "auth_required"
        await ws.send_json({"type": "auth", "access_token": token})
        assert (await ws.receive_json())["type"] == "auth_ok"
        next_id = 0

        async def call(message_type, *, namespace=DOMAIN, **data):
            nonlocal next_id
            next_id += 1
            await ws.send_json({"id": next_id, "type": namespace + "/" + message_type, **data})
            result = await ws.receive_json()
            assert result["id"] == next_id, result
            return result

        async def status():
            return (await call("status"))["result"]["draft"]

        async def save(action, **data):
            return await call("save_onboarding", action=action, **data)

        async def advance(step, confirmed=False):
            result = await save("advance", step=step, confirmed=confirmed)
            assert result["success"], result

        async def assert_blocked(step, code, confirmed=False):
            result = await save("advance", step=step, confirmed=confirmed)
            assert not result["success"] and result["error"]["code"] == code, result

        devices = (await call("status"))["result"]["devices"]
        key = next(device["key"] for device in devices if device["entity_id"] == entity_id)

        async def test_switch():
            for command in ("turn_on", "turn_off"):
                result = await call("test_device", key=key, command=command)
                assert result["success"] and result["result"]["verified"], result

        async def finish_google():
            for step in ("discovery", "control", "feedback"):
                await assert_blocked(step, "confirmation_required")
                await advance(step, confirmed=True)
            assert (await status())["next_step"] is None

        # Simulated Link provider with real HA entity exposure and commands.
        config = SimpleNamespace(
            enabled=True,
            has_registered_user_agent=False,
            should_expose=lambda entity: async_should_expose(hass, "cloud.google_assistant", entity),
        )

        async def get_google_config():
            return config

        hass.data[DATA_CLOUD] = SimpleNamespace(
            is_logged_in=True,
            client=SimpleNamespace(
                get_google_config=get_google_config,
                google_user_config={"filter": SimpleNamespace(empty_filter=True)},
            ),
        )
        try:
            assert (await save("start", provider="link"))["success"]
            draft = await status()
            assert draft["route"] == "link_new" and draft["link_editable"] and not draft["linked"]
            assert draft["next_step"] == "device"
            await assert_blocked("control", "invalid_progress")
            await assert_blocked("device", "prerequisite")
            result = await save("select", key=key)
            assert result["success"], (result, (await call("status"))["result"])
            await advance("device")
            before = hass.states.get(entity_id).state
            draft = await status()
            assert draft["next_step"] == "test" and not draft["blocker"] and not draft["tested"], draft
            await advance("test")
            assert hass.states.get(entity_id).state == before
            await assert_blocked("exposure", "prerequisite")
            result = await call(
                "expose_entity", namespace="homeassistant",
                assistants=["cloud.google_assistant"], entity_ids=[entity_id], should_expose=True,
            )
            assert result["success"], result
            await advance("exposure")
            await assert_blocked("connection", "prerequisite", confirmed=True)
            config.has_registered_user_agent = True
            await assert_blocked("connection", "confirmation_required")
            await advance("connection", confirmed=True)
            await finish_google()
            bridge_entry = next(iter(hass.config_entries.async_entries(DOMAIN)))
            device = next(item for item in bridge_entry.subentries.values() if item.unique_id == key)
            hass.config_entries.async_update_subentry(
                bridge_entry, device, data={**device.data, "aggregation": "any"},
            )
            await hass.async_block_till_done()
            draft = await status()
            assert draft["selected_exposed"] and draft["next_step"] == "exposure", draft
            result = await call(
                "expose_entity", namespace="homeassistant",
                assistants=["cloud.google_assistant"], entity_ids=[entity_id], should_expose=False,
            )
            assert result["success"], result
            assert (await status())["next_step"] == "exposure"
            assert (await save("start", provider="link"))["success"]
            draft = await status()
            assert draft["route"] == "link_existing" and "connection" not in draft["steps"]
            assert not draft["tested"]
        finally:
            del hass.data[DATA_CLOUD]

        assert (await save("start", provider="manual"))["success"]
        result = await save("select", key=key)
        assert result["success"], (result, (await call("status"))["result"])
        await advance("device")
        await test_switch()
        await advance("test")
        await advance("exposure")
        await assert_blocked("connection", "prerequisite", confirmed=True)
        await fulfill("SYNC")
        await advance("connection", confirmed=True)
        async def sync_service(call):
            assert call.context.user_id is not None

        hass.services.async_register("google_assistant", "request_sync", sync_service)
        try:
            requested = await call("request_sync", key=key)
            assert requested["success"] and requested["result"]["status"] == "requested", requested
            evidence = next(device["verification"] for device in (await call("status"))["result"]["devices"]
                            if device["key"] == key)
            assert evidence["sync_at"] and not evidence["discovered"], evidence
            duplicate = await call("request_sync", key=key)
            assert duplicate["error"]["code"] == "sync_cooldown", duplicate
        finally:
            hass.services.async_remove("google_assistant", "request_sync")
        await finish_google()


async def smoke(config_dir):
    components = config_dir / "custom_components"
    shutil.copytree(ROOT / "custom_components" / DOMAIN, components / DOMAIN)
    hass = core.HomeAssistant(str(config_dir))
    loader.async_setup(hass)
    try:
        config = {
            "homeassistant": {}, "http": {"server_host": "127.0.0.1", "server_port": 18123}, "frontend": {},
            "google_assistant": {
                "project_id": "ghb-local-smoke",
                "expose_by_default": False,
                "entity_config": {
                    "sensor.smoke_temperature": {"expose": True},
                    "switch.smoke_power_proxy": {"expose": True},
                },
            },
            "input_boolean": {},
            "automation": [{
                "id": "ghb_smoke_on", "alias": "Smoke Turn On", "triggers": [],
                "actions": [{"action": "input_boolean.turn_on", "target": {"entity_id": "input_boolean.smoke_power_source"}}],
            }],
        }
        (config_dir / "configuration.yaml").write_text(
            yaml.safe_dump(config), encoding="utf-8",
        )
        assert await bootstrap.async_from_config_dict(config, hass) is hass
        await hass.async_start()
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert result["type"] == "form", result
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        entry = result["result"]
        assert entry.state is config_entries.ConfigEntryState.LOADED, entry.state

        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] == "form", result
        hass.states.async_set("sensor.ghb_smoke_temperature", "24", {
            "device_class": "temperature", "unit_of_measurement": "°C",
        })
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "operation": "create", "name": "Smoke temperature", "profile": "sensor",
            "source": "sensor.ghb_smoke_temperature",
        })
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()
        registry = entity_registry.async_get(hass)
        [projection] = entity_registry.async_entries_for_config_entry(registry, entry.entry_id)
        assert hass.states.get(projection.entity_id).state == "24.0"
        hass.states.async_set("sensor.ghb_smoke_temperature", "28", {
            "device_class": "temperature", "unit_of_measurement": "°C",
        })
        await hass.async_block_till_done()
        assert hass.states.get(projection.entity_id).state == "28.0"
        await wizard_smoke(hass, entry, projection.entity_id)
        await advanced_smoke(hass, entry)
        await tuya_options_smoke(hass, entry)
        await fresh_manual_yaml_smoke(hass, config_dir)
        await migration_smoke(hass, entry)
        print("Core migration, native dimmer, wizard, bulk, manual exposure, new-project configuration, and Tuya tests passed.")
    finally:
        await hass.async_stop()


async def advanced_smoke(hass, entry):
    """Use an isolated fixture entity to check a real cover projection."""
    registry = entity_registry.async_get(hass)
    target = registry.async_get_or_create(
        "cover", "esphome", "ghb-smoke-cover", suggested_object_id="smoke_shade",
    )
    hass.states.async_set(target.entity_id, "open", {
        "device_class": "shade", "supported_features": 7, "current_position": 10,
    })
    hass.states.async_set("sensor.shade_smoke_position", "64")
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    definition = {
        "operation": "create", "name": "Advanced shade", "profile": "cover",
        "source": target.entity_id,
        "command_targets": '{"set_cover_position":"' + target.entity_id + '"}',
        "feedback": '{"current_position":"sensor.shade_smoke_position"}',
    }
    invalid = await hass.config_entries.options.async_configure(flow["flow_id"], {
        **definition, "feedback": '{"current_position":{"source":"sensor.shade_smoke_position","map":{"down":null}}}',
    })
    assert invalid["type"] == "form" and invalid["errors"] == {"base": "invalid_mapping"}, invalid
    result = await hass.config_entries.options.async_configure(flow["flow_id"], definition)
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    cover = next(
        item for item in entity_registry.async_entries_for_config_entry(registry, entry.entry_id)
        if item.entity_id.startswith("cover.")
    )
    assert hass.states.get(cover.entity_id).attributes["current_position"] == 64
    hass.states.async_set("sensor.shade_smoke_position", "unknown")
    await hass.async_block_till_done()
    assert hass.states.get(cover.entity_id).state == "unavailable"


async def fresh_manual_yaml_smoke(hass, config_dir):
    """Verify new native Google configuration with the actual HA YAML loader."""
    from custom_components.ha_google_home_bridge.panel import _apply_manual_configuration
    from homeassistant.util.yaml import Secrets, load_yaml_dict

    fresh = config_dir / "fresh_google_config"
    fresh.mkdir()
    path = fresh / "configuration.yaml"
    path.write_text("# Existing configuration\ninput_boolean: {}\n", encoding="utf-8")
    project = "ghb-fixture-project"
    key = {
        "type": "service_account", "project_id": project,
        "client_email": f"fixture@{project}.iam.gserviceaccount.com",
        "private_key": "-----BEGIN PRIVATE KEY-----\nfictional fixture\n-----END PRIVATE KEY-----\n",
    }
    result = await hass.async_add_executor_job(
        _apply_manual_configuration, fresh, "switch.desklamp_bridge", project, key,
    )
    assert result["created"], result
    document = load_yaml_dict(path, Secrets(fresh))
    assert document["input_boolean"] == {}
    config = document["google_assistant"]
    assert config["project_id"] == project and config["report_state"]
    assert config["expose_by_default"] is False
    assert config["entity_config"] == {"switch.desklamp_bridge": {"expose": True}}
    assert config["service_account"]["client_email"] == key["client_email"]


async def tuya_options_smoke(hass, entry):
    """Keep the whole form after a rejected target, then save a Tuya light proxy."""
    registry = entity_registry.async_get(hass)
    desk = registry.async_get_or_create("light", "tuya", "ghb-tuya-desklamp", suggested_object_id="desklamp")
    hass.states.async_set(desk.entity_id, "off")
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    data = {
        "operation": "create", "name": "Desklamp Bridge Test", "profile": "switch",
        "source": desk.entity_id, "enabled": True, "optimistic": False,
        "on": [{"action": "light.turn_on", "target": {"area_id": "desk"}}],
        "off": [{"action": "light.turn_off", "target": {"entity_id": [desk.entity_id]}}],
    }
    result = await hass.config_entries.options.async_configure(flow["flow_id"], data)
    assert result["type"] == "form" and result["errors"] == {"base": "unsafe"}, result
    suggestions = {
        str(field.schema): field.description["suggested_value"]
        for field in result["data_schema"].schema
        if field.description and "suggested_value" in field.description
    }
    assert all(suggestions.get(key) == value for key, value in data.items()), suggestions
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {
        **data, "on": [{"action": "light.turn_on", "target": {"entity_id": [desk.entity_id]}}],
    })
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    assert hass.states.get("switch.desklamp_bridge_test").state == "off"

    user = await hass.auth.async_create_user("Tuya smoke admin", group_ids=[GROUP_ID_ADMIN])
    refresh = await hass.auth.async_create_refresh_token(user, "http://localhost:18123")
    token = hass.auth.async_create_access_token(refresh)
    async with ClientSession() as session:
        async with session.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
            assert (await ws.receive_json())["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": token})
            assert (await ws.receive_json())["type"] == "auth_ok"
            await ws.send_json({"id": 1, "type": DOMAIN + "/status"})
            result = await ws.receive_json()
            assert desk.entity_id in {item["entity_id"] for item in result["result"]["test_sources"]}
            await ws.send_json({
                "id": 2, "type": DOMAIN + "/create_test_switch",
                "source": desk.entity_id, "name": "Desklamp Quick Test",
            })
            created = await ws.receive_json()
            assert created["success"], created
    await hass.async_block_till_done()
    key = created["result"]["key"]
    from custom_components.ha_google_home_bridge.devices import definitions

    definition = definitions(entry)[key]
    assert definition["on"] == [{"action": "light.turn_on", "target": {"entity_id": desk.entity_id}}]
    assert definition["off"] == [{"action": "light.turn_off", "target": {"entity_id": desk.entity_id}}]
    entity_id = registry.async_get_entity_id("switch", DOMAIN, key)
    assert hass.states.get(entity_id).state == "off"
    assert not async_should_expose(hass, "cloud.google_assistant", entity_id)


async def migration_smoke(hass, entry):
    """Migrate a version-one registry device to a subentry in place."""
    from custom_components.ha_google_home_bridge import async_migrate_entry

    assert await hass.config_entries.async_unload(entry.entry_id)
    dev_reg, ent_reg = device_registry.async_get(hass), entity_registry.async_get(hass)
    key = "legacy_smoke_key"
    device = dev_reg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, key)}, name="Legacy desk")
    entity = ent_reg.async_get_or_create(
        "switch", DOMAIN, key, config_entry=entry, device_id=device.id, suggested_object_id="legacy_desk",
    )
    ent_reg.async_update_entity(entity.entity_id, name="Desk bridge renamed by user")
    assert ent_reg.async_get(entity.entity_id) is not None
    definition = {"name": "Legacy desk", "profile": "switch", "source": None, "optimistic": True, "enabled": False, "on": [], "off": []}
    hass.config_entries.async_update_entry(entry, version=1, options={"devices": {key: definition}})
    assert ent_reg.async_get(entity.entity_id) is not None
    loaded = await hass.config_entries.async_setup(entry.entry_id)
    assert loaded, (entry.state, entry.reason, entry.version)
    item = next(item for item in entry.subentries.values() if item.unique_id == key)
    migrated = ent_reg.async_get(entity.entity_id)
    assert entry.version == 2 and "devices" not in entry.options
    assert migrated is not None, (
        entity.entity_id, ent_reg.async_get_entity_id("switch", DOMAIN, key),
        [item.entity_id for item in entity_registry.async_entries_for_config_entry(ent_reg, entry.entry_id)],
    )
    assert migrated.id == entity.id and migrated.device_id == device.id
    assert migrated.name == "Desk bridge renamed by user" and migrated.config_subentry_id == item.subentry_id
    assert dev_reg.async_get(device.id).config_subentry_id == item.subentry_id
    assert await async_migrate_entry(hass, entry)
    await hass.async_block_till_done()
    assert ent_reg.async_get(entity.entity_id).id == entity.id


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ghb-core-smoke-") as directory:
        asyncio.run(smoke(Path(directory)))

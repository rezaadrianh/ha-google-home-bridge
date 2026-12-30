"""Run an isolated smoke test against installed Home Assistant Core."""
import asyncio
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace

from aiohttp import ClientSession
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.cloud.const import DATA_CLOUD
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.helpers import entity_registry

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
            [device] = result["result"]["devices"]
            assert device["entity_id"] == entity_id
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
        await hass.services.async_call("input_boolean", "turn_off", {"entity_id": source}, blocking=True)
        await hass.async_block_till_done()
        query = await fulfill("QUERY", {"devices": [{"id": switch}]})
        assert query["devices"][switch]["on"] is False, query
        await manual_apply_smoke(hass, session, token, source)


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
        await hass.async_block_till_done()
        await call("save_onboarding", action="start", provider="manual")
        await call("save_onboarding", action="select", key=created["key"])
        await call("save_onboarding", action="advance", step="device")
        for command in ("turn_on", "turn_off"):
            verified = await call("test_device", key=created["key"], command=command)
            assert verified["verified"], verified
        await call("save_onboarding", action="advance", step="test")
        draft = (await call("status"))["draft"]
        assert draft["next_step"] == "exposure" and not draft["selected_exposed"], draft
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
            assert (await save("select", key=key))["success"]
            await advance("device")
            await assert_blocked("test", "prerequisite")
            await test_switch()
            await advance("test")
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
        assert (await save("select", key=key))["success"]
        await advance("device")
        await test_switch()
        await advance("test")
        await advance("exposure")
        await assert_blocked("connection", "prerequisite", confirmed=True)
        await fulfill("SYNC")
        await advance("connection", confirmed=True)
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
        print("Core wizard, bulk, manual exposure, new-project configuration, and Tuya tests passed.")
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
    definition = entry.options["devices"][key]
    assert definition["on"] == [{"action": "light.turn_on", "target": {"entity_id": desk.entity_id}}]
    assert definition["off"] == [{"action": "light.turn_off", "target": {"entity_id": desk.entity_id}}]
    entity_id = registry.async_get_entity_id("switch", DOMAIN, key)
    assert hass.states.get(entity_id).state == "off"
    assert not async_should_expose(hass, "cloud.google_assistant", entity_id)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ghb-core-smoke-") as directory:
        asyncio.run(smoke(Path(directory)))

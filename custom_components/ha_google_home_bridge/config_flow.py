"""Native setup and options forms."""
from uuid import uuid4

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.helpers.script import async_validate_actions_config

from . import DOMAIN
from .actions import validate_hass_sequence
from .mapping import parse
from .mirror import MIRROR_DOMAINS, eligible

PROFILES = ["switch", "outlet", "momentary", "light", "fan", "scene", "sensor", "binary_sensor", *sorted(MIRROR_DOMAINS)]


class BridgeFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure one bridge instance."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="HA Google Home Bridge", data={})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))

    @staticmethod
    def async_get_options_flow(config_entry):
        return DeviceOptions()


class DeviceOptions(config_entries.OptionsFlow):
    """Create, replace, duplicate or remove a saved device."""

    async def async_step_init(self, user_input=None):
        devices = dict(self.config_entry.options.get("devices", {}))
        errors = {}
        if user_input is not None:
            operation = user_input["operation"]
            key = user_input.get("device")
            profile = user_input.get("profile", "switch")
            source = user_input.get("source")
            registry = er.async_get(self.hass)
            source_entry = registry.async_get(source) if source else None
            source_state = self.hass.states.get(source) if source else None
            is_mirror = profile in MIRROR_DOMAINS
            commands, feedback = {}, {}
            if is_mirror and operation in {"create", "replace"}:
                try:
                    commands, feedback = parse(profile, user_input.get("command_targets"), user_input.get("feedback"))
                    for action, target in commands.items():
                        entry = registry.async_get(target)
                        state = self.hass.states.get(target)
                        if not entry or not state or not eligible(profile, entry.platform, state.attributes.get("device_class")):
                            raise ValueError("Unsupported command target")
                        commands[action] = {"entity_id": target, "registry_id": entry.id}
                    for binding in feedback.values():
                        entry = registry.async_get(binding["entity_id"])
                        if entry and entry.platform == DOMAIN:
                            raise ValueError("Proxy feedback would risk recursion")
                        if entry:
                            binding["registry_id"] = entry.id
                except ValueError:
                    errors["base"] = "invalid_mapping"
            state_sources = user_input.get("state_sources", [])
            optimistic = user_input.get("optimistic", False)
            adjustments = {}
            for capability, service, field, domain in (
                ("brightness_target", "light.turn_on", "brightness", "light"),
                ("color_target", "light.turn_on", "rgb_color", "light"),
                ("speed_target", "fan.set_percentage", "percentage", "fan"),
            ):
                target = user_input.get(capability)
                if target:
                    adjustments[field] = {"action": service, "target": {"entity_id": target}}
            name = user_input.get("name", "").strip()
            on, off = user_input.get("on", []), user_input.get("off", [])
            if errors:
                pass
            elif operation in {"delete", "duplicate", "replace", "enable", "disable"} and key not in devices:
                errors["base"] = "invalid"
            elif operation == "delete":
                del devices[key]
            elif operation == "duplicate":
                devices[uuid4().hex] = {**devices[key], "name": devices[key]["name"] + " copy", "enabled": False}
            elif operation in {"enable", "disable"}:
                saved = devices[key]
                if operation == "enable" and not validate_hass_sequence(
                    self.hass, saved["on"] + saved["off"] + list(saved.get("adjustments", {}).values()),
                ):
                    errors["base"] = "unsafe"
                else:
                    devices[key] = {**saved, "enabled": operation == "enable"}
            elif (
                not name
                or (profile not in {"momentary", "scene"} and not (source or state_sources or optimistic))
                or (optimistic and (profile not in {"switch", "outlet"} or source or state_sources))
                or (profile not in {"sensor", "binary_sensor"} and not is_mirror and not on)
                or (profile in {"switch", "outlet", "light", "fan"} and not off)
                or (is_mirror and (
                    not source_entry or not source_state or not source.startswith(profile + ".")
                    or not eligible(profile, source_entry.platform, source_state.attributes.get("device_class"))
                    or on or off or state_sources or adjustments
                ))
                or (operation == "replace" and devices[key]["profile"] != profile)
                or (profile in {"sensor", "binary_sensor"} and (not source or not source.startswith(profile + ".")))
                or (any(field in adjustments for field in ("brightness", "rgb_color")) and profile != "light")
                or ("rgb_color" in adjustments and "brightness" not in adjustments)
                or ("percentage" in adjustments and profile != "fan")
                or (adjustments and not source)
            ):
                errors["base"] = "invalid"
            else:
                if not validate_hass_sequence(self.hass, on + off + list(adjustments.values())):
                    errors["base"] = "unsafe"
                else:
                    try:
                        on = await async_validate_actions_config(self.hass, on)
                        off = await async_validate_actions_config(self.hass, off)
                    except (ValueError, vol.Invalid):
                        errors["base"] = "invalid"
                    if not errors:
                        source_entry = registry.async_get(source) if source else None
                        devices[key if operation == "replace" else uuid4().hex] = {
                            "name": name, "profile": profile, "source": source,
                            "source_registry_id": source_entry.id if source_entry else None,
                            "state_sources": [
                                {"entity_id": entity_id, "registry_id": target.id if (target := registry.async_get(entity_id)) else None}
                                for entity_id in state_sources
                            ],
                            "aggregation": user_input.get("aggregation", "all"),
                            "optimistic": optimistic,
                            "adjustments": adjustments,
                            "command_targets": commands,
                            "feedback": feedback,
                            "on": user_input.get("on", []), "off": user_input.get("off", []),
                            "enabled": user_input.get("enabled", False) and operation != "replace",
                        }
            if not errors:
                return self.async_create_entry(title="", data={"devices": devices})
        def field(name, marker=vol.Optional, **kwargs):
            if user_input is not None and name in user_input:
                kwargs["description"] = {"suggested_value": user_input[name]}
            return marker(name, **kwargs)

        return self.async_show_form(
            step_id="init", errors=errors,
            data_schema=vol.Schema({
                field("operation", vol.Required, default="create"): selector.SelectSelector({"options": ["create", "replace", "duplicate", "enable", "disable", "delete"]}),
                field("device"): selector.SelectSelector({"options": [
                    {"value": key, "label": value["name"]} for key, value in devices.items()
                ]}),
                field("name"): selector.TextSelector(),
                field("profile", default="switch"): selector.SelectSelector({"options": PROFILES}),
                field("source"): selector.EntitySelector(),
                field("state_sources"): selector.EntitySelector({"multiple": True}),
                field("aggregation", default="all"): selector.SelectSelector({"options": ["all", "any"]}),
                field("optimistic", default=False): selector.BooleanSelector(),
                field("brightness_target"): selector.EntitySelector({"filter": [{"domain": "light"}]}),
                field("color_target"): selector.EntitySelector({"filter": [{"domain": "light"}]}),
                field("speed_target"): selector.EntitySelector({"filter": [{"domain": "fan"}]}),
                field("command_targets"): selector.TextSelector({"multiline": True}),
                field("feedback"): selector.TextSelector({"multiline": True}),
                field("on"): selector.ActionSelector(),
                field("off"): selector.ActionSelector(),
                field("enabled", default=False): selector.BooleanSelector(),
            }),
        )

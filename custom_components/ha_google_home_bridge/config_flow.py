"""Native setup, device selection, and advanced mapping forms."""
import json
from urllib.parse import urlencode
from uuid import uuid4

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.light import ColorMode, brightness_supported, color_supported
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.helpers.script import async_validate_actions_config

from . import DOMAIN
from .actions import hass_sequence_issue, import_automation_actions, validate_hass_sequence
from .devices import SUBENTRY_TYPE, add_device, source_entry, subentries
from .mapping import parse
from .mirror import MIRROR_DOMAINS, eligible
from .native import capabilities

PROFILES = ["switch", "outlet", "momentary", "light", "fan", "scene", "sensor", "binary_sensor", *sorted(MIRROR_DOMAINS)]
ADJUSTMENTS = {
    "brightness_target": ("brightness", "light.turn_on", "light"),
    "color_target": ("rgb_color", "light.turn_on", "light"),
    "temperature_target": ("color_temp_kelvin", "light.turn_on", "light"),
    "speed_target": ("percentage", "fan.set_percentage", "fan"),
}
SETUP_MODES = ["auto", "momentary", "routine", "custom"]
POWER_DOMAINS = ["light", "switch", "fan", "binary_sensor", "input_boolean", "humidifier"]


def panel_link(key):
    return "/ha-google-home-bridge?" + urlencode({"device": key})


def mapping_issue(hass, values, adjustments=()):
    sequences = {"on": values.get("on", []), "off": values.get("off", []), "adjustments": list(adjustments)}
    combined = []
    for field, sequence in sequences.items():
        if issue := hass_sequence_issue(hass, sequence):
            return field, *issue
        combined.extend(sequence)
    if issue := hass_sequence_issue(hass, combined):
        return ("base", issue[0], ())
    return None


def issue_context(issue):
    field, _, path = issue
    return {"action_section": {"on": "ON / Activate", "off": "OFF", "adjustments": "Attributes"}.get(field, "Actions"),
            "action_path": " → ".join(str(part) for part in path) or "—"}


def review_actions(sequence):
    """Preview services and explicit targets without displaying parameters."""
    lines = []
    for step in sequence:
        if "delay" in step:
            lines.append("Delay")
        elif "if" in step:
            lines.append("If: " + review_actions(step["then"]) + (" / Else: " + review_actions(step["else"]) if step.get("else") else ""))
        else:
            ids = step["target"]["entity_id"]
            lines.append(step.get("action", step.get("service")) + " → " + (ids if isinstance(ids, str) else ", ".join(ids)))
    return " · ".join(lines) or "—"


def form_field(values):
    """Preserve submitted or saved values when displaying a form."""
    def field(name, marker=vol.Optional, **kwargs):
        if name in values and values[name] is not None:
            kwargs["description"] = {"suggested_value": values[name]}
        return marker(name, **kwargs)

    return field


def proxy_fields(field):
    """Reuse the same mapping editor across device and options flows."""
    return {
        field("name", vol.Required): selector.TextSelector(),
        field("profile", vol.Required, default="switch"): selector.SelectSelector({"options": PROFILES, "translation_key": "profile"}),
        field("source"): selector.EntitySelector(),
        field("state_sources"): selector.EntitySelector({"multiple": True}),
        field("aggregation", default="all"): selector.SelectSelector({"options": ["all", "any"]}),
        field("optimistic", default=False): selector.BooleanSelector(),
        **{
            field(field_name): selector.EntitySelector({"filter": [{"domain": domain}]})
            for field_name, (_, _, domain) in ADJUSTMENTS.items()
        },
        field("command_targets"): selector.TextSelector({"multiline": True}),
        field("feedback"): selector.TextSelector({"multiline": True}),
        field("on"): selector.ActionSelector(),
        field("off"): selector.ActionSelector(),
        field("enabled", default=False): selector.BooleanSelector(),
    }


async def validate_proxy(hass, values, previous=None):
    """Validate a definition through the common policy and HA action schema."""
    registry = er.async_get(hass)
    profile = values.get("profile", "switch")
    source = values.get("source")
    source_record = registry.async_get(source) if source else None
    source_state = hass.states.get(source) if source else None
    feedback_entities = values.get("state_sources", [])
    optimistic = values.get("optimistic", False)
    power_mode = values.get("power_mode")
    on, off = values.get("on", []), values.get("off", [])
    name = values.get("name", "").strip()
    adjustments = {
        attribute: {"action": action, "target": {"entity_id": values[field]}}
        for field, (attribute, action, _) in ADJUSTMENTS.items()
        if values.get(field)
    }
    mirror = profile in MIRROR_DOMAINS
    if (
        not name or len(name) > 120 or profile not in PROFILES
        or (profile not in {"momentary", "scene"} and not (source or feedback_entities or optimistic or power_mode == "command"))
        or (power_mode is not None and (
            profile != "switch" or source or optimistic or power_mode not in {"command", "feedback"}
            or (power_mode == "feedback") != bool(feedback_entities)
        ))
        or (previous is not None and previous["profile"] != profile)
        or (source_record and source_record.platform == DOMAIN)
        or (optimistic and (profile not in {"switch", "outlet"} or source or feedback_entities))
        or (profile not in {"sensor", "binary_sensor"} and not mirror and not on)
        or (profile in {"switch", "outlet", "light", "fan"} and not off)
        or (profile in {"sensor", "binary_sensor"} and (not source or not source.startswith(profile + ".")))
        or (adjustments and not source)
        or (any(attribute in adjustments for attribute in ("brightness", "rgb_color", "color_temp_kelvin")) and profile != "light")
        or ({"rgb_color", "color_temp_kelvin"} & adjustments.keys() and "brightness" not in adjustments)
        or ("percentage" in adjustments and profile != "fan")
        or (mirror and (
            not source_record or not source_state or source_state.domain != profile
            or not eligible(profile, source_record.platform, source_state.attributes.get("device_class"))
            or on or off or feedback_entities or adjustments
        ))
    ):
        return None, "invalid"
    commands, feedback = {}, {}
    if mirror:
        try:
            commands, feedback = parse(profile, values.get("command_targets"), values.get("feedback"))
            for action, target in commands.items():
                entry, state = registry.async_get(target), hass.states.get(target)
                if not entry or not state or not eligible(profile, entry.platform, state.attributes.get("device_class")):
                    raise ValueError("Unsupported command target")
                commands[action] = {"entity_id": target, "registry_id": entry.id}
            for binding in feedback.values():
                if entry := registry.async_get(binding["entity_id"]):
                    if entry.platform == DOMAIN:
                        raise ValueError("Proxy feedback would risk recursion")
                    binding["registry_id"] = entry.id
        except ValueError:
            return None, "invalid_mapping"
    sources = []
    for entity_id in feedback_entities:
        entry = registry.async_get(entity_id)
        if entry and entry.platform == DOMAIN:
            return None, "invalid"
        if power_mode == "feedback" and (
            not entry or entry.disabled_by or entity_id.partition(".")[0] not in POWER_DOMAINS
        ):
            return None, "feedback_entities"
        sources.append({"entity_id": entity_id, "registry_id": entry.id if entry else None})
    if mapping_issue(hass, values, adjustments.values()):
        return None, "unsafe"
    adjustment_sources = {}
    for attribute, item in adjustments.items():
        entity_id = item["target"]["entity_id"]
        target = hass.states.get(entity_id)
        if target is None:
            return None, "invalid_mapping"
        modes = target.attributes.get("supported_color_modes") or set()
        supported = {
            "brightness": brightness_supported(modes), "rgb_color": color_supported(modes),
            "color_temp_kelvin": ColorMode.COLOR_TEMP in modes,
            "percentage": bool(target.attributes.get("supported_features", 0) & FanEntityFeature.SET_SPEED),
        }
        if not supported[attribute]:
            return None, "invalid_mapping"
        adjustment_sources[attribute] = {"entity_id": entity_id, "registry_id": registry.async_get(entity_id).id}
    for field, sequence in (("on", on), ("off", off)):
        try:
            await async_validate_actions_config(hass, sequence)
        except (ValueError, vol.Invalid):
            return None, f"action_schema_{field}"
    return {
        "name": name, "profile": profile, "source": source,
        "source_registry_id": source_record.id if source_record else None,
        "state_sources": sources, "aggregation": values.get("aggregation", "all"),
        "optimistic": optimistic, "adjustments": adjustments, "adjustment_sources": adjustment_sources,
        "command_targets": commands,
        "feedback": feedback, "on": on, "off": off, "enabled": values.get("enabled", False),
        **({"power_mode": power_mode} if power_mode else {}),
    }, None


def proxy_values(definition):
    """Populate an edit form with the existing mapping."""
    values = {
        "name": definition["name"], "profile": definition["profile"], "source": definition["source"],
        "state_sources": [source["entity_id"] for source in definition.get("state_sources", [])],
        "aggregation": definition.get("aggregation", "all"), "optimistic": definition.get("optimistic", False),
        "on": definition.get("on", []), "off": definition.get("off", []), "enabled": definition["enabled"],
    }
    for field_name, (attribute, _, _) in ADJUSTMENTS.items():
        if binding := definition.get("adjustments", {}).get(attribute):
            values[field_name] = binding["target"]["entity_id"]
    if commands := definition.get("command_targets"):
        values["command_targets"] = json.dumps({key: target["entity_id"] for key, target in commands.items()})
    if feedback := definition.get("feedback"):
        sources = {}
        for key, binding in feedback.items():
            source = binding["entity_id"]
            if binding["attribute"]:
                source += ":" + binding["attribute"]
            sources[key] = {"source": source, **{
                field: binding[field] for field in ("scale", "offset", "map") if field in binding
            }}
        values["feedback"] = json.dumps(sources)
    return values


class BridgeFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure one bridge instance."""

    VERSION = 2

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="HA Google Home Bridge", data={})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))

    @classmethod
    def async_get_supported_subentry_types(cls, config_entry):
        return {SUBENTRY_TYPE: DeviceFlow}

    @staticmethod
    def async_get_options_flow(config_entry):
        return DeviceOptions()


class DeviceFlow(config_entries.ConfigSubentryFlow):
    """Recommend a native entity, or configure a virtual mapping."""

    _source = None
    _device_id = None

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            if source := user_input.get("entity"):
                return await self._select(source, user_input["mode"])
            if device := user_input.get("device"):
                self._device_id = device
                self._device_mode = user_input["mode"]
                return await self.async_step_device()
            if user_input["mode"] in {"momentary", "routine"}:
                return await self._start_guided(user_input["mode"])
            if user_input["mode"] == "custom":
                return await self.async_step_virtual()
            errors["base"] = "choose_source"
        field = form_field(user_input or {})
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            field("entity"): selector.EntitySelector(),
            field("device"): selector.DeviceSelector(),
            field("mode", vol.Required, default="auto"): selector.SelectSelector({
                "options": SETUP_MODES, "translation_key": "mode",
            }),
        }))

    async def async_step_device(self, user_input=None):
        if user_input:
            return await self._select(user_input["entity"], user_input["mode"])
        entities = [
            item.entity_id for item in er.async_entries_for_device(er.async_get(self.hass), self._device_id)
            if item.platform != DOMAIN and not item.disabled_by
        ]
        if not entities:
            return self.async_abort(reason="no_entities")
        return self.async_show_form(step_id="device", data_schema=vol.Schema({
            vol.Required("entity"): selector.EntitySelector({"include_entities": entities}),
            vol.Required("mode", default=self._device_mode): selector.SelectSelector({
                "options": SETUP_MODES, "translation_key": "mode",
            }),
        }))

    async def _select(self, entity_id, mode):
        entry = er.async_get(self.hass).async_get(entity_id)
        if not entry or entry.platform == DOMAIN or entry.disabled_by:
            return self.async_abort(reason="invalid_source")
        self._source = entry
        if mode in {"momentary", "routine"} or (mode == "auto" and entry.domain == "automation"):
            return await self._start_guided("momentary" if mode == "auto" else mode)
        return await self.async_step_virtual() if mode == "custom" else await self.async_step_native()

    async def _start_guided(self, mode):
        self._guided_mode = mode
        self._guided_values = {}
        if self._source:
            state = self.hass.states.get(self._source.entity_id)
            if state:
                self._guided_values["name"] = state.name + " Bridge"
            if self._source.domain == "automation":
                return await self.async_step_automation_mapping()
        return await self.async_step_guided()

    async def async_step_automation_mapping(self, user_input=None):
        errors = {}
        if user_input:
            entity_id = self._source.entity_id
            if user_input["automation_mapping"] == "run":
                self._guided_values["on"] = [{
                    "action": "automation.trigger", "target": {"entity_id": entity_id},
                    "data": {"skip_condition": False},
                }]
            else:
                actions = import_automation_actions(self.hass, entity_id)
                if actions is None:
                    errors["automation_mapping"] = "automation_copy"
                else:
                    self._guided_values["on"] = actions
            if not errors:
                return await self.async_step_guided()
        field = form_field(user_input or {})
        return self.async_show_form(step_id="automation_mapping", errors=errors, data_schema=vol.Schema({
            field("automation_mapping", vol.Required, default="run"): selector.SelectSelector({
                "options": ["run", "copy"], "translation_key": "automation_mapping",
            }),
        }))

    async def async_step_guided(self, user_input=None):
        errors = {}
        details = {"action_section": "Actions", "action_path": "—"}
        momentary = self._guided_mode == "momentary"
        if user_input is not None:
            self._guided_values = dict(user_input)
            if helper := user_input.get("existing_helper"):
                registry = er.async_get(self.hass)
                record = registry.async_get(helper)
                if record and record.domain in {"input_boolean", "input_button"} and not record.disabled_by:
                    return await self._select(helper, "auto")
                errors["existing_helper"] = "invalid_source"
            elif not user_input.get("on"):
                errors["on"] = "action_required"
            elif not momentary and not user_input.get("off"):
                errors["off"] = "action_required"
            else:
                definition, error, issue = await self._guided_definition(user_input)
                if error is None:
                    return await self.async_step_review()
                field = issue[0] if issue else {
                    "feedback_entities": "state_sources", "choose_feedback": "state_sources",
                    "action_schema_on": "on", "action_schema_off": "off", "name_required": "name",
                }.get(error, "base")
                errors[field] = issue[1] if issue else error
                if issue:
                    details = issue_context(issue)
        field = form_field(self._guided_values)
        fields = {
            field("name", vol.Required): selector.TextSelector(),
            field("on"): selector.ActionSelector(),
        }
        if not momentary:
            fields.update({
                field("off"): selector.ActionSelector(),
                field("power_mode", vol.Required, default="command"): selector.SelectSelector({
                    "options": ["command", "feedback"], "translation_key": "power_mode",
                }),
                field("state_sources"): selector.EntitySelector({"multiple": True, "filter": [{"domain": POWER_DOMAINS}]}),
                field("aggregation", default="all"): selector.SelectSelector({"options": ["all", "any"], "translation_key": "aggregation"}),
            })
        if self.source != "reconfigure":
            fields[field("existing_helper")] = selector.EntitySelector({"filter": [{"domain": ["input_boolean", "input_button"]}]})
        return self.async_show_form(
            step_id="guided", errors=errors, data_schema=vol.Schema(fields),
            description_placeholders={"kind": "One-tap button" if momentary else "ON/OFF switch", **details},
        )

    async def _guided_definition(self, values):
        previous = self._get_reconfigure_subentry().data if self.source == "reconfigure" else None
        momentary = self._guided_mode == "momentary"
        feedback = [] if momentary or values.get("power_mode") != "feedback" else values.get("state_sources", [])
        mapped = {
            **values, "profile": "momentary" if momentary else "switch", "source": None, "state_sources": feedback,
            "off": [] if momentary else values.get("off", []),
        }
        if not mapped.get("name", "").strip() or len(mapped["name"].strip()) > 120:
            return None, "name_required", None
        if not momentary and values.get("power_mode") == "feedback" and not feedback:
            return None, "choose_feedback", None
        if issue := mapping_issue(self.hass, mapped):
            return None, issue[1], issue
        definition, error = await validate_proxy(self.hass, mapped, previous)
        if definition:
            definition["guided"] = True
        return definition, error, None

    async def async_step_review(self, user_input=None):
        values = self._guided_values
        if user_input and user_input.get("edit_mapping"):
            return await self.async_step_guided()
        definition, error, _ = await self._guided_definition(values)
        if error:
            return await self.async_step_guided(values)
        previous = self._get_reconfigure_subentry() if self.source == "reconfigure" else None
        if user_input:
            definition["enabled"] = user_input["enabled"]
            if previous:
                return self.async_update_and_abort(self._get_entry(), previous, title=definition["name"], data=definition)
            return self._create_proxy(definition)
        return self.async_show_form(
            step_id="review", data_schema=vol.Schema({
                vol.Required("enabled", default=previous.data["enabled"] if previous else False): selector.BooleanSelector(),
                vol.Required("edit_mapping", default=False): selector.BooleanSelector(),
            }),
            description_placeholders={
                "on": review_actions(definition["on"]),
                "off_summary": "\n\n**OFF**\n\n" + review_actions(definition["off"]) if definition["off"] else "",
                "feedback": self._review_feedback(definition),
            },
        )

    def _review_feedback(self, definition):
        if self._guided_mode == "momentary":
            return "Resets after activation"
        sources = [ref["entity_id"] for ref in definition["state_sources"]]
        if not sources:
            return "Follows the switch"
        rule = "All" if definition["aggregation"] == "all" else "Any"
        return rule + " selected devices are on: " + ", ".join(sources)

    def _create_proxy(self, definition):
        key = uuid4().hex
        return self.async_create_entry(
            title=definition["name"], unique_id=key, data=definition,
            description="continue_setup", description_placeholders={"panel": panel_link(key)},
        )

    async def async_step_native(self, user_input=None):
        state = self.hass.states.get(self._source.entity_id)
        supported = capabilities(self.hass, state)
        if user_input and user_input["mode"] == "custom":
            return await self.async_step_virtual()
        if user_input and supported:
            return self._save_native(state)
        return self.async_show_form(
            step_id="native", errors={"base": "unsupported_native"} if user_input else None,
            description_placeholders={
                "entity": self._source.entity_id,
                "type": supported["type"].replace("_", " ").title() if supported else "Unavailable or unsupported",
                "traits": ", ".join(supported["traits"]) if supported else "—",
            },
            data_schema=vol.Schema({
                vol.Required("mode", default="native" if supported else "custom"): selector.SelectSelector({
                    "options": ["native", "custom"] if supported else ["custom"], "translation_key": "mode",
                }),
            }),
        )

    def _save_native(self, state):
        key = "native:" + self._source.id
        if key in subentries(self._get_entry()):
            return self.async_abort(reason="duplicate", description_placeholders={"panel": panel_link(key)})
        return self.async_create_entry(title=state.name, unique_id=key, data={
            "name": state.name, "profile": state.domain, "source": state.entity_id,
            "source_registry_id": self._source.id, "mode": "native", "enabled": True,
        }, description="continue_setup", description_placeholders={"panel": panel_link(key)})

    async def async_step_virtual(self, user_input=None):
        errors = {}
        details = {"action_section": "Actions", "action_path": "—"}
        previous = self._get_reconfigure_subentry() if self.source == "reconfigure" else None
        if user_input is not None:
            definition, error = await validate_proxy(self.hass, user_input, previous.data if previous else None)
            if not error:
                if previous:
                    return self.async_update_and_abort(
                        self._get_entry(), previous, title=definition["name"], data=definition,
                    )
                return self._create_proxy(definition)
            issue = mapping_issue(self.hass, user_input) if error == "unsafe" else None
            if issue:
                errors[issue[0]] = issue[1]
                details = issue_context(issue)
            else:
                errors[{"action_schema_on": "on", "action_schema_off": "off"}.get(error, "base")] = error
        values = user_input if user_input is not None else proxy_values(previous.data) if previous else {}
        if user_input is None and not previous and self._source:
            state = self.hass.states.get(self._source.entity_id)
            if state:
                profile = state.domain if state.domain in PROFILES else "switch"
                values = {"name": state.name + " Bridge", "source": state.entity_id, "profile": profile}
                if state.domain == "automation":
                    values["profile"] = "momentary"
                    values["on"] = [{
                        "action": "automation.trigger", "target": {"entity_id": state.entity_id},
                        "data": {"skip_condition": False},
                    }]
                elif state.domain in {"light", "switch", "fan", "input_boolean"}:
                    values.update({
                        label: [{"action": state.domain + ".turn_" + label, "target": {"entity_id": state.entity_id}}]
                        for label in ("on", "off")
                    })
                    if state.domain == "light":
                        modes = state.attributes.get("supported_color_modes") or set()
                        if brightness_supported(modes):
                            values["brightness_target"] = state.entity_id
                        if color_supported(modes):
                            values["color_target"] = state.entity_id
                        if ColorMode.COLOR_TEMP in modes:
                            values["temperature_target"] = state.entity_id
                    if state.domain == "fan" and state.attributes.get("supported_features", 0) & FanEntityFeature.SET_SPEED:
                        values["speed_target"] = state.entity_id
        return self.async_show_form(
            step_id="virtual", data_schema=vol.Schema(proxy_fields(form_field(values))), errors=errors,
            description_placeholders=details,
        )

    async def async_step_reconfigure(self, user_input=None):
        item = self._get_reconfigure_subentry()
        if item.data.get("guided"):
            self._guided_mode = "momentary" if item.data["profile"] == "momentary" else "routine"
            self._guided_values = proxy_values(item.data)
            if mode := item.data.get("power_mode"):
                self._guided_values["power_mode"] = mode
            return await self.async_step_guided(user_input)
        if item.data.get("mode") != "native":
            return await self.async_step_virtual(user_input)
        source = source_entry(self.hass, item.data)
        if not source:
            return self.async_abort(reason="invalid_source")
        if user_input is not None:
            name = user_input["name"].strip()
            if name:
                return self.async_update_and_abort(
                    self._get_entry(), item, title=name, data_updates={"name": name},
                )
        return self.async_show_form(
            step_id="reconfigure", description_placeholders={"entity": source.entity_id},
            data_schema=vol.Schema({
                form_field({"name": item.title})("name", vol.Required): selector.TextSelector(),
            }), errors={"base": "invalid"} if user_input is not None else None,
        )


class DeviceOptions(config_entries.OptionsFlow):
    """Keep the advanced management form available from the integration gear."""

    async def async_step_init(self, user_input=None):
        devices = {key: item for key, item in subentries(self.config_entry).items() if item.data.get("mode") != "native"}
        errors = {}
        if user_input is not None:
            manager = self.hass.config_entries
            operation = user_input["operation"]
            item = devices.get(user_input.get("device"))
            if operation != "create" and item is None:
                errors["base"] = "invalid"
            elif operation == "delete":
                manager.async_remove_subentry(self.config_entry, item.subentry_id)
            elif operation == "duplicate":
                add_device(self.hass, self.config_entry, uuid4().hex, {
                    **item.data, "name": item.title + " copy", "enabled": False,
                })
            elif operation in {"enable", "disable"}:
                current = item.data
                if operation == "enable" and not validate_hass_sequence(
                    self.hass, current["on"] + current["off"] + list(current.get("adjustments", {}).values()),
                ):
                    errors["base"] = "unsafe"
                else:
                    manager.async_update_subentry(self.config_entry, item, data={
                        **current, "enabled": operation == "enable",
                    })
            else:
                definition, error = await validate_proxy(self.hass, user_input, item.data if item else None)
                if error:
                    errors[{"action_schema_on": "on", "action_schema_off": "off"}.get(error, "base")] = error
                elif item is None:
                    add_device(self.hass, self.config_entry, uuid4().hex, definition)
                else:
                    manager.async_update_subentry(self.config_entry, item, title=definition["name"], data=definition)
            if not errors:
                return self.async_create_entry(title="", data=dict(self.config_entry.options))
        field = form_field(user_input or {})
        return self.async_show_form(step_id="init", errors=errors, data_schema=vol.Schema({
            field("operation", vol.Required, default="create"): selector.SelectSelector({
                "options": ["create", "replace", "duplicate", "enable", "disable", "delete"],
            }),
            field("device"): selector.SelectSelector({"options": [
                {"value": key, "label": item.title} for key, item in devices.items()
            ]}),
            **proxy_fields(field),
        }))

"""Common lifecycle and execution for bridge projections."""
from asyncio import Lock, timeout
from datetime import timedelta

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .actions import validate_hass_sequence
from .devices import subentries
from .state import aggregate_power

COMMAND_RESULTS = DOMAIN + ".command_results"


def add_proxies(entry, add, entity_class, profiles):
    """Add the projections belonging to one platform."""
    for key, item in subentries(entry).items():
        definition = item.data
        if definition.get("mode") != "native" and definition["profile"] in profiles:
            add([entity_class(key, definition)], config_subentry_id=item.subentry_id)


class Proxy(Entity):
    """Base entity with source-driven state and explicit command authorization."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = None
    _attr_entity_registry_visible_default = False

    def __init__(self, key, definition):
        self.definition = definition
        self._attr_unique_id = key
        self._attr_suggested_object_id = f"ghb_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, key)}, name=definition["name"])
        self._source = definition["source"]
        self._feedback = []
        self._field_sources = {}
        self._pulse = False
        self._command_on = False
        self._reset = None
        self._optimistic_value = None
        self._optimistic_reset = None
        self._untrack = None
        self._running = None
        self._lock = Lock()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self._bind_source()
        self.async_on_remove(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed))
        self.async_on_remove(self._cleanup)

    def _bind_source(self):
        if self._untrack:
            self._untrack()
            self._untrack = None
        if registry_id := self.definition.get("source_registry_id"):
            entry = er.async_get(self.hass).entities.get_entry(registry_id)
            self._source = entry.entity_id if entry else None
        self._feedback = []
        registry = er.async_get(self.hass)
        for ref in self.definition.get("state_sources", []):
            if ref["registry_id"]:
                entry = registry.entities.get_entry(ref["registry_id"])
                self._feedback.append(entry.entity_id if entry else None)
            else:
                self._feedback.append(ref["entity_id"])
        self._field_sources = {
            field: self._resolve_reference(ref, registry)
            for field, ref in self.definition.get("feedback", {}).items()
        }
        self._adjustment_targets = {
            field: self._resolve_reference(ref, registry)
            for field, ref in self.definition.get("adjustment_sources", {}).items()
        }
        for field, binding in self.definition.get("adjustments", {}).items():
            self._adjustment_targets.setdefault(field, binding["target"]["entity_id"])
        tracked = {
            entity_id for entity_id in [
                self._source, *self._feedback, *self._field_sources.values(), *self._adjustment_targets.values(),
            ]
            if entity_id
        }
        if self.entity_id in tracked:
            self._feedback = [None]
            self._field_sources = {
                key: None if value == self.entity_id else value for key, value in self._field_sources.items()
            }
            tracked.discard(self.entity_id)
        if tracked:
            self._untrack = async_track_state_change_event(self.hass, tracked, self._source_changed)

    @staticmethod
    def _resolve_reference(ref, registry):
        if registry_id := ref.get("registry_id"):
            entry = registry.entities.get_entry(registry_id)
            return entry.entity_id if entry else None
        return ref["entity_id"]

    @property
    def source_state(self):
        return self.hass.states.get(self._source) if self._source else None

    @property
    def available(self):
        if self.definition.get("optimistic") or self.definition.get("power_mode") == "command":
            return self.definition["enabled"]
        if self.definition["profile"] in {"scene", "momentary"}:
            return self.definition["enabled"]
        if self._feedback:
            return self._aggregate_power() is not None
        state = self.source_state
        return state is not None and state.state not in {STATE_UNAVAILABLE, STATE_UNKNOWN}

    def _aggregate_power(self):
        states = [self.hass.states.get(entity_id) if entity_id else None for entity_id in self._feedback]
        return aggregate_power(
            [state.state if state else None for state in states],
            self.definition.get("aggregation"),
        )

    @property
    def is_on(self):
        if self.definition.get("optimistic"):
            return self._optimistic_value
        if self.definition.get("power_mode") == "command":
            return self._command_on
        if self.definition["profile"] == "momentary":
            return self._pulse
        if self._feedback:
            return self._aggregate_power()
        state = self.source_state
        return state is not None and state.state == STATE_ON

    async def _registry_changed(self, event):
        if event.data.get("action") in {"update", "remove"}:
            self._bind_source()
            self.async_write_ha_state()

    async def _source_changed(self, event):
        self.async_write_ha_state()

    def _cleanup(self):
        self.hass.data.get(COMMAND_RESULTS, {}).pop(self.unique_id, None)
        if self._untrack:
            self._untrack()
        if self._reset:
            self._reset()
        if self._optimistic_reset:
            self._optimistic_reset()

    async def async_will_remove_from_hass(self):
        if self._running is not None:
            await self._running.async_stop()
        await super().async_will_remove_from_hass()

    async def _execute(self, command):
        await self._run_sequence(self.definition[command])

    def adjustment_state(self, field):
        """Use the selected control target for feedback if it has its own entity."""
        binding = self.definition.get("adjustments", {}).get(field)
        if not binding:
            return None
        entity_id = self._adjustment_targets.get(field, binding["target"]["entity_id"])
        return self.hass.states.get(entity_id) if entity_id else None

    def adjustment_value(self, field):
        state = self.adjustment_state(field)
        return state.attributes.get(field) if state and state.state not in {STATE_UNAVAILABLE, STATE_UNKNOWN} else None

    async def _adjust(self, settings):
        bindings = self.definition.get("adjustments", {})
        commands = {}
        for field, value in settings.items():
            if field not in bindings:
                raise HomeAssistantError(f"No bridge mapping for {field}")
            binding = bindings[field]
            target = self._adjustment_targets.get(field, binding["target"]["entity_id"])
            if not target:
                raise HomeAssistantError("The adjustment target is no longer available")
            action = binding["action"]
            command = commands.setdefault((action, target), {
                "action": action, "target": {"entity_id": target}, "data": {},
            })
            command["data"][field] = value
        await self._run_sequence(list(commands.values()))

    async def _run_sequence(self, sequence):
        if not self.definition["enabled"] or not self.available:
            self._record_result("unavailable")
            raise HomeAssistantError("Bridge command is disabled or unavailable")
        if self._lock.locked():
            self._record_result("busy")
            raise HomeAssistantError("Bridge device is busy")
        async with self._lock:
            if not sequence or not validate_hass_sequence(self.hass, sequence):
                self._record_result("needs_review")
                raise HomeAssistantError("Bridge action requires review")
            try:
                sequence = await async_validate_actions_config(self.hass, sequence)
                self._running = Script(self.hass, sequence, self.name or self.entity_id, DOMAIN)
                async with timeout(30):
                    await self._running.async_run(context=self._context)
            except TimeoutError as err:
                await self._running.async_stop()
                self._record_result("timed_out")
                raise HomeAssistantError("Bridge command timed out. Check the source before retrying.") from err
            except Exception:
                self._record_result("failed")
                raise
            else:
                self._record_result("completed")
            finally:
                self._running = None

    def _record_result(self, result):
        self.hass.data.setdefault(COMMAND_RESULTS, {})[self.unique_id] = {
            "result": result, "at": dt_util.utcnow().isoformat(),
        }

    async def async_turn_on(self, **kwargs):
        if kwargs:
            raise HomeAssistantError("This device has no mapped adjustment controls")
        if self.definition["profile"] == "momentary" and self._pulse:
            return
        await self._execute("on")
        if self.definition.get("power_mode") == "command":
            self._command_on = True
            self.async_write_ha_state()
        if self.definition.get("optimistic"):
            self._record_command_state(True)
        if self.definition["profile"] == "momentary":
            self._pulse = True
            self.async_write_ha_state()
            self._reset = async_call_later(self.hass, timedelta(seconds=1), self._clear_pulse)

    async def async_turn_off(self, **kwargs):
        if self.definition["profile"] == "momentary":
            if self._reset:
                self._reset()
            self._clear_pulse(None)
            return
        await self._execute("off")
        if self.definition.get("power_mode") == "command":
            self._command_on = False
            self.async_write_ha_state()
        if self.definition.get("optimistic"):
            self._record_command_state(False)

    async def async_activate(self, **kwargs):
        await self._execute("on")

    @callback
    def _clear_pulse(self, _now):
        self._reset = None
        self._pulse = False
        self.async_write_ha_state()

    @callback
    def _record_command_state(self, value):
        if self._optimistic_reset:
            self._optimistic_reset()
        self._optimistic_value = value
        self._optimistic_reset = async_call_later(self.hass, 30, self._expire_command_state)
        self.async_write_ha_state()

    @callback
    def _expire_command_state(self, _now):
        self._optimistic_reset = None
        self._optimistic_value = None
        self.async_write_ha_state()

"""Constrained direct mirrors for advanced profiles."""
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .mapping import transform_feedback, valid_arguments
from .proxy import Proxy

MIRROR_DOMAINS = frozenset({"cover", "climate", "humidifier", "select", "media_player", "vacuum"})
SAFE_COVER_CLASSES = frozenset({"awning", "blind", "curtain", "shade", "shutter"})
TRUSTED_MIRROR_PLATFORMS = frozenset({"zha", "zwave_js", "hue", "esphome", "matter", "roborock", "sonos", "cast", "shelly"})


def eligible(profile, platform, device_class):
    """Permit reviewed domains without disguising access or security devices."""
    return (
        profile in MIRROR_DOMAINS
        and platform in TRUSTED_MIRROR_PLATFORMS
        and (profile != "cover" or device_class in SAFE_COVER_CLASSES)
    )


class Mirror(Proxy):
    """Forward a fixed set of same-domain native actions to the reviewed source."""

    @property
    def underlying_attributes(self):
        state = self.source_state
        attrs = dict(state.attributes) if state else {}
        attrs.update({key: value for key, value in self._mapped_feedback().items() if key != "state"})
        return attrs

    def _mapped_feedback(self):
        output = {}
        for field, binding in self.definition.get("feedback", {}).items():
            entity_id = self._field_sources.get(field)
            state = self.hass.states.get(entity_id) if entity_id else None
            if state is None or state.state in {"unknown", "unavailable"}:
                output[field] = None
                continue
            attribute = binding["attribute"]
            raw = state.attributes.get(attribute) if attribute else state.state
            try:
                output[field] = transform_feedback(field, binding, raw)
            except (ValueError, TypeError):
                output[field] = None
        return output

    @property
    def available(self):
        return super().available and all(value is not None for value in self._mapped_feedback().values())

    @property
    def projected_state(self):
        return self._mapped_feedback().get("state", self.source_state.state if self.source_state else None)

    @property
    def is_on(self):
        return self.projected_state == "on"

    @property
    def underlying_features(self):
        return self.underlying_attributes.get("supported_features", 0)

    async def forward(self, action, **data):
        profile = self.definition["profile"]
        registry = er.async_get(self.hass)
        binding = self.definition.get("command_targets", {}).get(action)
        entity_id = self._resolve_reference(binding, registry) if binding else self._source
        entry = registry.async_get(entity_id) if entity_id else None
        target = self.hass.states.get(entity_id) if entity_id else None
        if (
            not self.definition["enabled"] or not self.available or entry is None or target is None
            or target.state in {"unavailable", "unknown"}
            or not entry.entity_id.startswith(profile + ".")
            or not eligible(profile, entry.platform, target.attributes.get("device_class"))
            or not valid_arguments(profile, action, data)
        ):
            raise HomeAssistantError("Bridge source is unavailable or needs review")
        if self._lock.locked():
            raise HomeAssistantError("Bridge device is busy")
        async with self._lock:
            await self.hass.services.async_call(
                profile, action, {**data, "entity_id": entry.entity_id},
                blocking=True, context=self._context,
            )

"""Bridge fan projection."""
from homeassistant.components.fan import FanEntity, FanEntityFeature

from .proxy import Proxy, add_proxies


class BridgeEntity(Proxy, FanEntity):
    """Fan with optional percentage mapping."""

    @property
    def supported_features(self):
        features = FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
        if "percentage" in self.definition.get("adjustments", {}):
            features |= FanEntityFeature.SET_SPEED
        return features

    @property
    def percentage(self):
        return self.source_state.attributes.get("percentage") if self.source_state else None

    async def async_set_percentage(self, percentage):
        if percentage == 0:
            await self.async_turn_off()
        else:
            await self._adjust({"percentage": percentage})

    async def async_turn_on(self, percentage=None, preset_mode=None, **kwargs):
        if preset_mode is not None or kwargs:
            await super().async_turn_on(preset_mode=preset_mode, **kwargs)
        elif percentage is not None:
            await self.async_set_percentage(percentage)
        else:
            await super().async_turn_on()


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"fan"})

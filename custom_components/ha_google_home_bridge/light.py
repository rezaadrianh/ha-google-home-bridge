"""Bridge light projection."""
from homeassistant.components.light import ColorMode, LightEntity

from .proxy import Proxy, add_proxies


class BridgeEntity(Proxy, LightEntity):
    """Light with explicitly bound brightness and RGB controls."""

    @property
    def supported_color_modes(self):
        adjustments = self.definition.get("adjustments", {})
        if "rgb_color" in adjustments:
            return {ColorMode.RGB}
        if "brightness" in adjustments:
            return {ColorMode.BRIGHTNESS}
        return {ColorMode.ONOFF}

    @property
    def color_mode(self):
        return next(iter(self.supported_color_modes))

    @property
    def brightness(self):
        return self.source_state.attributes.get("brightness") if self.source_state else None

    @property
    def rgb_color(self):
        value = self.source_state.attributes.get("rgb_color") if self.source_state else None
        return tuple(value) if value else None

    async def async_turn_on(self, **kwargs):
        if kwargs:
            await self._adjust(kwargs)
        else:
            await super().async_turn_on()


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"light"})

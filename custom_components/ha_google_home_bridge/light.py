"""Bridge light projection."""
from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.exceptions import HomeAssistantError

from .proxy import Proxy, add_proxies


class BridgeEntity(Proxy, LightEntity):
    """Light with explicitly bound brightness, RGB, and Kelvin controls."""

    @property
    def supported_color_modes(self):
        adjustments = self.definition.get("adjustments", {})
        modes = {mode for field, mode in (
            ("rgb_color", ColorMode.RGB), ("color_temp_kelvin", ColorMode.COLOR_TEMP)
        ) if field in adjustments}
        if modes:
            return modes
        if "brightness" in adjustments:
            return {ColorMode.BRIGHTNESS}
        return {ColorMode.ONOFF}

    @property
    def color_mode(self):
        modes = self.supported_color_modes
        if len(modes) == 1:
            return next(iter(modes))
        source = self.adjustment_state("color_temp_kelvin")
        return ColorMode.COLOR_TEMP if source and source.attributes.get("color_mode") == ColorMode.COLOR_TEMP else ColorMode.RGB

    @property
    def brightness(self):
        return self.adjustment_value("brightness")

    @property
    def rgb_color(self):
        value = self.adjustment_value("rgb_color")
        return tuple(value) if value else None

    @property
    def color_temp_kelvin(self):
        return self.adjustment_value("color_temp_kelvin")

    @property
    def min_color_temp_kelvin(self):
        source = self.adjustment_state("color_temp_kelvin")
        return source.attributes.get("min_color_temp_kelvin", 2000) if source else 2000

    @property
    def max_color_temp_kelvin(self):
        source = self.adjustment_state("color_temp_kelvin")
        return source.attributes.get("max_color_temp_kelvin", 6500) if source else 6500

    async def async_turn_on(self, **kwargs):
        if "color_temp_kelvin" in kwargs and not (
            self.min_color_temp_kelvin <= kwargs["color_temp_kelvin"] <= self.max_color_temp_kelvin
        ):
            raise HomeAssistantError("Color temperature is outside the mapped light's range")
        if kwargs.get("brightness") == 0:
            await self.async_turn_off()
        elif kwargs:
            await self._adjust(kwargs)
        else:
            await super().async_turn_on()


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"light"})

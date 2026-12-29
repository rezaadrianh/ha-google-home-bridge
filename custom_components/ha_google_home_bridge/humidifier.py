"""Native mirror for reviewed humidifier entities."""
from homeassistant.components.humidifier import HumidifierEntity, HumidifierEntityFeature

from .mirror import Mirror
from .proxy import add_proxies


class BridgeEntity(Mirror, HumidifierEntity):
    """Mirror source state and forward the supported native commands."""

    @property
    def device_class(self):
        return self.underlying_attributes.get("device_class")

    @property
    def supported_features(self):
        flags = HumidifierEntityFeature.MODES
        return flags & self.underlying_features

    @property
    def target_humidity(self):
        attrs = self.underlying_attributes
        return attrs.get('humidity')

    @property
    def current_humidity(self):
        attrs = self.underlying_attributes
        return attrs.get('current_humidity')

    @property
    def available_modes(self):
        attrs = self.underlying_attributes
        return attrs.get('available_modes', [])

    @property
    def mode(self):
        attrs = self.underlying_attributes
        return attrs.get('mode')

    @property
    def min_humidity(self):
        attrs = self.underlying_attributes
        return attrs.get('min_humidity', super().min_humidity)

    @property
    def max_humidity(self):
        attrs = self.underlying_attributes
        return attrs.get('max_humidity', super().max_humidity)

    async def async_turn_on(self, **kwargs):
        await self.forward("turn_on")

    async def async_turn_off(self, **kwargs):
        await self.forward("turn_off")

    async def async_set_humidity(self, humidity, **kwargs):
        await self.forward("set_humidity", humidity=humidity)

    async def async_set_mode(self, mode, **kwargs):
        await self.forward("set_mode", mode=mode)


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"humidifier"})

"""Native mirror for reviewed climate entities."""
from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature

from .mirror import Mirror
from .proxy import add_proxies


class BridgeEntity(Mirror, ClimateEntity):
    """Mirror source state and forward the supported native commands."""

    @property
    def supported_features(self):
        flags = ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
        return flags & self.underlying_features

    @property
    def hvac_mode(self):
        return self.projected_state

    @property
    def hvac_modes(self):
        attrs = self.underlying_attributes
        return attrs.get('hvac_modes', [])

    @property
    def target_temperature(self):
        attrs = self.underlying_attributes
        return attrs.get('temperature')

    @property
    def target_temperature_low(self):
        return self.underlying_attributes.get("target_temp_low")

    @property
    def target_temperature_high(self):
        return self.underlying_attributes.get("target_temp_high")

    @property
    def current_temperature(self):
        attrs = self.underlying_attributes
        return attrs.get('current_temperature')

    @property
    def temperature_unit(self):
        return self.hass.config.units.temperature_unit

    @property
    def min_temp(self):
        attrs = self.underlying_attributes
        return attrs.get('min_temp', super().min_temp)

    @property
    def max_temp(self):
        attrs = self.underlying_attributes
        return attrs.get('max_temp', super().max_temp)

    @property
    def target_temperature_step(self):
        attrs = self.underlying_attributes
        return attrs.get('target_temp_step')

    async def async_set_hvac_mode(self, hvac_mode, **kwargs):
        await self.forward("set_hvac_mode", hvac_mode=hvac_mode)

    async def async_set_temperature(self, **kwargs):
        payload = {field: kwargs[field] for field in (
            "temperature", "target_temp_low", "target_temp_high", "hvac_mode"
        ) if field in kwargs}
        await self.forward("set_temperature", **payload)


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"climate"})

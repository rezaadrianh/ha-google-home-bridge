"""Bridge sensor projection."""
from math import isfinite

from homeassistant.components.sensor import SensorEntity

from .proxy import Proxy, add_proxies


class BridgeEntity(Proxy, SensorEntity):
    """Native sensor proxy."""

    @property
    def native_value(self):
        state = self.source_state
        if state and self.available:
            return float(state.state)

    @property
    def available(self):
        if not super().available:
            return False
        try:
            return isfinite(float(self.source_state.state)) and self.device_class in {
                "temperature", "humidity", "aqi", "carbon_dioxide", "carbon_monoxide",
                "pm10", "pm25", "volatile_organic_compounds",
            }
        except ValueError:
            return False

    @property
    def device_class(self):
        return self.source_state.attributes.get("device_class") if self.source_state else None

    @property
    def native_unit_of_measurement(self):
        return self.source_state.attributes.get("unit_of_measurement") if self.source_state else None


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up sensor projections."""
    add_proxies(entry, async_add_entities, BridgeEntity, ["sensor"])

"""Bridge binary_sensor projection."""
from homeassistant.components.binary_sensor import BinarySensorEntity

from .proxy import Proxy, add_proxies


class BridgeEntity(Proxy, BinarySensorEntity):
    """Native binary_sensor proxy."""

    @property
    def device_class(self):
        state = self.source_state
        return state.attributes.get("device_class") if state else None


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up binary_sensor projections."""
    add_proxies(entry, async_add_entities, BridgeEntity, ["binary_sensor"])

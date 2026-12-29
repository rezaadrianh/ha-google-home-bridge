"""Bridge switch projection."""
from homeassistant.components.switch import SwitchEntity

from .proxy import Proxy, add_proxies


class BridgeEntity(Proxy, SwitchEntity):
    """Native switch proxy."""

    @property
    def device_class(self):
        return "outlet" if self.definition["profile"] == "outlet" else "switch"


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up switch projections."""
    add_proxies(entry, async_add_entities, BridgeEntity, ["switch","outlet","momentary"])

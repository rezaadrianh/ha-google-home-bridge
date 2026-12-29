"""Bridge scene projection."""
from homeassistant.components.scene import Scene

from .proxy import Proxy, add_proxies


class BridgeEntity(Proxy, Scene):
    """Native scene proxy."""



async def async_setup_entry(hass, entry, async_add_entities):
    """Set up scene projections."""
    add_proxies(entry, async_add_entities, BridgeEntity, ["scene"])

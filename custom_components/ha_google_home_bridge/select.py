"""Native mirror for reviewed select entities."""
from homeassistant.components.select import SelectEntity

from .mirror import Mirror
from .proxy import add_proxies


class BridgeEntity(Mirror, SelectEntity):
    """Mirror source state and forward the supported native commands."""

    @property
    def current_option(self):
        return self.projected_state

    @property
    def options(self):
        attrs = self.underlying_attributes
        return attrs.get('options', [])

    async def async_select_option(self, option, **kwargs):
        await self.forward("select_option", option=option)


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"select"})

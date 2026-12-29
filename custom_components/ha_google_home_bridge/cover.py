"""Native mirror for reviewed cover entities."""
from homeassistant.components.cover import CoverEntity, CoverEntityFeature

from .mirror import Mirror
from .proxy import add_proxies


class BridgeEntity(Mirror, CoverEntity):
    """Mirror source state and forward the supported native commands."""

    @property
    def device_class(self):
        return self.underlying_attributes.get("device_class")

    @property
    def supported_features(self):
        flags = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP | CoverEntityFeature.SET_POSITION
        return flags & self.underlying_features

    @property
    def is_closed(self):
        return self.projected_state == 'closed'

    @property
    def current_cover_position(self):
        attrs = self.underlying_attributes
        return attrs.get('current_position')

    @property
    def is_opening(self):
        return self.projected_state == 'opening'

    @property
    def is_closing(self):
        return self.projected_state == 'closing'

    async def async_open_cover(self, **kwargs):
        await self.forward("open_cover")

    async def async_close_cover(self, **kwargs):
        await self.forward("close_cover")

    async def async_stop_cover(self, **kwargs):
        await self.forward("stop_cover")

    async def async_set_cover_position(self, **kwargs):
        await self.forward("set_cover_position", position=kwargs['position'])


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"cover"})

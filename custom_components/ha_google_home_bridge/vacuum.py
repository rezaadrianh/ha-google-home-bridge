"""Native mirror for reviewed vacuum entities."""
from homeassistant.components.vacuum import StateVacuumEntity, VacuumEntityFeature

from .mirror import Mirror
from .proxy import add_proxies


class BridgeEntity(Mirror, StateVacuumEntity):
    """Mirror source state and forward the supported native commands."""

    @property
    def supported_features(self):
        flags = VacuumEntityFeature.START | VacuumEntityFeature.STOP | VacuumEntityFeature.PAUSE | VacuumEntityFeature.RETURN_HOME | VacuumEntityFeature.LOCATE
        return flags & self.underlying_features

    @property
    def activity(self):
        return self.projected_state

    async def async_start(self, **kwargs):
        await self.forward("start")

    async def async_stop(self, **kwargs):
        await self.forward("stop")

    async def async_pause(self, **kwargs):
        await self.forward("pause")

    async def async_return_to_base(self, **kwargs):
        await self.forward("return_to_base")

    async def async_locate(self, **kwargs):
        await self.forward("locate")


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"vacuum"})

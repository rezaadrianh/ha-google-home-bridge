"""Native mirror for reviewed media_player entities."""
from homeassistant.components.media_player import MediaPlayerEntity, MediaPlayerEntityFeature

from .mirror import Mirror
from .proxy import add_proxies


class BridgeEntity(Mirror, MediaPlayerEntity):
    """Mirror source state and forward the supported native commands."""

    @property
    def device_class(self):
        return self.underlying_attributes.get("device_class")

    @property
    def supported_features(self):
        flags = MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF | MediaPlayerEntityFeature.VOLUME_SET | MediaPlayerEntityFeature.VOLUME_MUTE | MediaPlayerEntityFeature.PLAY | MediaPlayerEntityFeature.PAUSE | MediaPlayerEntityFeature.SELECT_SOURCE
        return flags & self.underlying_features

    @property
    def state(self):
        return self.projected_state

    @property
    def volume_level(self):
        attrs = self.underlying_attributes
        return attrs.get('volume_level')

    @property
    def is_volume_muted(self):
        attrs = self.underlying_attributes
        return attrs.get('is_volume_muted')

    @property
    def source(self):
        attrs = self.underlying_attributes
        return attrs.get('source')

    @property
    def source_list(self):
        attrs = self.underlying_attributes
        return attrs.get('source_list', [])

    async def async_turn_on(self, **kwargs):
        await self.forward("turn_on")

    async def async_turn_off(self, **kwargs):
        await self.forward("turn_off")

    async def async_set_volume_level(self, volume, **kwargs):
        await self.forward("volume_set", volume_level=volume)

    async def async_mute_volume(self, mute, **kwargs):
        await self.forward("volume_mute", is_volume_muted=mute)

    async def async_media_play(self, **kwargs):
        await self.forward("media_play")

    async def async_media_pause(self, **kwargs):
        await self.forward("media_pause")

    async def async_select_source(self, source, **kwargs):
        await self.forward("select_source", source=source)


async def async_setup_entry(hass, entry, async_add_entities):
    add_proxies(entry, async_add_entities, BridgeEntity, {"media_player"})

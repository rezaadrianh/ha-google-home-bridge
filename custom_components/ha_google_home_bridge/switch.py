"""Bridge switch projection."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON
from homeassistant.helpers.restore_state import RestoreEntity

from .proxy import Proxy, add_proxies


class BridgeEntity(Proxy, SwitchEntity, RestoreEntity):
    """Native switch proxy."""

    @property
    def device_class(self):
        return "outlet" if self.definition["profile"] == "outlet" else "switch"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        if self.definition.get("power_mode") == "command":
            last_state = await self.async_get_last_state()
            self._command_on = bool(last_state and last_state.state == STATE_ON)


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up switch projections."""
    add_proxies(entry, async_add_entities, BridgeEntity, ["switch","outlet","momentary"])

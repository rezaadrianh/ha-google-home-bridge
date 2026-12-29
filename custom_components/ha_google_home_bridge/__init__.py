"""Native Home Assistant virtual devices."""
from homeassistant.const import Platform

DOMAIN = "ha_google_home_bridge"
PLATFORMS = [
    Platform.SWITCH, Platform.LIGHT, Platform.FAN, Platform.SCENE, Platform.SENSOR,
    Platform.BINARY_SENSOR, Platform.COVER, Platform.CLIMATE, Platform.HUMIDIFIER,
    Platform.SELECT, Platform.MEDIA_PLAYER, Platform.VACUUM,
]


async def async_setup_entry(hass, entry):
    """Set up proxy platforms."""
    from . import panel

    await panel.async_register(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await panel.async_show(hass)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    """Remove proxy platforms and their listeners."""
    from . import panel

    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    panel.hide(hass)
    return True

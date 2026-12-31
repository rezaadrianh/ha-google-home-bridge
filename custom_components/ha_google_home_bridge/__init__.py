"""Native Home Assistant virtual devices."""
from asyncio import sleep
import logging

from homeassistant.const import Platform
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

DOMAIN = "ha_google_home_bridge"
_LOGGER = logging.getLogger(__name__)
RELOADS = DOMAIN + ".pending_reloads"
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
    panel.listen_for_google_commands(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass, entry):
    pending = hass.data.setdefault(RELOADS, set())
    if entry.entry_id in pending:
        return
    pending.add(entry.entry_id)
    try:
        await sleep(0)
        hass.config_entries.async_schedule_reload(entry.entry_id)
    finally:
        pending.discard(entry.entry_id)


async def async_migrate_entry(hass, entry):
    """Upgrade RC4 definitions and keep the original registry identities."""
    from .devices import migrate_devices

    if entry.version == 1:
        try:
            migrate_devices(hass, entry)
        except (ValueError, KeyError, HomeAssistantError):
            _LOGGER.error("Bridge migration needs attention. Restore the pre-upgrade HA backup or resolve the conflicting registry entry and retry")
            ir.async_create_issue(
                hass, DOMAIN, "migration_failed", is_fixable=False, severity=ir.IssueSeverity.ERROR,
                translation_key="migration_failed",
            )
            return False
        ir.async_delete_issue(hass, DOMAIN, "migration_failed")
    return entry.version == 2


async def async_unload_entry(hass, entry):
    """Remove proxy platforms and their listeners."""
    from . import panel

    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    panel.hide(hass)
    return True

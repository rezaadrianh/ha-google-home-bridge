"""Config subentries and registry identity for devices managed by the bridge."""

from types import MappingProxyType

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import device_registry as dr, entity_registry as er

from . import DOMAIN

SUBENTRY_TYPE = "device"


def subentries(entry):
    """Index managed devices by their stable key."""
    return {
        item.unique_id: item
        for item in entry.subentries.values()
        if item.subentry_type == SUBENTRY_TYPE and item.unique_id
    }


def definitions(entry):
    """Return saved device definitions without copying their nested configuration."""
    return {key: item.data for key, item in subentries(entry).items()}


def add_device(hass, entry, key, definition):
    """Register one bridge device or reference to a native entity."""
    item = ConfigSubentry(
        data=MappingProxyType(dict(definition)),
        subentry_type=SUBENTRY_TYPE,
        title=definition["name"],
        unique_id=key,
    )
    hass.config_entries.async_add_subentry(entry, item)
    return item


def source_entry(hass, definition):
    """Resolve the saved registry identity, even after the source was renamed."""
    registry = er.async_get(hass)
    if identifier := definition.get("source_registry_id"):
        return registry.entities.get_entry(identifier)
    if entity_id := definition.get("source"):
        return registry.async_get(entity_id)
    return None


def exported_entity(hass, entry, key, definition):
    """Resolve the exact entity exported by a native reference or a proxy."""
    if definition.get("mode") == "native":
        return source_entry(hass, definition)
    registry = er.async_get(hass)
    profile = definition["profile"]
    domain = "switch" if profile in {"switch", "outlet", "momentary"} else profile
    entity_id = registry.async_get_entity_id(domain, DOMAIN, key)
    item = registry.async_get(entity_id) if entity_id else None
    return item if item and item.config_entry_id == entry.entry_id else None


def migrate_devices(hass, entry):
    """Attach legacy devices to subentries without deleting registry records."""
    saved = entry.options.get("devices", {})
    existing = subentries(entry)
    for key, definition in saved.items():
        if not isinstance(key, str) or not isinstance(definition, dict) or not definition.get("name"):
            raise ValueError("Invalid saved device")
        if key in existing and dict(existing[key].data) != definition:
            raise ValueError("Existing subentry conflicts with a saved device")
    dev_reg, ent_reg = dr.async_get(hass), er.async_get(hass)
    entities = {
        item.unique_id: item
        for item in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    }
    devices = {key: dev_reg.async_get_device(identifiers={(DOMAIN, key)}) for key in saved}
    if any(device and device.config_entry_id != entry.entry_id for device in devices.values()):
        raise ValueError("Existing registry device belongs to another integration entry")
    for key, definition in saved.items():
        item = existing.get(key) or add_device(hass, entry, key, definition)
        # Core removes entities still attached to the old subentry when moving
        # the device. Migrate its entity before moving the device itself.
        if (entity := entities.get(key)) and entity.config_subentry_id != item.subentry_id:
            ent_reg.async_update_entity(entity.entity_id, config_subentry_id=item.subentry_id)
        if (device := devices[key]) and device.config_subentry_id != item.subentry_id:
            dev_reg.async_update_device(device.id, new_config_subentry_id=item.subentry_id)
    options = dict(entry.options)
    options.pop("devices", None)
    hass.config_entries.async_update_entry(entry, version=2, options=options)

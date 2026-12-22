"""Lidl Coupons: activates your Lidl Plus coupons."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_AUTO_ACTIVATE, CONF_EXCHANGE, DOMAIN
from .coordinator import (
    LidlConfigEntry,
    LidlCoordinator,
    async_delete_issues,
    async_forget_trouble,
)

PLATFORMS = [
    Platform.BUTTON,
    Platform.IMAGE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TODO,
]


async def async_setup_entry(hass: HomeAssistant, entry: LidlConfigEntry) -> bool:
    """Set up from a config entry."""
    coordinator = LidlCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    if not coordinator.is_on(CONF_EXCHANGE):
        registry = er.async_get(hass)
        for platform, key in ((Platform.SELECT, "reward"), (Platform.BUTTON, "exchange")):
            unique_id = f"{entry.entry_id}_{key}"
            if entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id):
                registry.async_remove(entity_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    todo = coordinator.to_activate(coordinator.data.coupons)
    if todo and coordinator.is_on(CONF_AUTO_ACTIVATE):
        # Many coupons take a while, so do not keep Home Assistant waiting.
        entry.async_create_background_task(
            hass, coordinator.async_refresh(), "lidl_coupons_activate"
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LidlConfigEntry) -> bool:
    """Unload a config entry."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        async_forget_trouble(hass, entry)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: LidlConfigEntry) -> None:
    """Leave nothing behind."""
    async_forget_trouble(hass, entry)
    async_delete_issues(hass)

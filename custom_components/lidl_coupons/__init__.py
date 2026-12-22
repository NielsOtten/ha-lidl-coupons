"""Lidl Coupons: activates your Lidl Plus coupons."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import CONF_AUTO_ACTIVATE
from .coordinator import LidlConfigEntry, LidlCoordinator

PLATFORMS = [Platform.BUTTON, Platform.SELECT, Platform.SENSOR, Platform.SWITCH]


async def async_setup_entry(hass: HomeAssistant, entry: LidlConfigEntry) -> bool:
    """Set up from a config entry."""
    coordinator = LidlCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if coordinator.data.available and coordinator.is_on(CONF_AUTO_ACTIVATE):
        # Many coupons take a while, so do not keep Home Assistant waiting.
        entry.async_create_background_task(
            hass, coordinator.async_refresh(), "lidl_coupons_activate"
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LidlConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

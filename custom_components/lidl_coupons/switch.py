"""Switches: activate coupons automatically, and fetch receipts and points."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_AUTO_ACTIVATE, CONF_POINTS, CONF_RECEIPTS
from .coordinator import LidlConfigEntry
from .entity import LidlEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    async_add_entities(
        LidlSwitch(entry.runtime_data, key)
        for key in (CONF_AUTO_ACTIVATE, CONF_RECEIPTS, CONF_POINTS)
    )


class LidlSwitch(LidlEntity, SwitchEntity):
    """A setting that is on or off."""

    @property
    def available(self) -> bool:
        """The setting also works when Lidl is unreachable."""
        return True

    @property
    def is_on(self) -> bool:
        """Return the setting."""
        if self._attr_translation_key == CONF_RECEIPTS:
            return self.coordinator.receipts_on
        if self._attr_translation_key == CONF_POINTS:
            return self.coordinator.points_on
        return self.coordinator.auto_activate

    def _save(self, value: bool) -> None:
        entry = self.coordinator.config_entry
        self.hass.config_entries.async_update_entry(
            entry, options={**entry.options, self._attr_translation_key: value}
        )
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on, and use it straight away."""
        self._save(True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off. Receipts or points already read are dropped at once."""
        self._save(False)
        if self._attr_translation_key != CONF_AUTO_ACTIVATE:
            self.coordinator.stopped(self._attr_translation_key)

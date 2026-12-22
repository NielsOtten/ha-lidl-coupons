"""Buttons: activate all coupons now, and exchange points for the chosen reward."""

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_EXCHANGE
from .coordinator import LidlConfigEntry
from .entity import LidlEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    async_add_entities([LidlButton(entry.runtime_data, "activate")])
    if entry.runtime_data.is_on(CONF_EXCHANGE):
        async_add_entities([LidlExchangeButton(entry.runtime_data, "exchange")])


class LidlButton(LidlEntity, ButtonEntity):
    """Activate now."""

    async def async_press(self) -> None:
        """Handle the press."""
        await self.coordinator.async_activate_now()


class LidlExchangeButton(LidlEntity, ButtonEntity):
    """Exchange points. Only usable right after a reward was chosen."""

    @property
    def available(self) -> bool:
        """Return whether a reward is chosen."""
        return super().available and self.coordinator.chosen_reward is not None

    async def async_press(self) -> None:
        """Handle the press."""
        await self.coordinator.async_exchange()

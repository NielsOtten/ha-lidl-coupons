"""Button: activate all coupons now."""

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LidlConfigEntry
from .entity import LidlEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button."""
    async_add_entities([LidlButton(entry.runtime_data, "activate")])


class LidlButton(LidlEntity, ButtonEntity):
    """Activate now."""

    async def async_press(self) -> None:
        """Handle the press."""
        await self.coordinator.async_activate_now()

"""Select: the reward to exchange points for. Choosing alone costs nothing."""

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LidlConfigEntry
from .entity import LidlEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the select."""
    async_add_entities([LidlRewardSelect(entry.runtime_data, "reward")])


class LidlRewardSelect(LidlEntity, SelectEntity):
    """The chosen reward. The choice is dropped after a few minutes."""

    _unrecorded_attributes = frozenset({"options"})

    @property
    def available(self) -> bool:
        """Return whether points are fetched."""
        return super().available and self.coordinator.data.points is not None

    @property
    def options(self) -> list[str]:
        """Return the rewards that can be exchanged now."""
        points = self.coordinator.data.points
        return list(points.options()) if points else []

    @property
    def current_option(self) -> str | None:
        """Return the choice."""
        chosen = self.coordinator.chosen
        return chosen if chosen in self.options else None

    async def async_select_option(self, option: str) -> None:
        """Remember the choice."""
        self.coordinator.choose(option)

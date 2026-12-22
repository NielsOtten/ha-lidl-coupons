"""Select: the reward to exchange points for. Choosing alone costs nothing."""

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_EXCHANGE, CONF_POINTS
from .coordinator import LidlConfigEntry
from .entity import LidlPartEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the select."""
    if entry.runtime_data.is_on(CONF_EXCHANGE):
        async_add_entities([LidlRewardSelect(entry.runtime_data, "reward")])


class LidlRewardSelect(LidlPartEntity, SelectEntity):
    """The chosen reward. The choice is dropped after a few minutes."""

    _unrecorded_attributes = frozenset({"options"})
    _part = CONF_POINTS

    @property
    def options(self) -> list[str]:
        """Return the rewards that can be exchanged now."""
        return list(self.part.options()) if self.part else []

    @property
    def current_option(self) -> str | None:
        """Return the choice."""
        chosen = self.coordinator.chosen_reward
        if not chosen:
            return None
        options = self.part.options().items()
        return next((label for label, reward in options if reward == chosen), None)

    async def async_select_option(self, option: str) -> None:
        """Remember the choice."""
        self.coordinator.choose(option)

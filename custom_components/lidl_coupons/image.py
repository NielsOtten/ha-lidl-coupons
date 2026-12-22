"""Image: the Lidl Plus card as a QR code, to scan at the checkout."""

import io

import pyqrcode

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_CARD
from .coordinator import LidlConfigEntry, LidlCoordinator
from .entity import LidlPartEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the card."""
    async_add_entities([LidlCardImage(hass, entry.runtime_data)])


class LidlCardImage(LidlPartEntity, ImageEntity):
    """The card. Its number is only in the picture, not in the state or attributes."""

    _part = CONF_CARD
    _attr_content_type = "image/svg+xml"

    def __init__(self, hass: HomeAssistant, coordinator: LidlCoordinator) -> None:
        LidlPartEntity.__init__(self, coordinator, "card")
        ImageEntity.__init__(self, hass)
        self._shown: str | None = None
        self._follow()

    @callback
    def _follow(self) -> None:
        """Tell Home Assistant when there is another picture."""
        if self.part != self._shown:
            self._shown = self.part
            self._attr_image_last_updated = dt_util.utcnow()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._follow()
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        """Draw the QR code. The white border is needed for scanning in dark mode."""
        if not self.part:
            return None
        picture = io.BytesIO()
        pyqrcode.create(self.part, error="M").svg(
            picture, scale=8, background="#fff", quiet_zone=4
        )
        return picture.getvalue()

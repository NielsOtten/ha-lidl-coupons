"""Sensors for coupons, receipts, points and offers."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import LidlConfigEntry, LidlCoordinator
from .entity import LidlEntity
from .receipts import Receipts


RECEIPT_VALUES: dict[str, Callable[[Receipts], float]] = {
    "last_receipt": lambda receipts: receipts.last_total,
    "spent_this_month": lambda receipts: receipts.month_spent,
    "saved_this_month": lambda receipts: receipts.month_saved,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(
        LidlSensor(entry.runtime_data, key) for key in ("active", "available")
    )
    async_add_entities(
        LidlReceiptSensor(entry.runtime_data, key, value)
        for key, value in RECEIPT_VALUES.items()
    )
    async_add_entities(
        [
            LidlPointsSensor(entry.runtime_data, "points"),
            LidlRewardsSensor(entry.runtime_data, "rewards"),
            LidlOffersSensor(entry.runtime_data, "offers"),
        ]
    )


class LidlSensor(LidlEntity, SensorEntity):
    """Number of coupons, with their names as attribute."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"coupons"})  # keep names out of the history

    @property
    def _coupons(self) -> list[str]:
        return getattr(self.coordinator.data, self.translation_key)

    @property
    def native_value(self) -> int:
        """Return the number of coupons."""
        return len(self._coupons)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the names."""
        return {"coupons": self._coupons}


class LidlReceiptSensor(LidlEntity, SensorEntity):
    """An amount from the receipts. Unavailable while receipts are off."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"date", "store", "discount", "items"})

    def __init__(
        self,
        coordinator: LidlCoordinator,
        key: str,
        value: Callable[[Receipts], float],
    ) -> None:
        super().__init__(coordinator, key)
        self._value = value
        if key != "last_receipt":
            self._attr_state_class = SensorStateClass.TOTAL

    @property
    def available(self) -> bool:
        """Return whether there are receipts to show."""
        return super().available and self.coordinator.data.receipts is not None

    @property
    def native_value(self) -> float | None:
        """Return the amount."""
        receipts = self.coordinator.data.receipts
        return self._value(receipts) if receipts else None

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the currency of the receipts."""
        receipts = self.coordinator.data.receipts
        return receipts.currency if receipts else None

    @property
    def last_reset(self) -> datetime | None:
        """Return the start of the month for the monthly amounts."""
        if self._attr_translation_key == "last_receipt":
            return None
        return dt_util.start_of_local_day().replace(day=1)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the articles of the last receipt."""
        receipts = self.coordinator.data.receipts
        if self._attr_translation_key != "last_receipt" or not receipts:
            return None
        return receipts.last


class LidlPointsSensor(LidlEntity, SensorEntity):
    """The points balance. Unavailable while points are off."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def available(self) -> bool:
        """Return whether there are points to show."""
        return super().available and self.coordinator.data.points is not None

    @property
    def native_value(self) -> int | None:
        """Return the balance."""
        points = self.coordinator.data.points
        return points.total if points else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return points that are on their way or about to expire."""
        if not (points := self.coordinator.data.points):
            return None
        return {
            "upcoming": points.upcoming,
            "expiring": points.expiring,
            "expiration_date": points.expires,
        }


class LidlRewardsSensor(LidlPointsSensor):
    """Number of rewards that can be exchanged now, with the full list."""

    _unrecorded_attributes = frozenset({"rewards"})

    @property
    def native_value(self) -> int | None:
        """Return the number."""
        points = self.coordinator.data.points
        return sum(r.available for r in points.rewards) if points else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return all rewards."""
        if not (points := self.coordinator.data.points):
            return None
        return {
            "rewards": [
                {"name": r.name, "points": r.points, "available": r.available}
                for r in points.rewards
            ]
        }


class LidlOffersSensor(LidlEntity, SensorEntity):
    """Number of offers that are valid now, with the full list."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"store", "offers"})

    @property
    def available(self) -> bool:
        """Return whether there are offers to show."""
        return super().available and self.coordinator.data.offers is not None

    @property
    def native_value(self) -> int | None:
        """Return the number."""
        offers = self.coordinator.data.offers
        return offers.current(dt_util.utcnow()) if offers else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return all offers, also those that start later."""
        if not (offers := self.coordinator.data.offers):
            return None
        return {
            "store": offers.store,
            "offers": offers.items,
        }

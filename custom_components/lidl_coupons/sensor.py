"""Sensors for coupons, receipts, points and offers."""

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

from .const import CONF_LEAFLETS, CONF_OFFERS, CONF_POINTS, CONF_RECEIPTS
from .coordinator import LidlConfigEntry
from .entity import LidlEntity, LidlPartEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            LidlSensor(coordinator, "active"),
            LidlSensor(coordinator, "available"),
            LidlReceiptSensor(coordinator, "last_receipt"),
            LidlMonthSensor(coordinator, "spent_this_month"),
            LidlMonthSensor(coordinator, "saved_this_month"),
            LidlPointsSensor(coordinator, "points"),
            LidlRewardsSensor(coordinator, "rewards"),
            LidlOffersSensor(coordinator, "offers"),
            LidlLeafletsSensor(coordinator, "leaflets"),
        ]
    )


class LidlSensor(LidlEntity, SensorEntity):
    """Number of coupons, with their names as attribute."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"coupons"})  # keep names out of the history

    @property
    def _coupons(self) -> list[dict[str, Any]]:
        return getattr(self.coordinator.data, self.translation_key)

    @property
    def native_value(self) -> int:
        """Return the number of coupons."""
        return len(self._coupons)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the names, and until when they are valid."""
        return {"coupons": self._coupons}


class LidlReceiptSensor(LidlPartEntity, SensorEntity):
    """The total of the last receipt, with its articles."""

    _part = CONF_RECEIPTS
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"date", "store", "discount", "items"})

    @property
    def native_value(self) -> float:
        """Return the amount."""
        return self.part.last_total

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the currency. This is also read while unavailable."""
        return self.part.currency if self.part else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the articles."""
        return self.part.last


class LidlMonthSensor(LidlReceiptSensor):
    """An amount over this month."""

    _attr_state_class = SensorStateClass.TOTAL

    @property
    def native_value(self) -> float:
        """Return the amount."""
        return getattr(self.part, self.translation_key)

    @property
    def last_reset(self) -> datetime:
        """Return the start of the month that was read."""
        return self.part.month

    @property
    def extra_state_attributes(self) -> None:
        """The articles belong to the last receipt only."""


class LidlPointsSensor(LidlPartEntity, SensorEntity):
    """The points balance."""

    _part = CONF_POINTS
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int:
        """Return the balance."""
        return self.part.total

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return points that are on their way or about to expire."""
        return {
            "upcoming": self.part.upcoming,
            "expiring": self.part.expiring,
            "expiration_date": self.part.expires,
        }


class LidlRewardsSensor(LidlPartEntity, SensorEntity):
    """Number of rewards that can be exchanged now, with the full list."""

    _part = CONF_POINTS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"rewards"})

    @property
    def native_value(self) -> int:
        """Return the number."""
        return sum(reward.available for reward in self.part.rewards)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return all rewards."""
        return {
            "rewards": [
                {"name": r.name, "points": r.points, "available": r.available}
                for r in self.part.rewards
            ]
        }


class LidlOffersSensor(LidlPartEntity, SensorEntity):
    """Number of offers that are valid now, with the full list."""

    _part = CONF_OFFERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"store", "offers"})

    @property
    def native_value(self) -> int:
        """Return the number."""
        return self.part.current(dt_util.utcnow())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return all offers, also those that start later."""
        return {"store": self.part.store, "offers": self.part.items}


class LidlLeafletsSensor(LidlPartEntity, SensorEntity):
    """Number of leaflets, with a link to each."""

    _part = CONF_LEAFLETS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"leaflets"})

    @property
    def native_value(self) -> int:
        """Return the number."""
        return len(self.part)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the leaflets."""
        return {"leaflets": self.part}

"""To-do list with one item per coupon: tick it to activate, untick it to turn it off."""

from datetime import datetime

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import LidlConfigEntry
from .entity import LidlEntity
from .rules import describe, is_active, until

PARALLEL_UPDATES = 1  # one change at a time


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LidlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the list."""
    async_add_entities([LidlCouponList(entry.runtime_data, "coupons")])


def _due(moment: str | None) -> datetime | None:
    value = dt_util.parse_datetime(moment) if moment else None
    return dt_util.as_local(value) if value else None


class LidlCouponList(LidlEntity, TodoListEntity):
    """All coupons that are on, or that can be turned on."""

    _attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM

    @property
    def todo_items(self) -> list[TodoItem]:
        """Return the coupons."""
        return [
            TodoItem(
                uid=str(coupon["id"]),
                summary=describe(coupon),
                status=TodoItemStatus.COMPLETED
                if is_active(coupon)
                else TodoItemStatus.NEEDS_ACTION,
                due=_due(until(coupon)),
            )
            for coupon in self.coordinator.data.shown
            if coupon.get("id")
        ]

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Turn a coupon on or off. Other changes, such as a new name, are ignored."""
        if item.uid and item.status:
            await self.coordinator.async_set_coupon(
                item.uid, item.status == TodoItemStatus.COMPLETED
            )

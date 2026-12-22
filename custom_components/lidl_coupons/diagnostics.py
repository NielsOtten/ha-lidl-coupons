"""Download for a bug report. Only counts and settings, so it can be shared."""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_COUNTRY, CONF_LANGUAGE
from homeassistant.core import HomeAssistant

from .const import (
    CONF_AUTO_ACTIVATE,
    CONF_OFFERS,
    CONF_POINTS,
    CONF_RECEIPTS,
    CONF_STORE,
)
from .coordinator import LidlConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LidlConfigEntry
) -> dict[str, Any]:
    """Return what helps to find a problem, and nothing about the person."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "country": entry.data.get(CONF_COUNTRY),
        "language": entry.data.get(CONF_LANGUAGE),
        "switches": {
            key: coordinator.is_on(key)
            for key in (CONF_AUTO_ACTIVATE, CONF_RECEIPTS, CONF_POINTS, CONF_OFFERS)
        },
        "store_chosen": CONF_STORE in entry.options,
        "last_update_success": coordinator.last_update_success,
        "problems": coordinator.problems,
        "counts": {
            "coupons_active": len(data.active),
            "coupons_available": len(data.available),
            "receipt_read": data.receipts is not None,
            "receipt_articles_read": bool(data.receipts and "items" in data.receipts.last),
            "rewards": len(data.points.rewards) if data.points else None,
            "offers": len(data.offers.items) if data.offers else None,
        },
    }

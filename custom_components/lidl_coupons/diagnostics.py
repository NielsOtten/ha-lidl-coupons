"""Download for a bug report. Only counts and settings, so it can be shared."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import CONF_EXCHANGE, CONF_KEPT_OFF, CONF_STORE, SETTINGS, locale_of
from .coordinator import LidlConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LidlConfigEntry
) -> dict[str, Any]:
    """Return what helps to find a problem, and nothing about the person."""
    coordinator = entry.runtime_data
    data = coordinator.data
    country, language = locale_of(entry.data)
    return {
        "country": country,
        "language": language,
        "switches": {key: coordinator.is_on(key) for key in SETTINGS},
        "exchange_allowed": coordinator.is_on(CONF_EXCHANGE),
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
            "leaflets": len(data.leaflets) if data.leaflets is not None else None,
            "card_read": data.card is not None,
            "kept_off": len(entry.options.get(CONF_KEPT_OFF, [])),
        },
    }

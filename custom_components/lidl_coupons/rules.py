"""Which coupons can be activated. When in doubt: leave it alone."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def _true(value: Any) -> bool:
    return value is True or str(value).lower() in ("true", "1")


def _moment(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def is_active(coupon: dict[str, Any]) -> bool:
    """Return whether the coupon is switched on."""
    return _true(coupon.get("isActivated"))


def can_activate(coupon: dict[str, Any]) -> bool:
    """Return whether this is a store coupon that one tap in the app would activate."""
    now = datetime.now(UTC)
    if not coupon.get("id") or any(
        _true(coupon.get(key)) for key in ("isActivated", "isProcessing", "isRedeemed")
    ):
        return False
    if _true((coupon.get("availability") or {}).get("apologizeStatus")):
        return False
    if str(coupon.get("section")).lower() in ("ssc", "otherstores", "onlineshop"):
        return False
    channels = {
        str(channel).lower()
        for channel in (coupon.get("channel"), *(coupon.get("channels") or []))
        if channel
    }
    if channels and "store" not in channels:
        return False
    # These need a choice or an extra step in the app.
    if str(coupon.get("type")).lower() == "assignable" or any(
        coupon.get(key)
        for key in (
            "groups",
            "articleGroups",
            "levels",
            "navigation",
            "navigationURL",
            "ecommerceNav",
        )
    ):
        return False
    validity = coupon.get("validity") or {}
    try:
        if validity.get("start") and _moment(validity["start"]) > now:
            return False
        if validity.get("end") and _moment(validity["end"]) < now:
            return False
    except (TypeError, ValueError):
        return False
    return True


def until(coupon: dict[str, Any]) -> str | None:
    """Return the moment the coupon ends."""
    return (coupon.get("validity") or {}).get("end")


def describe(coupon: dict[str, Any]) -> str:
    """Return a short readable name, such as '50% KORTING IJstaart'."""
    discount = coupon.get("discount")
    if isinstance(discount, dict):
        discount = discount.get("title")
    return " ".join(str(part) for part in (discount, coupon.get("title")) if part)

"""Weekly offers of one store. Public information: no account is used for this."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass
class Offers:
    """The offers of a store, now and announced."""

    store: str
    items: list[dict[str, Any]]

    def current(self, now: datetime) -> int:
        """Return how many offers are valid at this moment."""
        return sum(
            datetime.fromisoformat(item["from"])
            <= now
            <= datetime.fromisoformat(item["until"])
            for item in self.items
        )


def _price(box: dict[str, Any], part: str) -> float | str | None:
    """Return a number, or Lidl's own text such as 'from 2.10'."""
    number = box.get(f"{part}PartNumeric")
    return number if number is not None else box.get(f"{part}PartString")


def _read_offer(offer: dict[str, Any]) -> dict[str, Any]:
    box = offer.get("priceBox") or {}
    start, end = offer["startValidityDateUTC"], offer["endValidityDateUTC"]
    # An unknown date must show up as a problem while reading, not later.
    if not all(datetime.fromisoformat(moment).tzinfo for moment in (start, end)):
        raise ValueError("date without a time zone")
    return {
        "name": offer["title"],
        "brand": offer.get("brand"),
        "price": _price(box, "large"),
        "unit": box.get("priceSymbol"),  # can be "€", but also "€/kg"
        "old_price": _price(box, "small"),
        "discount": box.get("discountMessage"),
        "from": start,
        "until": end,
        "image": offer.get("imageUrl"),
    }


def read_offers(store: str, answer: dict[str, Any]) -> Offers:
    """Turn the answer of Lidl into offers."""
    items = [_read_offer(offer) for offer in answer["offers"]]
    return Offers(store, sorted(items, key=lambda item: (item["from"], item["name"])))


def store_label(store: dict[str, Any]) -> str:
    """Return a store as people know it: town, street and postal code."""
    parts = (store.get("locality"), store.get("address"), store.get("postalCode"))
    return ", ".join(str(part) for part in parts if part) or store["storeKey"]

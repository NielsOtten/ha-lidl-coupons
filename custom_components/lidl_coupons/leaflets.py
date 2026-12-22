"""Current leaflets. Public information: no account is used for this."""

from __future__ import annotations

from datetime import datetime
from typing import Any


def _day(moment: str) -> str:
    """Return the date. Lidl gives midnight without a time zone."""
    return datetime.fromisoformat(moment).date().isoformat()


def read_leaflets(answer: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn the answer of Lidl into one list, in Lidl's own order."""
    return [
        {
            "name": leaflet["name"],
            "title": leaflet.get("title"),
            "from": _day(leaflet["offerStartDate"]),
            "until": _day(leaflet["offerEndDate"]),
            "url": leaflet["viewUrl"],
            "image": leaflet.get("thumbnailUrl"),
        }
        for group in answer
        for leaflet in group["flyers"]
    ]

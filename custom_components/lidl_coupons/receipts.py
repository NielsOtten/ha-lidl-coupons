"""Reads the articles from a Lidl receipt. Everything else on it is ignored."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
import re
from typing import Any

_AMOUNT = re.compile(r"-?\d+,\d{2}(?!\d)")


def _number(text: str) -> float:
    return float(text.replace(",", "."))


class _Lines(HTMLParser):
    """Collects the text and attributes of each purchase line."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: dict[str, dict[str, Any]] = {}
        self._line: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "span":
            return
        found = dict(attrs)
        line_id = found.get("id") or ""
        if line_id.startswith("purchase_list_line_"):
            self._line = self.lines.setdefault(line_id, {"text": "", "attrs": {}})
            self._line["attrs"].update(found)

    def handle_endtag(self, tag: str) -> None:
        if tag == "span":
            self._line = None

    def handle_data(self, data: str) -> None:
        if self._line is not None:
            self._line["text"] += data


def parse_items(html: str) -> list[dict[str, Any]]:
    """Return name, quantity, price and discount of each article."""
    parser = _Lines()
    parser.feed(html)
    items: list[dict[str, Any]] = []
    for line in parser.lines.values():
        attrs, text = line["attrs"], line["text"]
        amounts = _AMOUNT.findall(text)
        if name := attrs.get("data-art-description"):
            if not amounts or not re.search(r"-?\d+,\d{2}\s+[A-Z]\s*$", text):
                continue  # extra line below an article, such as the weight
            items.append(
                {
                    "name": name.strip(),
                    "quantity": attrs.get("data-art-quantity") or "1",
                    "price": _number(amounts[-1]),
                    "discount": 0.0,
                }
            )
        elif amounts and amounts[-1].startswith("-") and items:
            # "Lidl Plus korting" or "In prijs verlaagd": belongs to the article above
            items[-1]["discount"] = round(
                items[-1]["discount"] - _number(amounts[-1]), 2
            )
    return items


@dataclass
class Receipts:
    """The newest receipt and the totals of this month."""

    last_id: str
    last_total: float
    currency: str
    last: dict[str, Any]
    spent_this_month: float
    saved_this_month: float
    month: datetime


def local_time(text: str) -> datetime:
    """Lidl labels the time as UTC, but it is the local time of the store."""
    return datetime.fromisoformat(text).replace(tzinfo=None)


def newest(receipts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the newest receipt."""
    return max(receipts, key=lambda r: local_time(r["date"]), default=None)


def month_sum(receipts: list[dict[str, Any]], key: str, now: datetime) -> float:
    """Add up one amount over this month."""
    return round(
        sum(
            r.get(key) or 0
            for r in receipts
            if (when := local_time(r["date"])).year == now.year
            and when.month == now.month
        ),
        2,
    )


def summary(detail: dict[str, Any], total: float) -> dict[str, Any]:
    """Return only what is useful: no barcode, payment or address details."""
    items = parse_items(detail.get("htmlPrintedReceipt") or "")
    result = {
        "date": local_time(detail["date"]).isoformat(),
        "store": (detail.get("store") or {}).get("name"),
    }
    # Receipts look different per country. Show articles only if they add up.
    if items and abs(sum(i["price"] - i["discount"] for i in items) - total) < 0.005:
        result["discount"] = round(sum(item["discount"] for item in items), 2)
        result["items"] = items
    return result

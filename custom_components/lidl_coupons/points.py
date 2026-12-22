"""Lidl points and the rewards they can be exchanged for. Only facts from Lidl."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Reward:
    """One reward."""

    id: str
    name: str
    points: int
    available: bool


@dataclass
class Points:
    """The balance and the rewards."""

    total: int
    upcoming: int
    expiring: int
    expires: str | None
    rewards: list[Reward]

    def options(self) -> dict[str, Reward]:
        """Return the rewards that can be chosen now, by a unique label with the price."""
        result: dict[str, Reward] = {}
        for reward in sorted(self.rewards, key=lambda r: (r.points, r.name)):
            if not reward.available:
                continue
            label = f"{reward.name} ({reward.points})"
            result[label if label not in result else f"{label} {reward.id}"] = reward
        return result


def read_points(
    summary: dict[str, Any], page: dict[str, Any], items: list[dict[str, Any]]
) -> Points:
    """Turn the answers of Lidl into points."""
    rewards = [
        Reward(
            id=item["id"],
            name=item["summary"],
            points=item["points"],
            available=item["state"] == "Available"
            and item["exchangeButtonIsEnabled"]
            and not item["isDisabled"]
            and not item["isBlocked"],
        )
        for item in items
    ]
    return Points(
        total=summary["total"],
        upcoming=summary["upcoming"],
        expiring=page["pointsToExpire"],
        expires=page["nextExpirationDate"],
        rewards=rewards,  # in the order of Lidl: recommended first
    )

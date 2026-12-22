"""Fetches coupons, activates them, and optionally reads receipts, points and offers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import SHAPE_ERRORS, LidlAuthError, LidlClient, LidlError
from .const import (
    CHOICE_SECONDS,
    CONF_AUTO_ACTIVATE,
    CONF_OFFERS,
    CONF_POINTS,
    CONF_RECEIPTS,
    CONF_REFRESH_TOKEN,
    CONF_STORE,
    DOMAIN,
    MAX_PER_RUN,
    REPORT_AFTER,
    UPDATE_INTERVAL,
    locale_of,
)
from .offers import Offers
from .points import Points, Reward
from .receipts import Receipts, month_sum, newest, summary
from .rules import can_activate, describe, is_active, until

_LOGGER = logging.getLogger(__name__)
PAUSE = 1

type LidlConfigEntry = ConfigEntry[LidlCoordinator]


@dataclass
class LidlData:
    """What the entities show."""

    active: list[dict[str, Any]]
    available: list[dict[str, Any]]
    receipts: Receipts | None
    points: Points | None
    offers: Offers | None


def _show(coupon: dict[str, Any]) -> dict[str, Any]:
    return {"name": describe(coupon), "until": until(coupon)}


class LidlCoordinator(DataUpdateCoordinator[LidlData]):
    """Keep the coupon list up to date."""

    config_entry: LidlConfigEntry

    def __init__(self, hass: HomeAssistant, entry: LidlConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._activate_once = False
        self._refused = False
        self._failing_since: dict[str, datetime] = {}
        self._store: str | None = None
        self.chosen: str | None = None
        self._forget_choice: CALLBACK_TYPE | None = None
        self.client = LidlClient(
            async_get_clientsession(hass),
            *locale_of(entry.data),
            entry.data[CONF_REFRESH_TOKEN],
            self._save_refresh_token,
        )

    @callback
    def _save_refresh_token(self, token: str) -> None:
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={**self.config_entry.data, CONF_REFRESH_TOKEN: token},
        )

    def is_on(self, setting: str) -> bool:
        """Return a setting. Only activating is on unless the user asks for more."""
        return self.config_entry.options.get(setting, setting == CONF_AUTO_ACTIVATE)

    @property
    def problems(self) -> dict[str, str]:
        """Return since when parts do not work."""
        return {part: since.isoformat() for part, since in self._failing_since.items()}

    async def async_activate_now(self) -> None:
        """Activate everything that can be activated, also when automatic is off."""
        self._activate_once = True
        await self.async_refresh()

    @callback
    def stopped(self, part: str) -> None:
        """Drop the data and problems of a part that was turned off."""
        self._report(part, True)
        if part == CONF_POINTS:
            self.choose(None)
        if self.data:
            setattr(self.data, part, None)
        self.async_update_listeners()

    @callback
    def choose(self, option: str | None) -> None:
        """Remember a reward for a few minutes, so an old choice is never exchanged."""
        if self._forget_choice:
            self._forget_choice()
            self._forget_choice = None
        self.chosen = option
        if option:

            @callback
            def forget(_now: datetime) -> None:
                self._forget_choice = None
                self.choose(None)

            self._forget_choice = async_call_later(self.hass, CHOICE_SECONDS, forget)
        self.async_update_listeners()

    @property
    def chosen_reward(self) -> Reward | None:
        """Return the chosen reward, if it can still be exchanged."""
        points = self.data.points
        return points.options().get(self.chosen) if points and self.chosen else None

    async def async_shutdown(self) -> None:
        """Stop the timer too."""
        self.choose(None)
        await super().async_shutdown()

    async def async_exchange(self) -> None:
        """Exchange points for the chosen reward, exactly once."""
        reward = self.chosen_reward
        self.choose(None)  # before anything else: a second press must do nothing
        if not reward:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_reward"
            )
        try:
            store = await self._store_code()
            now = await self.client.points(store)
        except (LidlError, *SHAPE_ERRORS) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_exchanged"
            ) from err
        if reward not in now.rewards:  # other price, or no longer available
            self.data.points = now
            self.async_update_listeners()
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="reward_changed"
            )
        try:
            await self.client.exchange_reward(reward, store)
        except LidlError as err:
            # A clear refusal costs nothing. After a timeout nobody knows.
            refused = err.status is not None and 400 <= err.status < 500
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="not_exchanged" if refused else "exchange_unknown",
            ) from err
        finally:
            await self.async_request_refresh()

    async def _newest(self, year: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Return the newest receipt. In January that can be one of last year."""
        last = newest(year) or newest(await self.client.receipts(1))
        if last:
            self._store = last.get("storeCode")
        return last

    async def _store_code(self) -> str:
        """Return the store of the newest receipt; Lidl wants one for rewards."""
        if not self._store:
            last = await self._newest(await self.client.receipts())
            if last is None:
                raise LidlError("no store chosen, and no receipt to take it from")
        if not self._store:
            raise LidlError("the receipt does not name a store")
        return self._store

    @callback
    def _report(self, part: str, works: bool) -> None:
        """Tell the user when a part has not worked for a day: Lidl may have changed."""
        issue = f"{part}_problem"
        if works:
            self._failing_since.pop(part, None)
            ir.async_delete_issue(self.hass, DOMAIN, issue)
            return
        now = dt_util.utcnow()
        if now - self._failing_since.setdefault(part, now) >= REPORT_AFTER:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=issue,
                learn_more_url="https://github.com/NielsOtten/ha-lidl-coupons/issues",
            )

    async def _async_update_data(self) -> LidlData:
        activate = self.is_on(CONF_AUTO_ACTIVATE) or self._activate_once
        self._activate_once = False
        self._refused = False
        try:
            coupons = await self.client.coupons()
            works = True
            if activate and any(can_activate(c) for c in coupons):
                works = await self._activate(coupons) > 0
                if works:
                    coupons = await self.client.coupons()  # show what Lidl confirms
            self._report("coupons", works)
            receipts = await self._optional(CONF_RECEIPTS, self._receipts)
            points = await self._optional(CONF_POINTS, self._points)
            offers = await self._optional(CONF_OFFERS, self._offers)
        except LidlAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except LidlError as err:
            self._report("coupons", False)
            raise UpdateFailed(str(err)) from err
        return LidlData(
            active=[_show(c) for c in coupons if is_active(c)],
            available=[_show(c) for c in coupons if can_activate(c)],
            receipts=receipts,
            points=points,
            offers=offers,
        )

    async def _optional[T](self, part: str, read: Callable[[], Awaitable[T]]) -> T | None:
        """Read an optional part. A problem here must not stop the coupons."""
        if not self.is_on(part):
            return None
        old: T | None = getattr(self.data, part) if self.data else None
        if self._refused:
            return old  # wait for the next round
        try:
            result = await read()
        except LidlAuthError:
            raise
        except LidlError as err:
            _LOGGER.warning("Could not read the %s: %s", part, err)
            self._refused = err.refused
        except SHAPE_ERRORS as err:
            _LOGGER.warning("Unknown shape of the %s (%s)", part, type(err).__name__)
        else:
            self._report(part, True)
            return result
        self._report(part, False)
        return old

    async def _points(self) -> Points:
        return await self.client.points(await self._store_code())

    async def _offers(self) -> Offers:
        store = self.config_entry.options.get(CONF_STORE) or await self._store_code()
        return await self.client.offers(store)

    async def _receipts(self) -> Receipts | None:
        old = self.data.receipts if self.data else None
        year = await self.client.receipts()
        last = await self._newest(year)
        if last is None:
            return None
        if old and old.last_id == last["id"]:
            details = old.last
        else:
            details = summary(
                await self.client.receipt(last["id"]), last["totalAmount"]
            )
        now = dt_util.now()
        return Receipts(
            last_id=last["id"],
            last_total=last["totalAmount"],
            currency=last["currency"]["code"],
            last=details,
            spent_this_month=month_sum(year, "totalAmount", now),
            saved_this_month=month_sum(year, "savings", now),
        )

    async def _activate(self, coupons: list[dict[str, Any]]) -> int:
        done = 0
        for coupon in [c for c in coupons if can_activate(c)][:MAX_PER_RUN]:
            try:
                await self.client.activate(str(coupon["id"]))
                done += 1
            except LidlAuthError:
                raise
            except LidlError as err:
                _LOGGER.warning("Could not activate a coupon: %s", err)
                if err.refused:
                    self._refused = True
                    break
            await asyncio.sleep(PAUSE)
        return done

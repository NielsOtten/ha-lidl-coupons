"""Fetches coupons, activates them, and optionally reads receipts and points."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_COUNTRY, CONF_LANGUAGE
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import LidlAuthError, LidlClient, LidlError
from .const import (
    CHOICE_SECONDS,
    CONF_AUTO_ACTIVATE,
    CONF_POINTS,
    CONF_RECEIPTS,
    CONF_REFRESH_TOKEN,
    COUNTRIES,
    DEFAULT_COUNTRY,
    DOMAIN,
    MAX_PER_RUN,
    REPORT_AFTER,
    UPDATE_INTERVAL,
)
from .points import Points
from .receipts import Receipts, month_sum, newest, summary
from .rules import can_activate, describe, is_active

_LOGGER = logging.getLogger(__name__)
PAUSE = 1

type LidlConfigEntry = ConfigEntry[LidlCoordinator]


@dataclass
class LidlData:
    """What the entities show."""

    active: list[str] = field(default_factory=list)
    available: list[str] = field(default_factory=list)
    receipts: Receipts | None = None
    points: Points | None = None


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
        self._failing_since: dict[str, datetime] = {}
        self._store: str | None = None
        self.chosen: str | None = None
        self._forget_choice: CALLBACK_TYPE | None = None
        country = entry.data.get(CONF_COUNTRY, DEFAULT_COUNTRY)
        self.client = LidlClient(
            async_get_clientsession(hass),
            country,
            entry.data.get(CONF_LANGUAGE, COUNTRIES[country][0]),
            entry.data[CONF_REFRESH_TOKEN],
            self._save_refresh_token,
        )

    @callback
    def _save_refresh_token(self, token: str) -> None:
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={**self.config_entry.data, CONF_REFRESH_TOKEN: token},
        )

    @property
    def auto_activate(self) -> bool:
        """Return whether new coupons are activated by themselves."""
        return self.config_entry.options.get(CONF_AUTO_ACTIVATE, True)

    @property
    def receipts_on(self) -> bool:
        """Return whether receipts may be fetched. Off unless the user asks for it."""
        return self.config_entry.options.get(CONF_RECEIPTS, False)

    async def async_activate_now(self) -> None:
        """Activate everything that can be activated, also when automatic is off."""
        self._activate_once = True
        await self.async_refresh()

    @property
    def points_on(self) -> bool:
        """Return whether points may be fetched. Off unless the user asks for it."""
        return self.config_entry.options.get(CONF_POINTS, False)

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

    async def async_shutdown(self) -> None:
        """Stop the timer too."""
        self.choose(None)
        await super().async_shutdown()

    async def async_exchange(self) -> None:
        """Exchange points for the chosen reward, exactly once."""
        option, points = self.chosen, self.data.points
        reward = points.options().get(option) if option and points else None
        self.choose(None)  # before anything else: a second press must do nothing
        if not reward:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_reward"
            )
        try:
            store = await self._store_code()
            now = await self.client.points(store)
        except (LidlError, KeyError, TypeError) as err:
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

    async def _store_code(self) -> str:
        """Return the store of the newest receipt; Lidl wants one for rewards."""
        if not self._store:
            last = newest(await self.client.receipts()) or newest(
                await self.client.receipts(1)
            )
            if last is None:
                raise LidlError("points need at least one receipt")
            self._store = last["storeCode"]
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
        activate = self.auto_activate or self._activate_once
        self._activate_once = False
        try:
            coupons = await self.client.coupons()
            works = True
            if activate and any(can_activate(c) for c in coupons):
                works = await self._activate(coupons) > 0
                if works:
                    coupons = await self.client.coupons()  # show what Lidl confirms
            self._report("coupons", works)
            receipts = await self._receipts() if self.receipts_on else None
            points = await self._points() if self.points_on else None
        except LidlAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except LidlError as err:
            self._report("coupons", False)
            raise UpdateFailed(str(err)) from err
        return LidlData(
            active=[describe(c) for c in coupons if is_active(c)],
            available=[describe(c) for c in coupons if can_activate(c)],
            receipts=receipts,
            points=points,
        )

    async def _points(self) -> Points | None:
        """Read the points. A problem here must not stop the coupons."""
        try:
            result = await self.client.points(await self._store_code())
        except LidlAuthError:
            raise
        except LidlError as err:
            _LOGGER.warning("Could not read the points: %s", err)
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            _LOGGER.warning("Points have an unknown shape (%s)", type(err).__name__)
        else:
            self._report("points", True)
            return result
        self._report("points", False)
        return self.data.points if self.data else None

    async def _receipts(self) -> Receipts | None:
        """Read the receipts. A problem here must not stop the coupons."""
        old = self.data.receipts if self.data else None
        try:
            year = await self.client.receipts()
            last = newest(year) or newest(await self.client.receipts(1))
            if last is None:
                self._report("receipts", True)
                return None
            if old and old.last_id == last["id"]:
                details = old.last
            else:
                details = summary(
                    await self.client.receipt(last["id"]), last["totalAmount"]
                )
            now = dt_util.now()
            result = Receipts(
                last_id=last["id"],
                last_total=last["totalAmount"],
                currency=last["currency"]["code"],
                last=details,
                month_spent=month_sum(year, "totalAmount", now),
                month_saved=month_sum(year, "savings", now),
            )
            self._report("receipts", True)
            return result
        except LidlAuthError:
            raise
        except LidlError as err:
            _LOGGER.warning("Could not read the receipts: %s", err)
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            _LOGGER.warning("Receipt has an unknown shape (%s)", type(err).__name__)
        self._report("receipts", False)
        return old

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
                if err.status in (401, 403, 429):
                    break  # Lidl says no: do not push on
            await asyncio.sleep(PAUSE)
        return done

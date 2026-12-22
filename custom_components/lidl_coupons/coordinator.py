"""Fetches coupons, activates them, and optionally reads receipts, points and offers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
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
from homeassistant.util.hass_dict import HassKey

from .api import SHAPE_ERRORS, LidlAuthError, LidlClient, LidlError, LidlUnreachable
from .const import (
    CHOICE_SECONDS,
    CONF_AUTO_ACTIVATE,
    CONF_CARD,
    CONF_KEPT_OFF,
    CONF_LEAFLETS,
    CONF_OFFERS,
    CONF_POINTS,
    CONF_RECEIPTS,
    CONF_REFRESH_TOKEN,
    CONF_STORE,
    DOMAIN,
    MAX_FAILURES,
    MAX_PER_RUN,
    PARTS,
    REPORT_AFTER,
    RETRY_SETUP,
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
class Trouble:
    """What must be remembered while Home Assistant keeps retrying the setup."""

    failing_since: dict[str, datetime] = field(default_factory=dict)
    not_before: datetime | None = None


# By entry id. Every setup attempt makes a new coordinator, so this lives outside it.
TROUBLE: HassKey[dict[str, Trouble]] = HassKey(f"{DOMAIN}_trouble")


@callback
def async_forget_trouble(hass: HomeAssistant, entry: LidlConfigEntry) -> None:
    """Start with a clean slate."""
    hass.data.get(TROUBLE, {}).pop(entry.entry_id, None)


@callback
def async_delete_issues(hass: HomeAssistant) -> None:
    """Delete all repair messages."""
    for part in PARTS:
        ir.async_delete_issue(hass, DOMAIN, f"{part}_problem")


@dataclass
class LidlData:
    """What the entities show."""

    coupons: list[dict[str, Any]]  # as Lidl gives them
    receipts: Receipts | None
    points: Points | None
    offers: Offers | None
    leaflets: list[dict[str, Any]] | None
    card: str | None

    @property
    def active(self) -> list[dict[str, Any]]:
        """Return the coupons that are on."""
        return [_show(c) for c in self.coupons if is_active(c)]

    @property
    def available(self) -> list[dict[str, Any]]:
        """Return the coupons that can be turned on."""
        return [_show(c) for c in self.coupons if can_activate(c)]

    @property
    def shown(self) -> list[dict[str, Any]]:
        """Return both kinds, in the order of Lidl."""
        return [c for c in self.coupons if is_active(c) or can_activate(c)]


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
        self._changed: dict[str, bool] = {}  # by hand, while refreshing
        self._trouble = hass.data.setdefault(TROUBLE, {}).setdefault(
            entry.entry_id, Trouble()
        )
        self._failing_since = self._trouble.failing_since
        self._store: str | None = None
        self._activation_failed = False
        self.chosen: Reward | None = None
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
        if not self.last_update_success or self._activation_failed:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_activated"
            )

    @property
    def _kept_off(self) -> list[str]:
        return self.config_entry.options.get(CONF_KEPT_OFF, [])

    def to_activate(self, coupons: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return what can be activated, except what the user turned off."""
        kept_off = self._kept_off
        return [c for c in coupons if can_activate(c) and str(c["id"]) not in kept_off]

    @callback
    def _keep_off(self, ids: list[str]) -> None:
        if ids != self._kept_off:
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                options={**self.config_entry.options, CONF_KEPT_OFF: ids},
            )

    async def async_set_coupon(self, coupon_id: str, on: bool) -> None:
        """Turn one coupon on or off by hand. What was turned off stays off."""
        coupon = next(
            (c for c in self.data.shown if str(c.get("id")) == coupon_id), None
        )
        if coupon is None or is_active(coupon) == on:
            return
        if not on:  # first, so that a running refresh does not turn it on again
            self._keep_off([*self._kept_off, coupon_id])
        try:
            await (self.client.activate if on else self.client.deactivate)(coupon_id)
        except LidlError as err:
            if not on:
                self._keep_off([item for item in self._kept_off if item != coupon_id])
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_changed"
            ) from err
        if on:
            self._keep_off([item for item in self._kept_off if item != coupon_id])
        self._changed[coupon_id] = on
        self._apply_changes(self.data.coupons)
        self.async_update_listeners()
        await asyncio.sleep(PAUSE)

    def _apply_changes(self, coupons: list[dict[str, Any]]) -> None:
        """Lidl may have sent this list before the user changed a coupon."""
        for coupon in coupons:
            if (on := self._changed.get(str(coupon.get("id")))) is not None:
                coupon["isActivated"] = on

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
        points = self.data.points if self.data else None
        # Keep the reward itself: after a refresh a label can mean another one.
        self.chosen = points.options().get(option) if points and option else None
        if self.chosen:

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
        return self.chosen if points and self.chosen in points.rewards else None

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
            rejected = err.status is not None and 400 <= err.status < 500
            if not err.refused:
                await self.async_request_refresh()
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="not_exchanged" if rejected else "exchange_unknown",
            ) from err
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

    @callback
    def _coupons_failed(self, wait: timedelta | None) -> None:
        """Without data Home Assistant retries within minutes: too often for Lidl."""
        self._report("coupons", False)
        if self.data is None and wait:
            self._trouble.not_before = dt_util.utcnow() + wait

    async def _async_update_data(self) -> LidlData:
        not_before = self._trouble.not_before
        if self.data is None and not_before and dt_util.utcnow() < not_before:
            self._report("coupons", False)
            raise UpdateFailed(f"not asking Lidl again before {not_before.isoformat()}")
        self._trouble.not_before = None
        # The first time only read, so that Home Assistant does not wait for activations.
        activate = self._activate_once or (
            self.is_on(CONF_AUTO_ACTIVATE) and self.data is not None
        )
        self._activate_once = self._activation_failed = self._refused = False
        self._store = None  # the store follows the newest receipt
        self._changed = {}
        try:
            coupons = await self.client.coupons()
            works = True
            # Forget the coupons that are gone.
            ids = {str(coupon.get("id")) for coupon in coupons}
            self._keep_off([item for item in self._kept_off if item in ids])
            if activate:
                done, failed = await self._activate(coupons)
                self._activation_failed = self._refused or (failed > 0 and not done)
                # One stubborn coupon does not mean that Lidl changed something.
                works = done > 0 or failed < 2
                if done:
                    coupons = await self._confirmed(coupons)
            self._report("coupons", works)
            parts = {
                part: await self._optional(part, read)
                for part, read in (
                    (CONF_RECEIPTS, self._receipts),
                    (CONF_POINTS, self._points),
                    (CONF_OFFERS, self._offers),
                    (CONF_LEAFLETS, self.client.leaflets),
                    (CONF_CARD, self._card),
                )
            }
        except LidlAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except LidlUnreachable as err:
            self._coupons_failed(None)
            raise UpdateFailed(str(err)) from err
        except LidlError as err:
            self._coupons_failed(UPDATE_INTERVAL if err.refused else RETRY_SETUP)
            raise UpdateFailed(str(err)) from err
        except SHAPE_ERRORS as err:
            self._coupons_failed(RETRY_SETUP)
            raise UpdateFailed(
                f"unknown shape of the coupons ({type(err).__name__})"
            ) from err
        # A switch can be turned off while its part is being read.
        parts = {
            part: value if self.is_on(part) else None for part, value in parts.items()
        }
        self._apply_changes(coupons)
        return LidlData(coupons, **parts)

    async def _confirmed(self, coupons: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Show what Lidl confirms. If it cannot be asked, keep the list we have."""
        if self._refused:
            return coupons
        try:
            return await self.client.coupons()
        except LidlAuthError:
            raise
        except LidlError as err:
            self._refused = err.refused
            return coupons

    async def _optional(self, part: str, read: Callable[[], Awaitable[Any]]) -> Any:
        """Read an optional part. A problem here must not stop the coupons."""
        if not self.is_on(part):
            return None
        old = getattr(self.data, part) if self.data else None
        if self._refused:
            return old  # wait for the next round
        # Warn once, not every round.
        level = logging.DEBUG if part in self._failing_since else logging.WARNING
        try:
            result = await read()
        except LidlAuthError:
            raise
        except LidlError as err:
            _LOGGER.log(level, "Could not read the %s: %s", part, err)
            self._refused = err.refused
        except SHAPE_ERRORS as err:
            _LOGGER.log(level, "Unknown shape of the %s (%s)", part, type(err).__name__)
        else:
            self._report(part, True)
            return result
        self._report(part, not self.is_on(part))
        return old

    async def _points(self) -> Points:
        return await self.client.points(await self._store_code())

    async def _offers(self) -> Offers:
        store = self.config_entry.options.get(CONF_STORE) or await self._store_code()
        return await self.client.offers(store)

    async def _card(self) -> str:
        """The card number stays the same, so read it once."""
        return (self.data and self.data.card) or await self.client.card()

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
            month=dt_util.start_of_local_day(now).replace(day=1),
        )

    async def _activate(self, coupons: list[dict[str, Any]]) -> tuple[int, int]:
        """Return how many coupons were activated, and how many were not."""
        done = failed = in_a_row = 0
        for coupon in self.to_activate(coupons)[:MAX_PER_RUN]:
            if str(coupon["id"]) in self._kept_off:
                continue  # turned off while this was running
            try:
                await self.client.activate(str(coupon["id"]))
                coupon["isActivated"] = True
                done += 1
                in_a_row = 0
            except LidlAuthError:
                raise
            except LidlError as err:
                _LOGGER.warning("Could not activate a coupon: %s", err)
                failed += 1
                in_a_row += 1
                self._refused = err.refused
                if err.refused or in_a_row >= MAX_FAILURES:
                    break
            await asyncio.sleep(PAUSE)
        return done, failed

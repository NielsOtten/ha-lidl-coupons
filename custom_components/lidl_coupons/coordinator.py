"""Fetches coupons, activates them, and optionally reads receipts."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import LidlAuthError, LidlClient, LidlError
from .const import (
    CONF_AUTO_ACTIVATE,
    CONF_RECEIPTS,
    CONF_REFRESH_TOKEN,
    DOMAIN,
    MAX_PER_RUN,
    UPDATE_INTERVAL,
)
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
        self.client = LidlClient(
            async_get_clientsession(hass),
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

    async def _async_update_data(self) -> LidlData:
        activate = self.auto_activate or self._activate_once
        self._activate_once = False
        try:
            coupons = await self.client.coupons()
            if activate and await self._activate(coupons):
                coupons = await self.client.coupons()  # show what Lidl confirms
            receipts = await self._receipts() if self.receipts_on else None
        except LidlAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except LidlError as err:
            raise UpdateFailed(str(err)) from err
        return LidlData(
            active=[describe(c) for c in coupons if is_active(c)],
            available=[describe(c) for c in coupons if can_activate(c)],
            receipts=receipts,
        )

    async def _receipts(self) -> Receipts | None:
        """Read the receipts. A problem here must not stop the coupons."""
        old = self.data.receipts if self.data else None
        try:
            year = await self.client.receipts()
            last = newest(year) or newest(await self.client.receipts(1))
            if last is None:
                return None
            if old and old.last_id == last["id"]:
                details = old.last
            else:
                details = summary(await self.client.receipt(last["id"]))
            now = dt_util.now()
            return Receipts(
                last_id=last["id"],
                last_total=last["totalAmount"],
                last=details,
                month_spent=month_sum(year, "totalAmount", now),
                month_saved=month_sum(year, "savings", now),
            )
        except LidlAuthError:
            raise
        except LidlError as err:
            _LOGGER.warning("Could not read the receipts: %s", err)
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            _LOGGER.warning("Receipt has an unknown shape (%s)", type(err).__name__)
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

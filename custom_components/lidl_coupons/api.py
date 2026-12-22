"""Small Lidl Plus client for coupons and receipts. Talks only to the hosts in ALLOWED_HOSTS.

The password is never seen here: the user signs in on Lidl's own site and this
client only receives a one-time code (OAuth 2.0 with PKCE).
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
import hashlib
import json
import re
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import aiohttp

from .const import MAX_REWARD_PAGES
from .leaflets import read_leaflets
from .offers import Offers, read_offers
from .points import Points, Reward, read_points

AUTHORIZE_URL = "https://accounts.lidl.com/connect/authorize"
TOKEN_URL = "https://accounts.lidl.com/connect/token"
COUPONS_URL = "https://coupons.lidlplus.com/app/api"
SEGMENTS_URL = "https://segments.lidlplus.com/api/v1/usersegments"
STORES_URL = "https://stores.lidlplus.com/api/v4"
OFFERS_URL = "https://offers.lidlplus.com/app/api/v4"
LEAFLETS_URL = "https://brochures.lidlplus.com/api/v2"
CARD_URL = "https://profile.lidlplus.com/api/v1"
TICKETS_URL = "https://tickets.lidlplus.com/api/v3"
POINTS_URL = "https://mypoints.lidl.com/mobile-bff/api"
ALLOWED_HOSTS = {
    "accounts.lidl.com",
    "brochures.lidlplus.com",
    "coupons.lidlplus.com",
    "mypoints.lidl.com",
    "offers.lidlplus.com",
    "profile.lidlplus.com",
    "segments.lidlplus.com",
    "stores.lidlplus.com",
    "tickets.lidlplus.com",
}

# Public identifier of the Lidl Plus app, not a personal secret.
CLIENT_ID = "LidlPlusNativeClient"
REDIRECT_URI = "com.lidlplus.app://callback"
_CALLBACK = re.compile(re.escape(REDIRECT_URI) + r"\?[^\s'\"<>\\]+")
# Deliberately without "profile" and "lpprofile": everything works without them.
SCOPE = "openid offline_access lpapis"

RETRY_DELAY = 5

# What reading an answer raises when Lidl changed its shape.
SHAPE_ERRORS = (AttributeError, KeyError, TypeError, ValueError)


class LidlError(Exception):
    """Lidl could not be reached or gave an unexpected answer."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status

    @property
    def refused(self) -> bool:
        """Return whether Lidl says no: do not push on."""
        return self.status in (401, 403, 429)


class LidlAuthError(LidlError):
    """The sign-in is no longer valid."""


class LidlUnreachable(LidlError):
    """There was no answer at all, such as when the internet is down."""


class Login:
    """One sign-in attempt. The verifier never leaves Home Assistant until the exchange."""

    def __init__(self, country: str, language: str) -> None:
        self.verifier = secrets.token_urlsafe(32)
        self.state = secrets.token_urlsafe(16)
        digest = hashlib.sha256(self.verifier.encode()).digest()
        self.url = f"{AUTHORIZE_URL}?" + urlencode(
            {
                "response_type": "code",
                "client_id": CLIENT_ID,
                "redirect_uri": REDIRECT_URI,
                "scope": SCOPE,
                "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
                "code_challenge_method": "S256",
                "Country": country,
                "language": f"{language}-{country}",
                "state": self.state,
                "nonce": secrets.token_urlsafe(16),
            }
        )

    def code_from(self, callback: str) -> str:
        """Return the one-time code, or raise ValueError if it is not from this attempt."""
        # People may paste more than the address, such as all response headers.
        found = _CALLBACK.search(callback)
        if not found:
            raise ValueError("no Lidl callback address")
        query = parse_qs(urlsplit(found[0]).query)
        if query.get("state") != [self.state] or not query.get("code"):
            raise ValueError("callback belongs to another attempt")
        return query["code"][0]


class LidlClient:
    """Coupon client with a rotating refresh token."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        country: str,
        language: str,
        refresh_token: str | None = None,
        on_refresh_token: Callable[[str], None] | None = None,
    ) -> None:
        self._session = session
        self._country = country
        self._language = language
        self.refresh_token = refresh_token
        self._on_refresh_token = on_refresh_token
        self._access_token: str | None = None
        self._expires = 0.0
        self._segment_ids: list[str] = []
        self._lock = asyncio.Lock()

    async def _request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        data: str | None = None,
    ) -> Any:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
            raise LidlError("address not allowed")
        try:
            async with self._session.request(
                method,
                url,
                headers=headers,
                data=data,
                allow_redirects=False,  # never carry a token to another address
                timeout=aiohttp.ClientTimeout(total=20),
            ) as response:
                body = await response.text()
                status = response.status
        except (aiohttp.ClientError, TimeoutError) as err:
            raise LidlUnreachable(f"Lidl is unreachable ({type(err).__name__})") from None
        # Only name the host: a path can hold the number of a receipt or a store.
        if not 200 <= status < 300:
            raise LidlError(f"{parts.hostname} answered {status}", status)
        if not body.strip():
            return None
        if body.strip().isdecimal():
            return body.strip()  # a card number: keep its leading zeros
        try:
            return json.loads(body)
        except ValueError:
            raise LidlError(f"no JSON from {parts.hostname}") from None

    async def _token_request(self, fields: dict[str, str]) -> None:
        basic = base64.b64encode(f"{CLIENT_ID}:secret".encode()).decode()
        answer = await self._request(
            "POST",
            TOKEN_URL,
            {
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            urlencode(fields),
        )
        if not isinstance(answer, dict) or not answer.get("access_token"):
            raise LidlError("no access token in the answer")
        self._access_token = answer["access_token"]
        self._segment_ids = []  # read them again now and then
        self._expires = time.monotonic() + int(answer.get("expires_in") or 600) - 60
        if new := answer.get("refresh_token"):
            self.refresh_token = new
            if self._on_refresh_token:
                self._on_refresh_token(new)

    async def exchange(self, login: Login, code: str) -> None:
        """Trade the one-time code for a refresh token."""
        await self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": login.verifier,
            }
        )
        if not self.refresh_token:
            raise LidlError("no refresh token in the answer")

    async def _access(self) -> str:
        async with self._lock:  # Lidl replaces the refresh token on every use
            if self._access_token and time.monotonic() < self._expires:
                return self._access_token
            if not self.refresh_token:
                raise LidlAuthError("not signed in")
            for attempt in range(2):
                try:
                    await self._token_request(
                        {
                            "grant_type": "refresh_token",
                            "refresh_token": self.refresh_token,
                        }
                    )
                    break
                except LidlError as err:
                    if err.status not in (400, 401):
                        raise
                    if attempt:
                        raise LidlAuthError("sign-in expired", err.status) from None
                # Lidl can refuse a brand-new token for a moment.
                await asyncio.sleep(RETRY_DELAY)
            assert self._access_token
            return self._access_token

    async def _call(self, method: str, url: str, **extra: str) -> Any:
        headers = {
            "Authorization": f"Bearer {await self._access()}",
            "Accept": "application/json",
            "Accept-Language": self._language,
            "App": "com.lidl.eci.lidlplus",
            "App-Version": "17.9.3",
            "Operating-System": "Android",
            "User-Agent": "ha-lidl-coupons",
            "Country": self._country,
            **extra,
        }
        try:
            return await self._request(
                method, url, headers, "{}" if method == "POST" else None
            )
        except LidlError as err:
            if err.status == 401:
                self._access_token = None
            raise

    async def _segments(self) -> list[str]:
        """Without these ids Lidl leaves out personal coupons."""
        try:
            raw = await self._call("GET", f"{SEGMENTS_URL}/{self._country}")
        except LidlAuthError:
            raise
        except LidlError as err:
            if err.refused:
                raise
            return []
        if isinstance(raw, dict):
            raw = next(
                (
                    raw[key]
                    for key in ("segmentIds", "segments", "ids", "data")
                    if isinstance(raw.get(key), list)
                ),
                [],
            )
        ids = [
            (item.get("id") or item.get("segmentId")) if isinstance(item, dict) else item
            for item in raw or []
        ]
        return [str(item) for item in ids if item]

    async def _segment_header(self) -> dict[str, str]:
        await self._access()  # a new token clears the remembered ids
        self._segment_ids = self._segment_ids or await self._segments()
        return {"Segment-Ids": ",".join(self._segment_ids)} if self._segment_ids else {}

    async def coupons(self) -> list[dict[str, Any]]:
        """Return all coupons as one flat list."""
        extra = await self._segment_header()
        answer = await self._call("GET", f"{COUPONS_URL}/v4/promotionslist", **extra)
        sections = answer.get("sections") if isinstance(answer, dict) else None
        if not isinstance(sections, list):
            raise LidlError("the coupon list has an unknown shape")
        coupons = [
            {"section": section.get("name"), **coupon}
            for section in sections
            for coupon in section.get("promotions") or []
        ]
        # Without these checks a renamed field would look like "no coupons".
        if sections and not any("promotions" in section for section in sections):
            raise LidlError("the coupon list has an unknown shape")
        if coupons and not any("id" in c and "isActivated" in c for c in coupons):
            raise LidlError("the coupons have an unknown shape")
        return coupons

    async def activate(self, coupon_id: str) -> None:
        """Activate one coupon."""
        await self._call(
            "POST",
            f"{COUPONS_URL}/v2/promotions/{quote(coupon_id, safe='')}/activation",
            **{"Action-Location": "COUPON_LIST", "Content-Type": "application/json"},
        )

    async def deactivate(self, coupon_id: str) -> None:
        """Turn one coupon off again."""
        await self._call(
            "DELETE",
            f"{COUPONS_URL}/v2/promotions/{quote(coupon_id, safe='')}/activation",
        )

    async def card(self) -> str:
        """Return the number of the Lidl Plus card."""
        answer = await self._call("GET", f"{CARD_URL}/{self._country}/loyalty")
        if not isinstance(answer, str) or not re.fullmatch(r"[!-~]{5,64}", answer):
            raise LidlError("the card has an unknown shape")
        return answer

    async def receipts(self, year_offset: int = 0) -> list[dict[str, Any]]:
        """Return the receipts of one calendar year, without their articles."""
        answer = await self._call(
            "GET", f"{TICKETS_URL}/{self._country}/tickets?yearOffset={year_offset}"
        )
        if not isinstance(answer, list):
            raise LidlError("the receipt list has an unknown shape")
        return answer

    async def receipt(self, receipt_id: str) -> dict[str, Any]:
        """Return one receipt with its printed text."""
        answer = await self._call(
            "GET", f"{TICKETS_URL}/{self._country}/tickets/{quote(receipt_id, safe='')}"
        )
        if not isinstance(answer, dict):
            raise LidlError("the receipt has an unknown shape")
        return answer

    async def _public(self, url: str) -> Any:
        """Read public information. Deliberately without the sign-in."""
        return await self._request(
            "GET",
            url,
            {
                "Accept": "application/json",
                "Accept-Language": self._language,
                "User-Agent": "ha-lidl-coupons",
            },
        )

    async def stores(self) -> list[dict[str, Any]]:
        """Return all stores of the country."""
        answer = await self._public(f"{STORES_URL}/{self._country}")
        if not isinstance(answer, list):
            raise LidlError("the store list has an unknown shape")
        return answer

    async def offers(self, store: str) -> Offers:
        """Return the weekly offers of a store."""
        address = f"{OFFERS_URL}/{self._country}/{quote(store, safe='')}/offers"
        return read_offers(store, await self._public(address))

    async def leaflets(self) -> list[dict[str, Any]]:
        """Return the current leaflets of the country."""
        return read_leaflets(
            await self._public(f"{LEAFLETS_URL}/{self._country}/Brochures")
        )

    async def points(self, store: str) -> Points:
        """Return the balance and all rewards."""
        extra = await self._segment_header()
        summary = await self._call(
            "GET", f"{POINTS_URL}/v2/{self._country}/summary", **extra
        )
        items: dict[str, dict[str, Any]] = {}
        for number in range(1, MAX_REWARD_PAGES + 1):
            query = urlencode(
                {
                    "languageCode": self._language,
                    "storeId": store,
                    "page": number,
                    "include": "items",
                }
            )
            page = await self._call(
                "GET",
                f"{POINTS_URL}/v10/{self._country}/marketplace/all?{query}",
                **extra,
            )
            items |= {item["id"]: item for item in page["items"]}
            if not page["items"] or len(items) >= page["total"]:
                break
        return read_points(summary, page, list(items.values()))

    async def exchange_reward(self, reward: Reward, store: str) -> None:
        """Spend points on a reward. Never repeat this by itself: it costs points."""
        await self._call(
            "POST",
            f"{POINTS_URL}/v2/{self._country}/exchange/{quote(reward.id, safe='')}?"
            + urlencode({"storeId": store}),
            **await self._segment_header(),
            **{"Content-Type": "application/json"},
        )

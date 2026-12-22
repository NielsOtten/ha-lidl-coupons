"""Sign in on Lidl's own site; Home Assistant never asks for the password."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_COUNTRY, CONF_LANGUAGE
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import CountrySelector, CountrySelectorConfig

from .api import LidlClient, LidlError, Login
from .const import (
    CONF_CALLBACK,
    CONF_REFRESH_TOKEN,
    COUNTRIES,
    DEFAULT_COUNTRY,
    DOMAIN,
    language_for,
)
from .web import async_forget, async_wait_for


class LidlConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the sign-in."""

    VERSION = 1
    _login: Login | None = None
    _code: str | None = None
    _country = DEFAULT_COUNTRY
    _language = COUNTRIES[DEFAULT_COUNTRY][0]

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the country of the Lidl Plus account."""
        if user_input is not None:
            self._country = user_input[CONF_COUNTRY]
            self._language = language_for(self._country, self.hass.config.language)
            return await self.async_step_method()
        home = self.hass.config.country
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_COUNTRY,
                        default=home if home in COUNTRIES else DEFAULT_COUNTRY,
                    ): CountrySelector(CountrySelectorConfig(countries=list(COUNTRIES)))
                }
            ),
        )

    async def async_step_method(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose how to pass on the one-time code."""
        return self.async_show_menu(
            step_id="method", menu_options=["bookmark", "login"]
        )

    async def async_step_bookmark(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait for the bookmark to send the code."""
        if user_input is not None:
            self._code = user_input["code"]
            return self.async_external_step_done(next_step_id="finish")
        self._login = Login(self._country, self._language)
        url = async_wait_for(self.hass, self.flow_id, self._login)
        return self.async_external_step(
            step_id="bookmark",
            url=url,
            # The browser may block the new tab, so the dialog has a link too. Without a
            # target the frontend would treat the link as one of its own pages.
            description_placeholders={
                "link": f'<a href="{escape(url)}" target="_blank">',
                "end": "</a>",
            },
        )

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Trade the code of the bookmark for a token."""
        assert self._login and self._code
        try:
            return await self._connect(self._login, self._code)
        except LidlError as err:
            return self.async_abort(
                reason="invalid_auth" if err.status else "cannot_connect"
            )

    async def _connect(self, login: Login, code: str) -> ConfigFlowResult:
        """Sign in and save the result."""
        client = LidlClient(
            async_get_clientsession(self.hass), self._country, self._language
        )
        await client.exchange(login, code)
        data = {
            CONF_COUNTRY: self._country,
            CONF_LANGUAGE: self._language,
            CONF_REFRESH_TOKEN: client.refresh_token,
        }
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates=data
            )
        return self.async_create_entry(title="Lidl Coupons", data=data)

    @callback
    def async_remove(self) -> None:
        """Forget the sign-in when the flow ends."""
        async_forget(self.hass, self.flow_id)

    async def async_step_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the Lidl link and take the callback address."""
        errors: dict[str, str] = {}
        if self._login is None:
            self._login = Login(self._country, self._language)
        if user_input is not None:
            try:
                code = self._login.code_from(user_input[CONF_CALLBACK])
                return await self._connect(self._login, code)
            except ValueError:
                errors["base"] = "invalid_callback"
            except LidlError as err:
                # A code works once, so the next try needs a new link.
                self._login = Login(self._country, self._language)
                errors["base"] = "invalid_auth" if err.status else "cannot_connect"
        return self.async_show_form(
            step_id="login",
            data_schema=vol.Schema({vol.Required(CONF_CALLBACK): str}),
            description_placeholders={"login_url": self._login.url},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Sign in again when Lidl no longer accepts the token."""
        self._country = entry_data.get(CONF_COUNTRY, DEFAULT_COUNTRY)
        self._language = entry_data.get(CONF_LANGUAGE, COUNTRIES[self._country][0])
        return await self.async_step_method()

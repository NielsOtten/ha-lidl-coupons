"""Sign in on Lidl's own site; Home Assistant never asks for the password."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import LidlClient, LidlError, Login
from .const import CONF_CALLBACK, CONF_REFRESH_TOKEN, DOMAIN


class LidlConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the sign-in."""

    VERSION = 1
    _login: Login | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the Lidl link and take the callback address."""
        errors: dict[str, str] = {}
        if self._login is None:
            self._login = Login()
        if user_input is not None:
            client = LidlClient(async_get_clientsession(self.hass))
            try:
                code = self._login.code_from(user_input[CONF_CALLBACK])
                await client.exchange(self._login, code)
            except ValueError:
                errors["base"] = "invalid_callback"
            except LidlError as err:
                # A code works once, so the next try needs a new link.
                self._login = Login()
                errors["base"] = "invalid_auth" if err.status else "cannot_connect"
            else:
                data = {CONF_REFRESH_TOKEN: client.refresh_token}
                if self.source == SOURCE_REAUTH:
                    return self.async_update_reload_and_abort(
                        self._get_reauth_entry(), data_updates=data
                    )
                return self.async_create_entry(title="Lidl Coupons", data=data)
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_CALLBACK): str}),
            description_placeholders={"login_url": self._login.url},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Sign in again when Lidl no longer accepts the token."""
        return await self.async_step_user()

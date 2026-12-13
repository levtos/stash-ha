"""Config flow for Stash HA."""

from __future__ import annotations

from typing import Any
import voluptuous as vol
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .client import StashClient, StashError, AuthError
from .flow import password, _normalised_url
from .const import CONF_URL, CONF_API_KEY

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

from .const import DOMAIN
from .flow import ConfigFlowHelper, OptionsFlowHelper


class StashHAConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._helper: ConfigFlowHelper | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if self._helper is None:
            self._helper = ConfigFlowHelper(self.hass, self)
        return await self._helper.async_step_module_step(user_input)

    async def async_step_module_step(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self.async_step_user(user_input)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return await self._credentials(
            self._get_reauth_entry(), "reauth_confirm", user_input
        )

    async def async_step_reconfigure(self, user_input=None):
        return await self._credentials(
            self._get_reconfigure_entry(), "reconfigure", user_input
        )

    async def _credentials(self, entry, step, user_input):
        errors = {}
        fields = {vol.Optional(CONF_API_KEY): password()}
        if step == "reconfigure":
            fields[vol.Required(CONF_URL, default=entry.data[CONF_URL])] = str
        if user_input is not None:
            url = _normalised_url(user_input.get(CONF_URL, entry.data[CONF_URL]))
            key = user_input.get(CONF_API_KEY, "")
            if not url:
                errors[CONF_URL] = "invalid_url"
            elif url != entry.data[CONF_URL]:
                errors[CONF_URL] = "different_server"
            else:
                try:
                    await StashClient(
                        url, async_get_clientsession(self.hass), key
                    ).validate()
                except StashError as exc:
                    errors["base"] = (
                        "invalid_auth"
                        if isinstance(exc, AuthError)
                        else "cannot_connect"
                    )
                else:
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_API_KEY: key}
                    )
        return self.async_show_form(
            step_id=step, data_schema=vol.Schema(fields), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return StashHAOptionsFlow()


class StashHAOptionsFlow(OptionsFlow):
    def __init__(self) -> None:
        self._helper: OptionsFlowHelper | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if self._helper is None:
            self._helper = OptionsFlowHelper(self.hass, self.config_entry, self)
        return await self._helper.async_step_init(user_input)

    async def async_step_source(self, user_input=None):
        return await self._helper.source(user_input)

    async def async_step_confirm(self, user_input=None):
        return await self._helper.confirm(user_input)

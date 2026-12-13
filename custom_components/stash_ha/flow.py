"""Config- und Options-Flow für Stash HA.

Eine Instanz pro Stash-Server: unique_id ist der GraphQL-Endpoint (URL).
Mehrere Server sind erlaubt; der gleiche Server wird aber nicht doppelt
hinzugefügt.

Add-Flow (1 Schritt `module_step`): URL + optionaler API-Key + optionaler
Player-Name + Poll-Intervall + Webhook-Flag + NSFW-Mode. Validierung über
`StashClient.validate()` (kurze GraphQL-Query auf `version`).
"""

from __future__ import annotations

import secrets
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, OptionsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import aiohttp_client, selector

from .client import StashClient, StashError, AuthError, endpoint
from .const import (
    CONF_API_KEY,
    CONF_MODULE_ID,
    CONF_NSFW_MODE,
    CONF_PLAYER_NAME,
    CONF_POLL_INTERVAL,
    CONF_URL,
    CONF_USE_WEBHOOK,
    DEFAULT_NSFW_MODE,
    DEFAULT_PLAYER_NAME,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_USE_WEBHOOK,
    MODULE_ID,
    NSFW_MODES,
)


def password():
    return selector.TextSelector(selector.TextSelectorConfig(type="password"))


def settings(opts, new=False):
    return {
        vol.Optional(
            CONF_PLAYER_NAME, default=opts.get(CONF_PLAYER_NAME, DEFAULT_PLAYER_NAME)
        ): str,
        vol.Optional(
            CONF_POLL_INTERVAL,
            default=opts.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
        ): vol.All(vol.Coerce(int), vol.Range(min=2, max=300)),
        vol.Optional(CONF_USE_WEBHOOK, default=opts.get(CONF_USE_WEBHOOK, False)): bool,
        vol.Optional(
            CONF_NSFW_MODE, default=opts.get(CONF_NSFW_MODE, DEFAULT_NSFW_MODE)
        ): vol.In(NSFW_MODES),
        vol.Required("slots", default=opts.get("slots", 2 if new else 4)): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=4)
        ),
        vol.Required("legacy", default=opts.get("legacy", not new)): bool,
        vol.Required("statistics", default=opts.get("statistics", not new)): bool,
        vol.Required("covers", default=opts.get("covers", True)): bool,
    }


def _user_schema(defaults=None):
    d = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_URL, default=d.get(CONF_URL, "")): str,
            vol.Optional(CONF_API_KEY): password(),
            **settings(d, True),
        }
    )


def _normalised_url(raw_url: str) -> str:
    """Append `/graphql` if missing — that is the only endpoint Stash exposes."""
    url = (raw_url or "").strip().rstrip("/")
    if not url:
        return url
    if not url.endswith("/graphql"):
        url = f"{url}/graphql"
    try:
        return endpoint(url)
    except StashError:
        return ""


# ---------------------------------------------------------------------------
# ConfigFlowHelper
# ---------------------------------------------------------------------------


class ConfigFlowHelper:
    def __init__(self, hass: HomeAssistant, flow) -> None:
        self.hass = hass
        self.flow = flow

    async def async_step_init(self) -> FlowResult:
        return self.flow.async_show_form(
            step_id="module_step",
            data_schema=_user_schema(),
        )

    async def async_step_module_step(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is None:
            return self.flow.async_show_form(
                step_id="module_step",
                data_schema=_user_schema(),
            )

        url = _normalised_url(user_input.get(CONF_URL, ""))
        if not url:
            return self.flow.async_show_form(
                step_id="module_step",
                data_schema=_user_schema(user_input),
                errors={CONF_URL: "invalid_url"},
            )

        # One config entry per unique Stash endpoint.
        await self.flow.async_set_unique_id(f"{MODULE_ID}:{url}")
        self.flow._abort_if_unique_id_configured()

        api_key = user_input.get(CONF_API_KEY, "") or ""
        session = aiohttp_client.async_get_clientsession(self.hass)
        client = StashClient(url, session, api_key)
        try:
            await client.validate()
        except StashError as err:
            return self.flow.async_show_form(
                step_id="module_step",
                data_schema=_user_schema(user_input),
                errors={
                    "base": "invalid_auth"
                    if isinstance(err, AuthError)
                    else "cannot_connect"
                },
            )
        except Exception:  # noqa: BLE001
            return self.flow.async_show_form(
                step_id="module_step",
                data_schema=_user_schema(user_input),
                errors={"base": "cannot_connect"},
            )

        title = f"Stash @ {url}"
        data = {
            CONF_MODULE_ID: MODULE_ID,
            CONF_URL: url,
            CONF_API_KEY: api_key,
        }
        options = {
            **{
                k: user_input.get(k, v)
                for k, v in {
                    "slots": 2,
                    "statistics": False,
                    "legacy": False,
                    "covers": True,
                }.items()
            },
            CONF_PLAYER_NAME: user_input.get(CONF_PLAYER_NAME, DEFAULT_PLAYER_NAME),
            CONF_POLL_INTERVAL: int(
                user_input.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)
            ),
            CONF_USE_WEBHOOK: bool(
                user_input.get(CONF_USE_WEBHOOK, DEFAULT_USE_WEBHOOK)
            ),
            CONF_NSFW_MODE: user_input.get(CONF_NSFW_MODE, DEFAULT_NSFW_MODE),
        }
        return self.flow.async_create_entry(title=title, data=data, options=options)


# ---------------------------------------------------------------------------
# OptionsFlowHelper
# ---------------------------------------------------------------------------


class OptionsFlowHelper:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, flow: OptionsFlow):
        self.hass = hass
        self.entry = entry
        self.flow = flow
        self.selected = {}
        self.sources = []
        self.clear = False
        self.secret = None

    async def async_step_init(self, user_input=None):
        opts = self.entry.options
        if user_input is None:
            return self.flow.async_show_form(
                step_id="init",
                data_schema=vol.Schema(
                    {
                        **settings(opts),
                        vol.Required(
                            "identify", default=bool(opts.get("identify_source"))
                        ): bool,
                        vol.Optional("rotate", default=False): bool,
                        vol.Optional("clear_history", default=False): bool,
                    }
                ),
            )
        self.selected = dict(user_input)
        self.clear = self.selected.pop("clear_history", False)
        rotate = self.selected.pop("rotate", False)
        if self.selected.get(CONF_USE_WEBHOOK):
            old = opts.get("webhook_secret")
            self.secret = secrets.token_urlsafe(32) if rotate or not old else old
            self.selected["webhook_secret"] = self.secret
        if self.selected.pop("identify", False):
            try:
                self.sources = await self.entry.runtime_data.client.sources()
            except (StashError, AttributeError):
                self.sources = []
            if not self.sources:
                return self.flow.async_abort(reason="no_sources")
            return await self.source()
        return await self.confirm()

    async def source(self, user_input=None):
        if user_input is None:
            return self.flow.async_show_form(
                step_id="source",
                data_schema=vol.Schema(
                    {vol.Required("identify_source"): vol.In(self.sources)}
                ),
            )
        self.selected["identify_source"] = user_input["identify_source"]
        return await self.confirm()

    async def confirm(self, user_input=None):
        if user_input is None:
            from homeassistant.helpers import entity_registry as er

            affected = []
            for e in er.async_entries_for_config_entry(
                er.async_get(self.hass), self.entry.entry_id
            ):
                suffix = e.unique_id.removeprefix(f"stash_ha_{self.entry.entry_id}_")
                if (
                    suffix.startswith("slot_")
                    and int(suffix.split("_")[1]) > self.selected["slots"]
                    or not self.selected["legacy"]
                    and suffix.endswith(
                        ("_tags", "_studio", "_performers", "_display_text")
                    )
                    or not self.selected["statistics"]
                    and (suffix.endswith("_count") or suffix == "version")
                    or not self.selected["covers"]
                    and suffix.endswith("cover")
                ):
                    affected.append(e.entity_id)
            return self.flow.async_show_form(
                step_id="confirm",
                description_placeholders={
                    "affected": ", ".join(affected) or "—",
                    "destination": self.selected.get("identify_source", "—"),
                    "secret": self.secret or "—",
                    "delete": "✓" if self.clear else "—",
                },
                data_schema=vol.Schema({vol.Required("confirm"): bool}),
            )
        if not user_input["confirm"]:
            return self.flow.async_abort(reason="cancelled")
        if self.clear:
            await self.entry.runtime_data.playback.clear()
        return self.flow.async_create_entry(title="", data=self.selected)

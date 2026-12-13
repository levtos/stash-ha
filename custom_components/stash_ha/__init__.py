"""Stash HA standalone Home Assistant integration."""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from .coordinator import store_for
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.core import ServiceCall

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from ._spec import SPEC
from .client import StashClient
from .const import (
    CONF_API_KEY,
    CONF_POLL_INTERVAL,
    CONF_URL,
    CONF_USE_WEBHOOK,
    DATA_SERVICES_REGISTERED,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
    MODULE_ID,
    service_name,
)
from .coordinator import StashLibraryCoordinator, StashPlaybackCoordinator
from .entities import async_get_entities  # re-export
from .flow import ConfigFlowHelper, OptionsFlowHelper  # re-export
from .services_impl import SERVICES  # re-export
from .webhook import StashWebhookView

_LOGGER = logging.getLogger(__name__)

PLATFORMS: tuple[Platform, ...] = (
    Platform.SENSOR,
    Platform.IMAGE,
    Platform.MEDIA_PLAYER,
)

__all__ = [
    "SPEC",
    "SERVICES",
    "ConfigFlowHelper",
    "OptionsFlowHelper",
    "async_setup_entry",
    "async_unload_entry",
    "async_get_entities",
]


@dataclass(slots=True)
class Runtime:
    client: StashClient
    playback: StashPlaybackCoordinator
    library: StashLibraryCoordinator | None


type StashEntry = ConfigEntry[Runtime]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    hass.data.setdefault(DOMAIN, {})
    hass.http.register_view(StashWebhookView(hass))
    await _async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: StashEntry) -> bool:
    if entry.options.get(CONF_USE_WEBHOOK) and not entry.options.get("webhook_secret"):
        hass.config_entries.async_update_entry(
            entry,
            options={**entry.options, "webhook_secret": secrets.token_urlsafe(32)},
        )
    client = StashClient(
        entry.data[CONF_URL],
        async_get_clientsession(hass),
        entry.data.get(CONF_API_KEY, ""),
    )
    playback = StashPlaybackCoordinator(
        hass,
        client,
        entry,
        int(entry.options.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)),
    )
    library = (
        StashLibraryCoordinator(hass, client, entry)
        if entry.options.get("statistics", True)
        else None
    )
    entry.runtime_data = Runtime(client, playback, library)
    await playback.restore()
    await playback.async_refresh()
    if library:
        await library.async_refresh()
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await playback.close()
        raise
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry: StashEntry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.playback.close()
    return True


async def async_remove_entry(hass, entry):
    await store_for(hass, entry).async_remove()


async def _async_register_services(hass: HomeAssistant) -> None:
    if hass.data[DOMAIN].get(DATA_SERVICES_REGISTERED):
        return

    for action, sdef in SERVICES.items():
        full = service_name(MODULE_ID, action)
        if hass.services.has_service(DOMAIN, full):
            continue

        async def _handle(call: ServiceCall, _handler=sdef.handler) -> Any:
            return await _handler(hass, call)

        hass.services.async_register(DOMAIN, full, _handle, schema=sdef.schema)
        _LOGGER.debug("registered service %s.%s", DOMAIN, full)

    hass.data[DOMAIN][DATA_SERVICES_REGISTERED] = True

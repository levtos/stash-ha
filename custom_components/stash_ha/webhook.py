"""One HA route. Only loaded entries with a matching credential can refresh."""

from __future__ import annotations
from time import monotonic
from secrets import compare_digest
from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from .const import DOMAIN, MODULE_ID, CONF_USE_WEBHOOK


def webhook_url(entry_id):
    return f"/api/{DOMAIN}/{MODULE_ID}/webhook/{entry_id}"


class StashWebhookView(HomeAssistantView):
    requires_auth = False
    url = webhook_url("{entry_id}")
    name = f"api:{DOMAIN}:refresh"

    def __init__(self, hass):
        self.hass = hass

    async def post(self, request, entry_id):
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if (
            not entry
            or entry.domain != DOMAIN
            or entry.state.value != "loaded"
            or not entry.options.get(CONF_USE_WEBHOOK)
        ):
            raise web.HTTPNotFound()
        secret = entry.options.get("webhook_secret")
        supplied = request.headers.get("X-Stash-Webhook", "")
        if not secret or not compare_digest(secret.encode(), supplied.encode()):
            raise web.HTTPForbidden()
        playback = entry.runtime_data.playback
        now = monotonic()
        if playback.closed or now < playback.webhook_after:
            raise web.HTTPTooManyRequests()
        hint = request.headers.get("X-Stash-Scene")
        if hint is not None:
            if not hint.isascii() or not hint.isdigit() or len(hint) > 20:
                raise web.HTTPBadRequest()
            playback.hint(hint, now)
        playback.webhook_after = now + 2
        await playback.async_request_refresh()
        return web.Response(status=204)

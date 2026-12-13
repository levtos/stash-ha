"""Resolve an explicit config entry before every mutation."""

from __future__ import annotations

import math
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from .client import StashError
from .const import DOMAIN
from .services import ServiceDef


def positive(value):
    if not math.isfinite(value) or value < 0:
        raise vol.Invalid("Invalid position")
    return value


def service(action):
    fields = {vol.Optional("config_entry_id"): vol.All(str, vol.Length(min=1))}
    if action in ("generate_screenshot", "save_activity"):
        fields[vol.Required("scene_id")] = vol.All(
            vol.Coerce(str), vol.Match(r"^[0-9]{1,20}$")
        )
    if action == "save_activity":
        fields[vol.Required("position")] = vol.All(vol.Coerce(float), positive)

    async def handle(hass, call):
        target = call.data.get("config_entry_id")
        entries = [
            entry
            for entry in hass.config_entries.async_entries(DOMAIN)
            if target is None or entry.entry_id == target
        ]
        if len(entries) != 1 or entries[0].state.value != "loaded":
            raise ServiceValidationError(
                "Select exactly one loaded Stash config_entry_id"
            )
        entry = entries[0]
        runtime = entry.runtime_data
        client = runtime.client
        try:
            if action == "save_activity":
                await client.save_activity(call.data["scene_id"], call.data["position"])
            elif action == "generate_screenshot":
                await client.generate_screenshot(call.data["scene_id"])
                runtime.playback.invalidate()
            else:
                await client.metadata(action, entry.options.get("identify_source"))
                runtime.playback.invalidate()
                return
            await runtime.playback.async_request_refresh()
        except StashError as exc:
            raise HomeAssistantError(
                f"Stash action failed ({type(exc).__name__}). Check server and source approval."
            ) from None

    return ServiceDef(handler=handle, schema=vol.Schema(fields))


SERVICES = {
    name: service(name)
    for name in (
        "metadata_scan",
        "metadata_clean",
        "metadata_generate",
        "metadata_auto_tag",
        "metadata_identify",
        "generate_screenshot",
        "save_activity",
    )
}

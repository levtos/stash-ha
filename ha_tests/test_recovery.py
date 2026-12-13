"""Cold restore, HTTP hint, storage cleanup and invalid payload contracts."""

from datetime import datetime, timezone
from time import time
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from homeassistant.helpers import entity_registry as er
from custom_components.stash_ha.client import StashClient
from custom_components.stash_ha.coordinator import store_for
from custom_components.stash_ha.webhook import StashWebhookView

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


def setup(hass):
    entry = MockConfigEntry(
        domain="stash_ha",
        data={"url": "https://example.invalid/graphql"},
        options={"statistics": False, "use_webhook": True, "legacy": False},
    )
    entry.add_to_hass(hass)
    return entry


async def test_hint_and_open_restore(hass):
    entry = setup(hass)
    duration = 0

    async def query(self, query, variables=None):
        if "Details" in query:
            return {"findScenes": {"scenes": [{"id": "13", "title": "Synthetic"}]}}
        tracked = (
            [{"id": "13", "play_duration": duration, "last_played_at": None}]
            if "13" in variables["ids"]
            else []
        )
        return {"findScenes": {"scenes": []}, "tracked": {"scenes": tracked}}

    with patch.object(StashClient, "query", query):
        assert await hass.config_entries.async_setup(entry.entry_id)
        pb = entry.runtime_data.playback
        request = SimpleNamespace(
            headers={
                "X-Stash-Webhook": entry.options["webhook_secret"],
                "X-Stash-Scene": "13",
            }
        )
        await StashWebhookView(hass).post(request, entry.entry_id)
        await pb.async_refresh()
        assert pb.engine.quality == "idle"
        duration = 3
        await pb.async_refresh()
        assert (
            pb.engine.quality == "active" and pb.history.current["distinct_count"] == 1
        )
        assert await hass.config_entries.async_reload(entry.entry_id)
        pb = entry.runtime_data.playback
        assert (
            pb.engine.quality != "active" and pb.history.current and not pb.history.done
        )
        duration = 6
        await pb.async_refresh()
        assert pb.engine.quality == "active" and pb.history.current["has_gaps"]
        await pb.clear()
        assert not pb.history.current and not pb.history.done
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert not await store_for(hass, entry).async_load()


async def test_corrupt_storage_and_projected_updates(hass):
    entry = setup(hass)
    store = store_for(hass, entry)
    await store.async_save({"completed": {"scenes": "broken"}})
    stamp = datetime.fromtimestamp(time() - 2, timezone.utc).isoformat()

    async def query(self, query, variables=None):
        if "Details" in query:
            return {"findScenes": {"scenes": [{"id": "7", "title": "Fixture"}]}}
        scene = {"id": "7", "play_duration": 4, "last_played_at": stamp}
        return {"findScenes": {"scenes": [scene]}, "tracked": {"scenes": [scene]}}

    with patch.object(StashClient, "query", query):
        assert await hass.config_entries.async_setup(entry.entry_id)
        pb = entry.runtime_data.playback
        assert pb.history.error and not pb.history.done
        calls = []
        remove = pb.async_add_listener(lambda: calls.append(1))
        await pb.async_refresh()
        assert not calls
        pb.engine.active["7"] -= 31
        await pb.async_refresh()
        assert calls == [1]
        remove()
        reg = er.async_get(hass)
        eid = reg.async_get_entity_id(
            "sensor", "stash_ha", f"stash_ha_{entry.entry_id}_last_played_title"
        )
        assert (
            hass.states.get(eid).attributes["last_playback_group"]["distinct_count"]
            == 1
        )
        from custom_components.stash_ha.entities import _LastPlayedTitleSensor

        assert "last_playback_group" in _LastPlayedTitleSensor._unrecorded_attributes
        await hass.config_entries.async_remove(entry.entry_id)
        assert not await store_for(hass, entry).async_load()

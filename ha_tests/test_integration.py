"""Exercise the real HA registry, coordinator, services and entry lifecycle."""

from unittest.mock import patch
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from homeassistant.helpers import entity_registry as er
from homeassistant.config_entries import ConfigEntryState
from custom_components.stash_ha.client import StashClient, Offline, Invalid
from custom_components.stash_ha.webhook import StashWebhookView
from aiohttp import web
from types import SimpleNamespace


@pytest.fixture(autouse=True)
def auto_enable(enable_custom_integrations):
    yield


def config(hass, options):
    entry = MockConfigEntry(
        domain="stash_ha",
        data={"url": "https://example.invalid/graphql"},
        options=options,
    )
    entry.add_to_hass(hass)
    return entry


async def empty(self, query, variables=None):
    if "Activity" in query:
        return {"findScenes": {"scenes": []}, "tracked": {"scenes": []}}
    raise AssertionError("Unexpected query")


async def library(self):
    return {
        "version": "1",
        **dict.fromkeys(
            (
                "scenes",
                "movies",
                "performers",
                "studios",
                "tags",
                "images",
                "galleries",
                "markers",
            ),
            0,
        ),
    }


@pytest.mark.parametrize("slots,count", [(1, 9), (2, 12), (3, 15), (4, 18), (None, 43)])
async def test_profile(hass, slots, count):
    entry = config(
        hass, {"slots": slots, "legacy": False, "statistics": False} if slots else {}
    )
    with (
        patch.object(StashClient, "query", empty),
        patch.object(StashClient, "library", library),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        registry = er.async_get(hass)
        entities = er.async_entries_for_config_entry(registry, entry.entry_id)
        assert len(entities) == count
        assert all(hass.states.get(e.entity_id) for e in entities)

        def state(key):
            return hass.states.get(
                next(e.entity_id for e in entities if e.unique_id.endswith("_" + key))
            ).state

        assert state("currently_playing") == "Kein Stream aktiv"
        assert state("slot_1_player") == "idle"
        assert state("active_streams") == "0"
        assert bool(entry.runtime_data.library) == (slots is None)
        if slots == 4:
            for n in (1, 4):
                hass.config_entries.async_update_entry(
                    entry, options={**entry.options, "slots": n}
                )
                await hass.async_block_till_done()
                assert (
                    len(er.async_entries_for_config_entry(registry, entry.entry_id))
                    == 18
                )
                assert (
                    len(
                        [
                            e
                            for e in entities
                            if hass.states.get(e.entity_id)
                            and hass.states.get(e.entity_id).state != "unavailable"
                        ]
                    )
                    == 6 + 3 * n
                )
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_webhook(hass):
    entry = config(hass, {"statistics": False, "use_webhook": True})
    view = StashWebhookView(hass)
    request = SimpleNamespace(headers={})
    with patch.object(StashClient, "query", empty):
        assert await hass.config_entries.async_setup(entry.entry_id)
        with pytest.raises(web.HTTPForbidden):
            await view.post(request, entry.entry_id)
        request.headers["X-Stash-Webhook"] = entry.data["webhook_secret"]
        assert (await view.post(request, entry.entry_id)).status == 204
        with pytest.raises(web.HTTPTooManyRequests):
            await view.post(request, entry.entry_id)
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert (await view.post(request, entry.entry_id)).status == 204
        assert await hass.config_entries.async_unload(entry.entry_id)
        with pytest.raises(web.HTTPNotFound):
            await view.post(request, entry.entry_id)


async def test_live_and_restore(hass):
    entry = config(hass, {"statistics": False, "slots": 1, "legacy": False})
    duration = 0
    error = None

    async def query(self, query, variables=None):
        if error:
            raise error
        if "Details" in query:
            return {"findScenes": {"scenes": [{"id": "7", "title": None}]}}
        return {
            "findScenes": {
                "scenes": [
                    {
                        "id": "7",
                        "play_duration": duration,
                        "last_played_at": "2020-01-01T00:00:00Z",
                    }
                ]
            },
            "tracked": {"scenes": []},
        }

    with patch.object(StashClient, "query", query):
        assert await hass.config_entries.async_setup(entry.entry_id)
        pb = entry.runtime_data.playback
        duration = 10
        await pb.async_refresh()

        def state(key):
            entity = next(
                e
                for e in er.async_entries_for_config_entry(
                    er.async_get(hass), entry.entry_id
                )
                if e.unique_id.endswith("_" + key)
            )
            return hass.states.get(entity.entity_id)

        assert state("slot_1_player").state == "playing"
        assert state("slot_1_title").state == "unknown"
        assert state("slot_1_player").attributes["scene_id"] == "7"
        for error in (Invalid(), Offline()):
            await pb.async_refresh()
            assert state("active_streams").state == "unavailable"
            assert pb.history.current and not pb.history.done
        error = None
        pb.engine.active["7"] -= 31
        await pb.async_refresh()
        assert state("active_streams").state == "0"
        assert pb.history.done
        error = Offline()
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert entry.runtime_data.playback.history.done["distinct_count"] == 1
        assert state("active_streams").state == "unavailable"
        assert await hass.config_entries.async_unload(entry.entry_id)

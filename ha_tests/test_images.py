"""Exercise the actual HA player and image components together."""

from unittest.mock import patch
import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.components.media_player import DATA_COMPONENT
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.stash_ha.client import StashClient


@pytest.mark.usefixtures("enable_custom_integrations")
@pytest.mark.parametrize(
    "mode,images", [("blur", True), ("full", False), ("hidden", True)]
)
async def test_protected_player(hass, mode, images):
    entry = MockConfigEntry(
        domain="stash_ha",
        data={"url": "https://example.invalid/graphql"},
        options={
            "statistics": False,
            "slots": 1,
            "legacy": False,
            "nsfw_mode": mode,
            "covers": images,
        },
    )
    entry.add_to_hass(hass)
    duration = 0

    async def query(self, query, variables=None):
        if "Details" in query:
            return {
                "findScenes": {
                    "scenes": [
                        {
                            "id": "9",
                            "title": "Example",
                            "studio": {"name": "Studio"},
                            "paths": {
                                "screenshot": "https://private.invalid/scene/9/screenshot?t=1"
                            },
                        }
                    ]
                }
            }
        return {
            "findScenes": {
                "scenes": [
                    {
                        "id": "9",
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
        await hass.async_block_till_done()
        reg = er.async_get(hass)
        for suffix in ("player", "slot_1_player"):
            player = reg.async_get_entity_id(
                "media_player", "stash_ha", f"stash_ha_{entry.entry_id}_{suffix}"
            )
            state = hass.states.get(player)
            assert state.state == "playing"
            assert "private.invalid" not in str(state.attributes)
            if suffix == "slot_1_player":
                assert state.attributes["display_text"] == "Example — Studio"
            pic = state.attributes.get("entity_picture")
            if mode == "hidden":
                assert not pic
            else:
                assert pic.startswith(("/api/image_proxy/", "/api/media_player_proxy/"))
                with patch.object(pb.covers, "get", return_value=b"processed"):
                    assert await hass.data[DATA_COMPONENT].get_entity(
                        player
                    ).async_get_media_image() == (b"processed", "image/jpeg")
        assert await hass.config_entries.async_unload(entry.entry_id)

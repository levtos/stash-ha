"""Entities für Stash HA: 9 library sensors + 4 playback sensors + 1 image
+ 1 media_player.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.components.media_player import MediaPlayerEntity
from homeassistant.components.media_player.const import (
    MediaPlayerEntityFeature,
    MediaType,
)
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_IDLE, STATE_PLAYING, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    CONF_PLAYER_NAME,
    DEFAULT_PLAYER_NAME,
    DOMAIN,
    MODULE_ID,
    SLOT_COUNT,
    SLOT_EMPTY_TITLE,
    UID_ACTIVE_STREAMS,
    UID_COVER,
    UID_CURRENTLY_PLAYING,
    UID_GALLERIES,
    UID_IMAGES,
    UID_LAST_PLAYED_AT,
    UID_LAST_PLAYED_TITLE,
    UID_MARKERS,
    UID_MOVIES,
    UID_PERFORMERS,
    UID_PLAYER,
    UID_SCENES,
    UID_STUDIOS,
    UID_TAGS,
    UID_VERSION,
    uid_slot_cover,
    uid_slot_display_text,
    uid_slot_media_player,
    uid_slot_performers,
    uid_slot_studio,
    uid_slot_tags,
    uid_slot_title,
    unique_id,
)
from .coordinator import (
    StashLibraryCoordinator,
    StashPlaybackCoordinator,
)
from .playback_logic import (
    current_playing_title,
    slot_display_text,
    slot_performers,
    slot_studio,
    slot_tags,
)

_LOGGER = logging.getLogger(__name__)


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    player_name = entry.options.get(CONF_PLAYER_NAME, DEFAULT_PLAYER_NAME)
    return DeviceInfo(
        identifiers={(DOMAIN, f"{MODULE_ID}_{entry.entry_id}")},
        name=player_name,
        manufacturer="Stash",
        model="Stash Player",
    )


async def async_get_entities(
    hass: HomeAssistant, entry: ConfigEntry, platform: Platform
) -> list:
    runtime = entry.runtime_data
    library = runtime.library
    playback = runtime.playback
    client = runtime.client
    slots = entry.options.get("slots", SLOT_COUNT)
    if platform == Platform.SENSOR:
        return [
            *(
                [
                    _LibCountSensor(
                        library, entry, UID_SCENES, "Scenes", "mdi:filmstrip", "scenes"
                    ),
                    _LibCountSensor(
                        library,
                        entry,
                        UID_MOVIES,
                        "Movies",
                        "mdi:movie-open-outline",
                        "movies",
                    ),
                    _LibCountSensor(
                        library,
                        entry,
                        UID_PERFORMERS,
                        "Performers",
                        "mdi:account-multiple",
                        "performers",
                    ),
                    _LibCountSensor(
                        library,
                        entry,
                        UID_STUDIOS,
                        "Studios",
                        "mdi:office-building",
                        "studios",
                    ),
                    _LibCountSensor(
                        library, entry, UID_TAGS, "Tags", "mdi:tag-multiple", "tags"
                    ),
                    _LibCountSensor(
                        library,
                        entry,
                        UID_IMAGES,
                        "Images",
                        "mdi:image-multiple-outline",
                        "images",
                    ),
                    _LibCountSensor(
                        library,
                        entry,
                        UID_GALLERIES,
                        "Galleries",
                        "mdi:image-album",
                        "galleries",
                    ),
                    _LibCountSensor(
                        library,
                        entry,
                        UID_MARKERS,
                        "Markers",
                        "mdi:bookmark-multiple-outline",
                        "markers",
                    ),
                    _VersionSensor(library, entry),
                ]
                if library
                else []
            ),
            _ActiveStreamCountSensor(playback, entry),
            _CurrentlyPlayingSensor(playback, entry),
            _LastPlayedTitleSensor(playback, entry),
            _LastPlayedAtSensor(playback, entry),
            *(_SlotTitleSensor(playback, entry, n) for n in range(1, slots + 1)),
            *(
                _SlotMetaSensor(playback, entry, n, kind)
                for n in range(1, slots + 1)
                for kind in _SLOT_META
                if entry.options.get("legacy", True)
            ),
        ]
    if platform == Platform.IMAGE and entry.options.get("covers", True):
        return [
            _CoverImage(playback, entry, hass),
            *(_SlotCoverImage(playback, entry, hass, n) for n in range(1, slots + 1)),
        ]
    if platform == Platform.MEDIA_PLAYER:
        return [
            _MediaPlayer(playback, entry, client),
            *(
                _SlotMediaPlayer(playback, entry, client, n)
                for n in range(1, slots + 1)
            ),
        ]
    return []


# ------------------------------------------------------------- library sensors


class _LibCountSensor(CoordinatorEntity[StashLibraryCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: StashLibraryCoordinator,
        entry: ConfigEntry,
        suffix: str,
        name: str,
        icon: str,
        data_key: str,
    ) -> None:
        super().__init__(coordinator)
        self._key = data_key
        self._attr_unique_id = unique_id(MODULE_ID, entry.entry_id, suffix)
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = "items"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self._key)


class _VersionSensor(CoordinatorEntity[StashLibraryCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_icon = "mdi:information-outline"

    def __init__(
        self, coordinator: StashLibraryCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = unique_id(MODULE_ID, entry.entry_id, UID_VERSION)
        self._attr_name = "Version"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("version")


# ----------------------------------------------------------- playback sensors


def _short(value):
    return value[:255] if value else None


class _Live:
    @property
    def available(self):
        data = self.coordinator.data or {}
        slot = getattr(self, "_slot", None)
        return (
            self.coordinator.last_update_success
            and data.get("quality") in ("active", "idle", "stale")
            and (
                slot not in data.get("uncertain", [])
                if slot
                else data.get("quality") != "stale"
            )
        )

    async def _image(self):
        if not self.available:
            return None
        scene = self._scene
        result = await self.coordinator.covers.get(scene)
        return result if self.available and scene == self._scene else None


class _ActiveStreamCountSensor(
    _Live, CoordinatorEntity[StashPlaybackCoordinator], SensorEntity
):
    _attr_has_entity_name = True
    _attr_icon = "mdi:play-network"
    _attr_native_unit_of_measurement = "streams"

    def __init__(
        self, coordinator: StashPlaybackCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = unique_id(MODULE_ID, entry.entry_id, UID_ACTIVE_STREAMS)
        self._attr_name = "Active Streams"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> int:
        return (self.coordinator.data or {}).get("active_stream_count")


class _CurrentlyPlayingSensor(
    _Live, CoordinatorEntity[StashPlaybackCoordinator], SensorEntity
):
    _attr_has_entity_name = True
    _attr_icon = "mdi:play-box-multiple"

    def __init__(
        self, coordinator: StashPlaybackCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = unique_id(
            MODULE_ID, entry.entry_id, UID_CURRENTLY_PLAYING
        )
        self._attr_name = "Currently Playing"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> str | None:
        # Multiple active scenes are separate titles — never join them into a
        # combined "A | B" state (that would make Title Classifier store a bogus
        # A|B catalog entry). The most-recently-active title only; the separate
        # titles stay in extra_state_attributes below.
        scenes = (self.coordinator.data or {}).get("scenes") or []
        return _short(current_playing_title(scenes)) if scenes else SLOT_EMPTY_TITLE

    @property
    def extra_state_attributes(self) -> dict:
        scenes = (self.coordinator.data or {}).get("scenes") or []
        return {
            "titles": [s.get("title") for s in scenes if s.get("title")],
            "scene_ids": [str(s.get("id")) for s in scenes if s.get("id")],
            "count": (self.coordinator.data or {}).get("active_stream_count"),
            "slot_overflow": (self.coordinator.data or {}).get("slot_overflow"),
        }


class _SlotTitleSensor(
    _Live, CoordinatorEntity[StashPlaybackCoordinator], SensorEntity
):
    """Fixed slot sensor: the title of the scene stuck to this slot, or None.

    One observable state per active scene so the Title Classifier can watch each
    active stream as a separate source. Empty slots report None — never an
    "idle" string — so no bogus catalog entry is created. Slot assignment is
    sticky (see playback_logic.assign_slots): a scene keeps its slot until it
    stops, so the state does not flap when the scene order changes.
    """

    _attr_has_entity_name = True
    _attr_icon = "mdi:play-box-outline"

    def __init__(
        self,
        coordinator: StashPlaybackCoordinator,
        entry: ConfigEntry,
        slot: int,
    ) -> None:
        super().__init__(coordinator)
        self._slot = slot
        self._attr_unique_id = unique_id(
            MODULE_ID, entry.entry_id, uid_slot_title(slot)
        )
        self._attr_name = f"Slot {slot} Title"
        self._attr_device_info = _device_info(entry)

    @property
    def _scene(self) -> dict[str, Any] | None:
        slots = (self.coordinator.data or {}).get("slots") or {}
        return slots.get(self._slot)

    @property
    def native_value(self) -> str:
        # Empty slot ⇒ the fixed placeholder (meant for the TC ignore list),
        # never None/"Unbekannt".
        return _short(self._scene.get("title")) if self._scene else SLOT_EMPTY_TITLE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        scene = self._scene
        if not scene:
            return {"slot": self._slot, "scene_id": None}
        studio = scene.get("studio") or {}
        performers = scene.get("performers") or []
        tags = scene.get("tags") or []
        scene_id = scene.get("id")
        return {
            "slot": self._slot,
            "scene_id": str(scene_id) if scene_id is not None else None,
            "title": scene.get("title"),
            "cover_url": None,
            "metadata_quality": "known" if scene.get("title") else "unknown",
            "display_text": slot_display_text(scene, None),
            "studio": studio.get("name"),
            "performers": [p.get("name") for p in performers if p.get("name")],
            "tags": [t.get("name") for t in tags if t.get("name")],
            "last_played_at": scene.get("last_played_at"),
            "resume_time": scene.get("resume_time"),
        }


# kind -> (name, icon, formatter, uid_suffix_fn)
_SLOT_META = {
    "studio": ("Studio", "mdi:office-building", slot_studio, uid_slot_studio),
    "performers": (
        "Performers",
        "mdi:account-multiple",
        slot_performers,
        uid_slot_performers,
    ),
    "tags": ("Tags", "mdi:tag-multiple", slot_tags, uid_slot_tags),
    "display_text": (
        "Display Text",
        "mdi:card-text",
        slot_display_text,
        uid_slot_display_text,
    ),
}


class _SlotMetaSensor(_Live, CoordinatorEntity[StashPlaybackCoordinator], SensorEntity):
    """Per-slot metadata text sensor (studio / performers / tags / display text).

    Reuses the sticky slot data from the coordinator; empty slots report the
    fixed placeholder instead of None/"Unbekannt".
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: StashPlaybackCoordinator,
        entry: ConfigEntry,
        slot: int,
        kind: str,
    ) -> None:
        super().__init__(coordinator)
        self._slot = slot
        name, icon, self._fmt, uid_fn = _SLOT_META[kind]
        self._attr_unique_id = unique_id(MODULE_ID, entry.entry_id, uid_fn(slot))
        self._attr_name = f"Slot {slot} {name}"
        self._attr_icon = icon
        self._attr_device_info = _device_info(entry)

    @property
    def _scene(self) -> dict[str, Any] | None:
        slots = (self.coordinator.data or {}).get("slots") or {}
        return slots.get(self._slot)

    @property
    def native_value(self) -> str | None:
        return _short(self._fmt(self._scene, None if self._scene else SLOT_EMPTY_TITLE))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        scene = self._scene
        scene_id = scene.get("id") if scene else None
        return {
            "slot": self._slot,
            "scene_id": str(scene_id) if scene_id is not None else None,
        }


class _Historical:
    @property
    def available(self):
        return (
            bool(self.coordinator.last_played or self.coordinator.group)
            or self.coordinator.last_update_success
        )


class _LastPlayedTitleSensor(
    _Historical, CoordinatorEntity[StashPlaybackCoordinator], SensorEntity
):
    _unrecorded_attributes = frozenset({"last_playback_group"})
    _attr_has_entity_name = True
    _attr_icon = "mdi:history"

    def __init__(
        self, coordinator: StashPlaybackCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = unique_id(
            MODULE_ID, entry.entry_id, UID_LAST_PLAYED_TITLE
        )
        self._attr_name = "Last Played"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> str | None:
        lp = self.coordinator.last_played
        return _short(lp.get("title"))

    @property
    def extra_state_attributes(self) -> dict:
        lp = self.coordinator.last_played
        return {
            "stash_scene_id": lp.get("id"),
            "studio": lp.get("studio"),
            "performers": lp.get("performers") or [],
            "last_played_at": lp.get("last_played_at"),
            "screenshot": None,
            "last_playback_group": self.coordinator.group,
        }


class _LastPlayedAtSensor(
    _Historical, CoordinatorEntity[StashPlaybackCoordinator], SensorEntity
):
    _attr_has_entity_name = True
    _attr_icon = "mdi:clock-outline"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self, coordinator: StashPlaybackCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = unique_id(MODULE_ID, entry.entry_id, UID_LAST_PLAYED_AT)
        self._attr_name = "Last Played At"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> datetime | None:
        lp = self.coordinator.last_played
        raw = lp.get("last_played_at")
        if not raw:
            return None
        parsed = dt_util.parse_datetime(raw)
        if parsed is None:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_util.UTC)
        return parsed


class _Image(_Live, CoordinatorEntity[StashPlaybackCoordinator], ImageEntity):
    def _handle_coordinator_update(self):
        key = (
            (self._scene or {}).get("id"),
            (self.coordinator.data or {}).get("image_revision"),
            self.available,
        )
        if key != getattr(self, "_key", None):
            self._key = key
            self._attr_image_last_updated = (
                dt_util.utcnow() if self._scene and self.available else None
            )
        super()._handle_coordinator_update()

    async def async_image(self):
        return await self._image()


class _CoverImage(_Image):
    """Cover of the most-recently-active Stash stream."""

    def __init__(
        self,
        coordinator: StashPlaybackCoordinator,
        entry: ConfigEntry,
        hass: HomeAssistant,
    ) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        ImageEntity.__init__(self, hass)
        self._entry = entry
        self._last_scene_id: str | None = None
        self._last_streaming: bool = False
        player_name = entry.options.get(CONF_PLAYER_NAME, DEFAULT_PLAYER_NAME)
        self._attr_unique_id = unique_id(MODULE_ID, entry.entry_id, UID_COVER)
        self._attr_name = f"{player_name} Cover"
        self._attr_content_type = "image/jpeg"
        self._attr_device_info = _device_info(entry)
        self._attr_image_last_updated = dt_util.utcnow() if self._scene else None

    @property
    def _scene(self) -> dict:
        scenes = (self.coordinator.data or {}).get("scenes") or []
        return scenes[0] if scenes else {}


class _SlotCoverImage(_Image):
    """Cover/screenshot of the scene stuck to this slot. Empty slot ⇒ no image."""

    def __init__(
        self,
        coordinator: StashPlaybackCoordinator,
        entry: ConfigEntry,
        hass: HomeAssistant,
        slot: int,
    ) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        ImageEntity.__init__(self, hass)
        self._entry = entry
        self._slot = slot
        self._last_scene_id: str | None = None
        self._attr_unique_id = unique_id(
            MODULE_ID, entry.entry_id, uid_slot_cover(slot)
        )
        self._attr_name = f"Slot {slot} Cover"
        self._attr_content_type = "image/jpeg"
        self._attr_device_info = _device_info(entry)
        self._attr_image_last_updated = dt_util.utcnow() if self._scene else None

    @property
    def _scene(self) -> dict[str, Any] | None:
        slots = (self.coordinator.data or {}).get("slots") or {}
        return slots.get(self._slot)


class _MediaPlayer(
    _Live, CoordinatorEntity[StashPlaybackCoordinator], MediaPlayerEntity
):
    """Display-only media player surfacing the most-recent active Stash stream."""

    _attr_media_content_type = MediaType.VIDEO
    _attr_supported_features = MediaPlayerEntityFeature(0)
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: StashPlaybackCoordinator,
        entry: ConfigEntry,
        client,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._client = client
        self._cover_entity_id: str | None = None
        self._last_scene_id: str | None = None
        self._position_updated_at: datetime | None = None

        player_name = entry.options.get(CONF_PLAYER_NAME, DEFAULT_PLAYER_NAME)
        self._attr_unique_id = unique_id(MODULE_ID, entry.entry_id, UID_PLAYER)
        self._attr_name = player_name
        self._attr_device_info = _device_info(entry)

    @property
    def _scenes(self) -> list[dict[str, Any]]:
        return (self.coordinator.data or {}).get("scenes") or []

    @property
    def _scene(self) -> dict[str, Any]:
        scenes = self._scenes
        return scenes[0] if scenes else {}

    @property
    def _is_streaming(self) -> bool:
        return bool(self._scenes)

    def _resolve_cover_entity(self) -> str | None:
        if self._cover_entity_id:
            return self._cover_entity_id
        if self.hass is None:
            return None
        cover_uid = unique_id(MODULE_ID, self._entry.entry_id, UID_COVER)
        registry = er.async_get(self.hass)
        self._cover_entity_id = registry.async_get_entity_id("image", DOMAIN, cover_uid)
        return self._cover_entity_id

    @property
    def state(self) -> str:
        return STATE_PLAYING if self._is_streaming else STATE_IDLE

    @property
    def media_title(self) -> str | None:
        return self._scene.get("title") if self._is_streaming else None

    @property
    def media_artist(self) -> str | None:
        if not self._is_streaming:
            return None
        performers = self._scene.get("performers") or []
        names = [p.get("name") for p in performers if p.get("name")]
        return ", ".join(names) or None

    @property
    def media_album_name(self) -> str | None:
        if not self._is_streaming:
            return None
        studio = self._scene.get("studio") or {}
        return studio.get("name") or None

    @property
    def media_content_id(self) -> str | None:
        if not self._is_streaming:
            return None
        sid = self._scene.get("id")
        return str(sid) if sid else None

    @property
    def media_duration(self) -> int | None:
        if not self._is_streaming:
            return None
        files = self._scene.get("files") or []
        if not files:
            return None
        duration = files[0].get("duration")
        return int(duration) if duration else None

    @property
    def media_position(self) -> int | None:
        if not self._is_streaming:
            return None
        resume = self._scene.get("resume_time") or 0
        try:
            return int(float(resume))
        except (TypeError, ValueError):
            return None

    @property
    def media_position_updated_at(self) -> datetime | None:
        return self._position_updated_at if self._is_streaming else None

    @property
    def media_image_url(self) -> str | None:
        return None

    @property
    def media_image_remotely_accessible(self) -> bool:
        return False

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        if not self._is_streaming:
            return None, None
        data = await self._image()
        return (data, "image/jpeg") if data else (None, None)

    @property
    def entity_picture(self) -> str | None:
        if not self._is_streaming:
            return None
        if (
            not self.available
            or self.coordinator.covers.mode not in ("blur", "full")
            or not self._entry.options.get("covers", True)
        ):
            return None
        cover = self._resolve_cover_entity()
        if cover and self.hass is not None:
            cover_state = self.hass.states.get(cover)
            if cover_state is not None:
                pic = cover_state.attributes.get("entity_picture")
                if isinstance(pic, str) and pic.startswith("/api/image_proxy/"):
                    return pic
        return self.media_image_url

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        scenes = self._scenes
        attrs: dict[str, Any] = {
            "active_stream_count": data.get("active_stream_count", 0),
            "is_streaming": self._is_streaming,
            "active_titles": [s.get("title") for s in scenes if s.get("title")],
        }
        scene = self._scene
        if not scene:
            return attrs

        tags = scene.get("tags") or []
        files = scene.get("files") or []
        studio = scene.get("studio") or {}
        scene_id = scene.get("id")
        rating100 = scene.get("rating100")

        resolution = None
        if files:
            width = files[0].get("width")
            height = files[0].get("height")
            if width and height:
                resolution = f"{width}x{height}"

        attrs.update(
            {
                "stash_scene_id": scene_id,
                "stash_url": (
                    f"{self._client.stash_url}/scenes/{scene_id}" if scene_id else None
                ),
                "stash_rating": (rating100 / 20) if rating100 is not None else None,
                "stash_tags": [t.get("name") for t in tags if t.get("name")],
                "stash_studio": studio.get("name") if studio else None,
                "stash_resolution": resolution,
                "stash_play_count": scene.get("play_count"),
                "stash_last_played_at": scene.get("last_played_at"),
            }
        )
        return attrs

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._resolve_cover_entity()

    def _handle_coordinator_update(self) -> None:
        scene_id = (
            (self._scene.get("id"), self._scene.get("resume_time"))
            if self._scene
            else None
        )
        if scene_id != self._last_scene_id:
            self._last_scene_id = scene_id
            self._position_updated_at = dt_util.utcnow() if self._is_streaming else None
        elif self._is_streaming and self._position_updated_at is None:
            self._position_updated_at = dt_util.utcnow()
        elif not self._is_streaming:
            self._position_updated_at = None
        super()._handle_coordinator_update()


class _SlotMediaPlayer(
    _Live, CoordinatorEntity[StashPlaybackCoordinator], MediaPlayerEntity
):
    """Display-only per-slot media player (no real control; supported_features=0).

    A dashboard tile for the scene stuck to this slot. Empty slot ⇒ idle with the
    fixed placeholder title and no cover. Does NOT implement any play/pause/seek/
    volume services — it never pretends to control the stream.
    """

    _attr_media_content_type = MediaType.VIDEO
    _attr_supported_features = MediaPlayerEntityFeature(0)
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: StashPlaybackCoordinator,
        entry: ConfigEntry,
        client,
        slot: int,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._client = client
        self._slot = slot
        self._cover_entity_id: str | None = None
        self._attr_unique_id = unique_id(
            MODULE_ID, entry.entry_id, uid_slot_media_player(slot)
        )
        self._attr_name = f"Slot {slot}"
        self._attr_device_info = _device_info(entry)

    @property
    def _scene(self) -> dict[str, Any] | None:
        slots = (self.coordinator.data or {}).get("slots") or {}
        return slots.get(self._slot)

    @property
    def state(self) -> str:
        return STATE_PLAYING if self._scene else STATE_IDLE

    @property
    def media_title(self) -> str:
        # Occupied ⇒ real title; empty ⇒ the fixed placeholder.
        return _short(self._scene.get("title")) if self._scene else SLOT_EMPTY_TITLE

    @property
    def media_artist(self) -> str | None:
        return slot_performers(self._scene, SLOT_EMPTY_TITLE) if self._scene else None

    @property
    def media_album_name(self) -> str | None:
        return slot_studio(self._scene, SLOT_EMPTY_TITLE) if self._scene else None

    @property
    def media_content_id(self) -> str | None:
        scene = self._scene
        sid = scene.get("id") if scene else None
        return str(sid) if sid is not None else None

    @property
    def media_image_url(self) -> str | None:
        return None

    @property
    def media_image_remotely_accessible(self) -> bool:
        return False

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        if not self._scene:
            return None, None
        data = await self._image()
        return (data, "image/jpeg") if data else (None, None)

    def _resolve_cover_entity(self) -> str | None:
        if self._cover_entity_id:
            return self._cover_entity_id
        if self.hass is None:
            return None
        cover_uid = unique_id(
            MODULE_ID, self._entry.entry_id, uid_slot_cover(self._slot)
        )
        registry = er.async_get(self.hass)
        self._cover_entity_id = registry.async_get_entity_id("image", DOMAIN, cover_uid)
        return self._cover_entity_id

    @property
    def entity_picture(self) -> str | None:
        if not self._scene:
            return None
        if (
            not self.available
            or self.coordinator.covers.mode not in ("blur", "full")
            or not self._entry.options.get("covers", True)
        ):
            return None
        cover = self._resolve_cover_entity()
        if cover and self.hass is not None:
            cover_state = self.hass.states.get(cover)
            if cover_state is not None:
                pic = cover_state.attributes.get("entity_picture")
                if isinstance(pic, str) and pic.startswith("/api/image_proxy/"):
                    return pic
        return self.media_image_url

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        scene = self._scene
        if not scene:
            return {"slot": self._slot, "scene_id": None}
        studio = scene.get("studio") or {}
        performers = scene.get("performers") or []
        tags = scene.get("tags") or []
        scene_id = scene.get("id")
        return {
            "slot": self._slot,
            "scene_id": str(scene_id) if scene_id is not None else None,
            "title": scene.get("title"),
            "studio": studio.get("name"),
            "performers": [p.get("name") for p in performers if p.get("name")],
            "tags": [t.get("name") for t in tags if t.get("name")],
            "cover_url": None,
            "metadata_quality": "known" if scene.get("title") else "unknown",
            "display_text": slot_display_text(scene, None),
            "last_played_at": scene.get("last_played_at"),
            "resume_time": scene.get("resume_time"),
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._resolve_cover_entity()

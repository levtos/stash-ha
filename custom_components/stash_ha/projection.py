"""HA quality and cover projections shared across all playback entities."""

from hashlib import sha256
from homeassistant.helpers import entity_registry as er
from .const import DOMAIN, MODULE_ID, UID_COVER, uid_slot_cover, unique_id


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


class PlayerProjection(_Live):
    @property
    def media_image_url(self):
        return None

    @property
    def media_image_remotely_accessible(self):
        return False

    @property
    def media_image_hash(self):
        if (
            not self.available
            or not self._scene
            or self.coordinator.covers.mode not in ("blur", "full")
        ):
            return None
        if not (self._scene.get("paths") or {}).get("screenshot"):
            return None
        key = (
            self._scene["id"],
            self.coordinator.covers.mode,
            self.coordinator.data.get("image_revision"),
        )
        return sha256(repr(key).encode()).hexdigest()[:16]

    async def async_get_media_image(self):
        data = await self._image()
        return (data, "image/jpeg") if data else (None, None)

    @property
    def entity_picture(self):
        if not self.media_image_hash or not self.hass:
            return None
        if self._entry.options.get("covers", True):
            slot = getattr(self, "_slot", None)
            suffix = uid_slot_cover(slot) if slot else UID_COVER
            uid = unique_id(MODULE_ID, self._entry.entry_id, suffix)
            entity_id = er.async_get(self.hass).async_get_entity_id(
                "image", DOMAIN, uid
            )
            state = self.hass.states.get(entity_id) if entity_id else None
            if state is not None and state.state != "unavailable":
                pic = state.attributes.get("entity_picture")
                if isinstance(pic, str) and pic.startswith(
                    f"/api/image_proxy/{entity_id}?"
                ):
                    return pic
        return self.media_image_local

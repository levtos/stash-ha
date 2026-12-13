"""Independent polling loops and storage for a single config entry."""

from __future__ import annotations

from datetime import timedelta
import asyncio
import logging
from time import monotonic, time
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .client import AuthError, Offline, StashError, Invalid
from .const import (
    ACTIVE_SCENE_QUERY,
    DEFAULT_LIBRARY_SCAN_INTERVAL,
    DOMAIN,
    CONF_NSFW_MODE,
)
from .covers import Covers
from .engine import Engine, signals, rows, number
from .history import History, compact
from .playback_logic import summarise_last_played

_LOGGER = logging.getLogger(__name__)
DETAILS = """query Details($ids:[ID!]!){
findScenes(ids:$ids,filter:{per_page:65}){
scenes{id title rating100 paths{screenshot} performers{name} tags{name} studio{name} files{duration width height}}}}
"""


def store_for(hass, entry):
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.playback", private=True)


def clean(item):
    def string(v):
        return v if isinstance(v, str) and v.strip() else None

    def names(group):
        values = item.get(group)
        return (
            [
                {"name": r["name"]}
                for r in values
                if isinstance(r, dict) and string(r.get("name"))
            ]
            if isinstance(values, list)
            else []
        )

    def field(key, name):
        obj = item.get(key)
        return string(obj.get(name)) if isinstance(obj, dict) else None

    files = item.get("files")
    file = (
        files[0]
        if isinstance(files, list) and files and isinstance(files[0], dict)
        else {}
    )
    rating = item.get("rating100")
    return {
        "title": string(item.get("title")),
        "studio": {"name": field("studio", "name")}
        if field("studio", "name")
        else None,
        "paths": {"screenshot": field("paths", "screenshot")},
        "performers": names("performers"),
        "tags": names("tags"),
        "rating100": rating if number(rating) and rating <= 100 else None,
        "files": [
            {k: file[k] for k in ("duration", "width", "height") if number(file.get(k))}
        ],
    }


class StashLibraryCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, client, entry):
        super().__init__(
            hass,
            _LOGGER,
            name="Stash library",
            config_entry=entry,
            always_update=False,
            update_interval=timedelta(seconds=DEFAULT_LIBRARY_SCAN_INTERVAL),
        )
        self.client = client

    async def _async_update_data(self):
        try:
            return await self.client.library()
        except AuthError:
            raise ConfigEntryAuthFailed from None
        except StashError as err:
            raise UpdateFailed(type(err).__name__) from None


class StashPlaybackCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, client, entry, poll_interval):
        super().__init__(
            hass,
            _LOGGER,
            name="Stash playback",
            config_entry=entry,
            always_update=False,
            update_interval=timedelta(seconds=poll_interval),
        )
        self.client = client
        self.engine = Engine(entry.options.get("slots", 4), poll_interval)
        self.covers = Covers(hass, client, entry.options.get(CONF_NSFW_MODE, "blur"))
        self.details = {}
        self.history = History()
        self.store = store_for(hass, entry)
        self.can_save = True
        self.last_save = 0
        self.last_played = {}
        self.group = None
        self.closed = False
        self.revision = 0
        self.webhook_after = 0
        self.detail_retry = {}
        self._slow_retry = 5
        self.hints = {}
        self.storage_lock = asyncio.Lock()

    def hint(self, sid, now):
        self.hints[sid] = now + 30
        if len(self.hints) > 10:
            del self.hints[min(self.hints, key=self.hints.get)]

    async def restore(self):
        try:
            self.history.load(await self.store.async_load())
        except (HomeAssistantError, ValueError, OSError):
            self.can_save = False
            self.history.error = True
        self.group = compact(self.history.done, 12000)
        if self.group:
            last = max(
                self.history.done["scenes"], key=lambda row: row["last_observed_at"]
            )
            self.last_played = {
                "id": last["scene_id"],
                "title": last.get("title"),
                "last_played_at": last.get("last_played_at"),
                "studio": last.get("studio"),
                "performers": last.get("performers", []),
            }

    async def persist(self):
        if not self.can_save:
            return
        try:
            async with self.storage_lock:
                await self.store.async_save(self.history.dump())
            self.last_save = monotonic()
        except (HomeAssistantError, OSError):
            self.history.error = True

    async def clear(self):
        self.revision += 1
        async with self.storage_lock:
            await self.store.async_remove()
        self.history = History()
        self.can_save = True
        self.group = None
        self.last_played = {}
        if self.data:
            self.data = {**self.data, "group": None, "last_played": {}}
        self.async_update_listeners()

    async def close(self):
        self.closed = True
        self.revision += 1
        await self.covers.close()
        if self.history.current:
            self.history.suspend()
            await self.persist()

    def invalidate(self):
        self.details.clear()
        self.detail_retry.clear()
        self.covers.invalidate()
        self.revision += 1

    async def metadata(self, ids, now):
        self.details = {
            sid: v for sid, v in self.details.items() if sid in ids and now - v[0] < 300
        }
        self.detail_retry = {
            sid: t for sid, t in self.detail_retry.items() if sid in ids and t > now
        }
        need = sorted(ids - self.details.keys() - self.detail_retry.keys())
        if not need:
            return
        generation = self.revision
        try:
            values = rows(await self.client.query(DETAILS, {"ids": need}))
        except AuthError:
            raise
        except StashError:
            self.detail_retry.update({sid: now + self._slow_retry for sid in need})
            self._slow_retry = min(self._slow_retry * 2, 60)
            return
        self._slow_retry = 5
        if generation != self.revision:
            return
        for sid in need:
            if sid in values:
                self.details[sid] = (now, clean(values[sid]))
            else:
                self.detail_retry[sid] = now + 30

    async def _async_update_data(self):
        try:
            return await self.poll()
        except AuthError:
            self.history.suspend()
            self.engine.failure(monotonic(), True)
            raise ConfigEntryAuthFailed from None
        except StashError as err:
            self.history.suspend()
            self.engine.failure(monotonic(), isinstance(err, Offline))
            if self.engine.quality == "unknown":
                return {
                    "quality": "unknown",
                    "last_played": self.last_played,
                    "group": self.group,
                }
            raise UpdateFailed(type(err).__name__) from None
        finally:
            self.update_interval = timedelta(seconds=self.engine.interval)

    async def poll(self):
        revision = self.revision
        now = monotonic()
        self.hints = {sid: t for sid, t in self.hints.items() if t > now}
        watch = set(self.engine.active)
        watch.update(sorted(self.hints.keys() - watch)[: max(0, 64 - len(watch))])
        if self.history.restored and self.history.current:
            for scene in self.history.current["scenes"]:
                if len(watch) >= 64:
                    break
                watch.add(scene["scene_id"])
        raw = await self.client.query(
            ACTIVE_SCENE_QUERY, {"ids": sorted(watch), "watch": bool(watch)}
        )
        items = signals(raw, watch)
        top = next(iter(rows(raw)), None)
        now = monotonic()
        wall = time()
        previous = self.engine.samples.copy()
        if (
            self.engine.failed
            and self.engine.last is not None
            and now - self.engine.last >= 60
        ):
            previous.clear()
        ids = self.engine.update(items, now, wall)
        await self.metadata(set(ids) | ({top} if top else set()), now)
        if self.closed or revision != self.revision:
            raise Invalid("Discarded snapshot")

        def scene(sid):
            detail = self.details.get(sid, (None, {}))[1]
            return {
                **detail,
                **{
                    k: v
                    for k, v in items[sid].items()
                    if k not in ("stamp", "duration")
                },
            }

        scenes = [scene(sid) for sid in ids]
        if top and top in self.details:
            self.last_played = summarise_last_played(scene(top))
            self.last_played.pop("screenshot", None)
        if top and top not in self.details and self.last_played.get("id") != top:
            self.last_played = {
                "id": top,
                "last_played_at": items[top]["last_played_at"],
            }
        if self.engine.missing:
            self.history.suspend()
        else:
            advanced = {
                sid
                for sid in self.engine.evidence
                if sid in previous and items[sid]["duration"] > previous[sid][0]
            }
            changed = self.history.observe(scenes, self.engine.evidence, wall, advanced)
            if self.history.restored:
                self.engine.interval = min(self.engine.interval, 5)
            if changed and not self.history.current:
                self.group = compact(self.history.done, 12000)
                await self.persist()
            elif self.history.current and self.can_save:
                if now - self.last_save >= 30:
                    await self.persist()
                elif changed:
                    self.store.async_delay_save(self.history.dump, 5)
        return {
            **self.engine.project(scenes),
            "last_played": self.last_played,
            "group": self.group,
            "image_revision": (
                self.covers.generation,
                tuple(
                    (sid, self.details[sid][0]) for sid in ids if sid in self.details
                ),
            ),
        }

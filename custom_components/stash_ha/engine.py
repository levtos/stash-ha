"""HA-independent signal processing. Mutable clocks never enter HA state."""

from __future__ import annotations

from datetime import datetime
import math
from .client import Invalid
from .const import STREAM_ACTIVITY_GRACE_SECONDS as GRACE, FRESH_PLAY_THRESHOLD_SECONDS
from .playback_logic import assign_slots, slots_view

RECOVERY = 60
RESERVE = 20
HISTORY = 120


def number(value):
    return type(value) in (float, int) and 0 <= value < 1e15 and math.isfinite(value)


def rows(data, key="findScenes"):
    obj = data.get(key)
    if not isinstance(obj, dict) or not isinstance(obj.get("scenes"), list):
        raise Invalid("Missing scenes")
    result = {}
    for item in obj["scenes"]:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or not item["id"].isascii()
            or not item["id"].isdigit()
            or len(item["id"]) > 20
            or item["id"] in result
        ):
            raise Invalid("Invalid scene ID")
        result[item["id"]] = item
    return result


def signals(data, watch):
    items = rows(data)
    if watch:
        for sid, item in rows(data, "tracked").items():
            if sid not in watch:
                raise Invalid("Unexpected scene")
            items.setdefault(sid, item)
    out = {}
    for sid, item in items.items():
        if not number(item.get("play_duration")):
            raise Invalid("Missing duration")
        try:
            when = item["last_played_at"]
            stamp = None
            if when is not None:
                if not isinstance(when, str) or len(when) > 64:
                    raise ValueError
                dt = datetime.fromisoformat(when)
                if dt.tzinfo is None:
                    raise ValueError
                stamp = dt.timestamp()
            elif sid not in watch:
                raise ValueError
        except (ValueError, TypeError, KeyError, OverflowError, OSError):
            raise Invalid("Invalid timestamp") from None
        out[sid] = {
            "id": sid,
            "duration": item["play_duration"],
            "stamp": stamp,
            "last_played_at": when,
            **{
                k: item[k] if number(item.get(k)) else None
                for k in ("resume_time", "play_count")
            },
        }
    return out


class Engine:
    def __init__(self, slots, poll):
        self.slots = slots
        self.poll = max(2, poll)
        self.interval = self.poll
        self.samples = {}
        self.active = {}
        self.mapping = {}
        self.missing = {}
        self.last = None
        self.idle = None
        self.failed = 0
        self.quality = "unknown"
        self.evidence = set()

    def failure(self, now, offline):
        self.failed += 1
        self.idle = None
        self.interval = min(60, min(self.poll, 10) * 2 ** min(6, self.failed - 1))
        self.quality = (
            "unavailable"
            if offline
            else ("stale" if self.last is not None else "unknown")
        )
        for sid in list(self.mapping):
            if now - self.missing.setdefault(sid, now) >= RESERVE:
                self.mapping.pop(sid)

    def update(self, items, now, utc):
        if self.failed:
            for sid, missing_at in self.missing.items():
                if now - missing_at >= RESERVE:
                    self.mapping.pop(sid, None)
        if self.failed and self.last is not None and now - self.last >= RECOVERY:
            self.samples.clear()
            self.active.clear()
            self.mapping.clear()
            self.missing.clear()
        self.samples = {k: v for k, v in self.samples.items() if now - v[1] < HISTORY}
        self.last = now
        self.failed = 0
        self.evidence = set()
        for sid, item in items.items():
            previous = self.samples.get(sid)
            age = utc - item["stamp"] if item["stamp"] is not None else None
            if previous and item["duration"] > previous[0]:
                self.active[sid] = now
                self.evidence.add(sid)
            elif (
                not previous
                and age is not None
                and 0 <= age < FRESH_PLAY_THRESHOLD_SECONDS
            ):
                self.active[sid] = now - age
                self.evidence.add(sid)
            self.samples[sid] = (item["duration"], now)
        for sid, start in list(self.active.items()):
            if now - start >= GRACE:
                del self.active[sid]
        if len(self.active) > 64:
            # Drop comparisons rather than send an unbounded follow-up query.
            self.active.clear()
            self.mapping.clear()
            self.samples.clear()
            raise Invalid("Tracking capacity reached")
        self.missing = {
            sid: self.missing.get(sid, now) for sid in self.active if sid not in items
        }
        visible = [sid for sid in items if sid in self.active]
        reserved = [
            sid
            for sid, t in self.missing.items()
            if now - t < RESERVE and sid in self.mapping
        ]
        self.mapping = assign_slots(
            [{"id": s} for s in visible + reserved], self.mapping, self.slots
        )
        self.quality = "stale" if self.missing else ("active" if visible else "idle")
        if self.active:
            self.idle = None
            self.interval = max(
                1, min(self.poll, min(t + GRACE - now for t in self.active.values()))
            )
        else:
            if self.idle is None:
                self.idle = now
            self.interval = (
                self.poll
                if now - self.idle < 30
                else min(max(self.poll, 10), max(self.poll, self.interval * 2))
            )
        return visible

    def project(self, scenes):
        return {
            "scenes": scenes,
            "quality": self.quality,
            "active_stream_count": None if self.missing else len(scenes),
            "slot_overflow": max(0, len(scenes) - self.slots),
            "slots": slots_view(scenes, self.mapping, self.slots),
            "uncertain": sorted(
                self.mapping[s] for s in self.missing if s in self.mapping
            ),
        }

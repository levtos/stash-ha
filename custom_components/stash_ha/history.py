"""One completed group and one bounded, resumable observation checkpoint."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
from .engine import RECOVERY, number


def size(value):
    return len(json.dumps(value, ensure_ascii=False).encode())


def compact(group, limit):
    if not group:
        return None
    data = deepcopy(group)
    if size(data) <= limit:
        return data
    data["truncated"] = True
    for scene in data["scenes"]:
        scene.pop("performers", None)
        scene.pop("studio", None)
        scene.pop("intervals", None)
    while size(data) > limit and data["scenes"]:
        del data["scenes"][len(data["scenes"]) // 2 :]
    return data


def valid(group, closed):
    if not group:
        return None
    try:
        if not isinstance(group, dict) or set(group) != {
            "started_at",
            "ended_at",
            "last_seen",
            "scenes",
            "distinct_count",
            "quality",
            "source",
            "has_gaps",
            "truncated",
        }:
            return None
        start, end = group["started_at"], group["last_seen"]
        if (
            not number(start)
            or not number(end)
            or start > end
            or group["ended_at"] != (end if closed else None)
        ):
            return None
        if (
            group["source"] != "graphql"
            or group["quality"] not in ("inferred", "interrupted")
            or any(type(group[k]) is not bool for k in ("has_gaps", "truncated"))
        ):
            return None
        scenes = group["scenes"]
        if (
            not isinstance(scenes, list)
            or not 1 <= len(scenes) <= 256
            or type(group["distinct_count"]) is not int
            or group["distinct_count"] != len(scenes)
        ):
            return None
        ids = set()
        for row in scenes:
            sid = row["scene_id"]
            if (
                not isinstance(sid, str)
                or not sid.isascii()
                or not sid.isdigit()
                or len(sid) > 20
                or sid in ids
            ):
                return None
            ids.add(sid)
            if set(row) - {
                "scene_id",
                "title",
                "studio",
                "performers",
                "last_played_at",
                "first_observed_at",
                "last_observed_at",
                "intervals",
            }:
                return None
            a, b = row["first_observed_at"], row["last_observed_at"]
            if not number(a) or not number(b) or not start <= a <= b <= end:
                return None
            if "last_played_at" in row:
                stamp = row["last_played_at"]
                if (
                    not isinstance(stamp, str)
                    or len(stamp) > 64
                    or datetime.fromisoformat(stamp).tzinfo is None
                ):
                    return None
            people = row.get("performers", [])
            if not isinstance(people, list) or len(people) > 8:
                return None
            if any(
                x is not None and (not isinstance(x, str) or len(x) > 200)
                for x in [row.get("title"), row.get("studio"), *people]
            ):
                return None
            periods = row.get("intervals", [])
            if not isinstance(periods, list) or len(periods) > 4:
                return None
            for period in periods:
                if (
                    not isinstance(period, list)
                    or len(period) != 2
                    or not all(number(x) for x in period)
                    or not a <= period[0] <= period[1] <= b
                ):
                    return None
                a = period[1]
        if size(group) <= 250000:
            return deepcopy(group)
    except (KeyError, ValueError, TypeError, OverflowError, UnicodeError):
        pass
    return None


class History:
    def __init__(self):
        self.done = self.current = None
        self.live = set()
        self.suspended = False
        self.restored = False
        self.baseline_at = None
        self.error = False

    def load(self, data):
        if not isinstance(data, dict):
            self.error = data is not None
            return
        self.done = valid(data.get("completed"), True)
        self.current = valid(data.get("open"), False)
        self.error = any(
            data.get(k) is not None and not value
            for k, value in (("completed", self.done), ("open", self.current))
        )
        self.restored = bool(self.current)
        self.suspend()

    def dump(self):
        return {"completed": self.done, "open": compact(self.current, 250000)}

    def suspend(self):
        if self.current:
            self.suspended = True
            self.current.update(has_gaps=True, quality="interrupted")
            self.live.clear()

    def observe(self, scenes, evidence, now, advanced):
        ids = {s["id"] for s in scenes}
        group = self.current
        changed = False
        if group and (
            now < group["last_seen"]
            or (self.suspended and now - group["last_seen"] >= RECOVERY)
        ):
            self.current = group = None
            self.live.clear()
            changed = True
        if not group:
            self.baseline_at = None
        if group and self.restored and not ids:
            # One cold baseline says nothing about a player already running.
            if self.baseline_at is None:
                self.baseline_at = now
            if now - self.baseline_at < 20:
                return False
        if group and self.suspended and ids:
            common = {r["scene_id"] for r in group["scenes"]} & ids
            if (
                common
                and not common.intersection(advanced)
                and (self.restored or not evidence)
            ):
                return False
            if not common:
                self.current = group = None
            changed = True
        self.restored = self.suspended = False
        if not ids:
            if group:
                group.update(ended_at=now, last_seen=now)
                self.done = compact(group, 250000)
                self.current = None
                self.live.clear()
                return True
            return changed
        if not group:
            if not evidence:
                return changed
            self.current = group = dict(
                started_at=now,
                ended_at=None,
                last_seen=now,
                scenes=[],
                distinct_count=0,
                quality="inferred",
                source="graphql",
                has_gaps=False,
                truncated=False,
            )
            changed = True
        group["last_seen"] = now
        by_id = {s["scene_id"]: s for s in group["scenes"]}
        for scene in scenes:
            sid = scene["id"]
            row = by_id.get(sid)
            if not row:
                if len(by_id) >= 256:
                    group["truncated"] = True
                    continue
                row = dict(
                    scene_id=sid,
                    first_observed_at=now,
                    last_observed_at=now,
                    intervals=[],
                )
                group["scenes"].append(row)
                by_id[sid] = row
                group["distinct_count"] = len(by_id)
                changed = True
            if scene.get("last_played_at"):
                row["last_played_at"] = scene["last_played_at"]
            if scene.get("title"):
                row["title"] = scene["title"][:200]
            if scene.get("studio"):
                row["studio"] = scene["studio"]["name"][:120]
            if scene.get("performers"):
                row["performers"] = [p["name"][:60] for p in scene["performers"][:8]]
            intervals = row.setdefault("intervals", [])
            if sid not in self.live or not intervals:
                intervals.append([now, now])
                if len(intervals) > 4:
                    intervals.pop(0)
                    group["truncated"] = True
            if sid in evidence or sid not in self.live:
                row["last_observed_at"] = intervals[-1][1] = now
        changed = changed or self.live != ids
        self.live = ids
        return changed

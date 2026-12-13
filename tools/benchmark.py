"""Offline reproducible fixture. Run from repository root with v0.7.1 fetched."""

import ast
import json
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tests.conftest  # noqa:F401,E402
from sh_const import ACTIVE_SCENE_QUERY  # noqa:E402
from sh_pure_pkg.engine import Engine  # noqa:E402
from sh_pure_pkg.history import History, compact, size  # noqa:E402


def literal(source, name):
    return next(
        node.value.value
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign) and node.targets[0].id == name
    )


def wire(obj):
    return len(json.dumps(obj, separators=(",", ":")).encode())


def simulate(slots, active):
    e = Engine(slots, 5)
    h = History()
    clock = polls = updates = 0
    prev = None
    tracemalloc.start()
    start = time.process_time()
    while clock < 3600:
        data = {
            str(i): {
                "id": str(i),
                "duration": clock // 10 * 10 if i < active else 0,
                "stamp": None,
            }
            for i in range(10)
        }
        ids = e.update(data, clock, 100000 + clock)
        scenes = [
            {"id": sid, "title": "Fixture " + sid, "resume_time": data[sid]["duration"]}
            for sid in ids
        ]
        current = e.project(scenes)
        h.observe(scenes, e.evidence, 100000 + clock, e.evidence)
        updates += current != prev
        prev = current
        polls += 1
        clock += e.interval
    cpu = time.process_time() - start
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    h.observe([], set(), 103630, set())
    print(
        slots,
        active,
        polls,
        updates,
        round(cpu * 1000, 1),
        peak,
        size(h.dump()),
        size(compact(h.done, 12000)),
    )


def main():
    old = literal(
        subprocess.check_output(
            ["git", "show", "v0.7.1:custom_components/stash_ha/const.py"]
        ).decode(),
        "ACTIVE_SCENE_QUERY",
    )
    details = literal(
        Path("custom_components/stash_ha/coordinator.py").read_text(encoding="utf-8"),
        "DETAILS",
    )
    signals = [
        dict(
            id=str(n),
            play_duration=100,
            resume_time=40,
            play_count=1,
            last_played_at="2026-01-01T10:00:00Z",
        )
        for n in range(10)
    ]
    meta = [
        dict(
            id=str(n),
            title="Example",
            rating100=80,
            paths={"screenshot": f"/scene/{n}/screenshot?t=1"},
            performers=[{"name": "P"}],
            tags=[{"name": "T"}],
            studio={"name": "S"},
            files=[dict(duration=500, width=1920, height=1080)],
        )
        for n in range(10)
    ]

    def total(query, scenes, variables=None, tracked=None):
        data = {"findScenes": {"scenes": scenes}}
        if tracked:
            data["tracked"] = {"scenes": tracked}
        request = {"query": query}
        if variables:
            request["variables"] = variables
        return wire(request) + wire({"data": data})

    full = [
        {**a, **b, "files": [dict(b["files"][0], size=1000000)]}
        for a, b in zip(signals, meta)
    ]
    print("JSON bytes baseline, idle, active(2), details(2)")
    print(
        total(old, full),
        total(ACTIVE_SCENE_QUERY, signals, {"ids": [], "watch": False}),
        total(
            ACTIVE_SCENE_QUERY, signals, {"ids": ["0", "1"], "watch": True}, signals[:2]
        ),
        total(details, meta[:2], {"ids": ["0", "1"]}),
    )
    print(
        "slots, active, polls, distinct projections, CPU ms, traced peak bytes, stored bytes, projected history bytes"
    )
    for n in (2, 4):
        for active in (0, 2, 5):
            simulate(n, active)


if __name__ == "__main__":
    main()

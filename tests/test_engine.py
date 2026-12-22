from copy import deepcopy
import pytest
from sh_pure_pkg.engine import Engine, signals, Invalid
from sh_pure_pkg.history import History, valid, compact, size


def items(**values):
    return {k: dict(id=k, duration=v, stamp=None) for k, v in values.items()}


@pytest.mark.parametrize("slots", [1, 2, 3, 4])
def test_profiles(slots):
    e = Engine(slots, 5)
    first = {str(i): 1 for i in range(5)}
    assert e.update(items(**first), 0, 100) == []
    live = e.update(items(**{k: 2 for k in first}), 5, 105)
    assert len(live) == 5 and len(e.mapping) == slots
    before = e.mapping.copy()
    e.update(items(**dict(reversed(list(first.items())))), 10, 110)
    assert e.mapping == before and not e.evidence
    assert e.update(items(**first), 34.9, 134.9)
    assert not e.update(items(**first), 35, 135)


def test_missing():
    e = Engine(2, 5)
    e.update(items(a=0), 0, 0)
    e.update(items(a=1), 1, 1)
    e.update({}, 2, 2)
    assert e.quality == "stale" and e.mapping
    assert e.project([])["active_stream_count"] is None
    e.update({}, 22, 22)
    assert not e.mapping and e.quality == "stale"
    assert e.update(items(a=2), 23, 23) == ["a"]


def test_recovery_and_poll():
    e = Engine(2, 5)
    e.update(items(a=1), 0, 0)
    for now in (30, 60, 600):
        e.update(items(a=1), now, now)
        assert e.interval == 5
    for i, p in enumerate([5, 10, 20, 40, 60, 60]):
        e.failure(601 + i, True)
        assert e.interval == p and e.quality == "unavailable"
    assert not e.update(items(a=50), 661, 661)
    assert e.update(items(a=51), 666, 666) == ["a"]
    assert e.interval == 5
    e.failure(667, False)
    assert e.quality == "stale"


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"findScenes": None},
        {"findScenes": {"scenes": None}},
        {"findScenes": {"scenes": [{"id": "1", "play_duration": float("nan")}]}},
    ],
)
def test_partial(bad):
    with pytest.raises(Invalid):
        signals(bad, set())


def test_parallel_restore():
    h = History()
    a, b = {"id": "1", "title": "A"}, {"id": "2", "title": "B"}
    for t, scenes in enumerate(([a], [a, b], [b], [a, b])):
        h.observe(scenes, {s["id"] for s in scenes}, 100 + t, set())
    assert len(h.current["scenes"][0]["intervals"]) == 2
    new = History()
    new.load(h.dump())
    assert new.restored and not new.live and not new.done
    new.observe([a], {"1"}, 110, set())
    assert new.suspended
    new.observe([a], {"1"}, 115, {"1"})
    new.observe([], set(), 145, set())
    assert new.done["distinct_count"] == 2 and new.done["has_gaps"]
    copy = History()
    copy.load(new.dump())
    assert copy.done == new.done and not copy.current
    bad = deepcopy(new.done)
    bad["scenes"][0]["token"] = "private"
    assert valid(bad, True) is None
    copy.observe([a], {"1"}, 150, set())
    copy.suspend()
    copy.observe([], set(), 211, set())
    assert copy.done == new.done


def test_bounds():
    h = History()
    scenes = [{"id": str(i), "title": "X" * 300} for i in range(300)]
    h.observe(scenes, {"1"}, 0, set())
    h.observe([], set(), 30, set())
    assert h.done["truncated"] and len(h.done["scenes"]) == 256
    assert size(compact(h.done, 12000)) <= 12000

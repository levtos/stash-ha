"""Regression coverage for transport, policy and shared memory-only images."""

import asyncio
from types import SimpleNamespace
from io import BytesIO
from unittest.mock import AsyncMock
from PIL import Image, ImageFilter
import pytest

from sh_pure_pkg import covers
from sh_client import StashClient, Invalid, AuthError
from .test_client import _FakeSession, _run


def picture():
    buf = BytesIO()
    img = Image.new("RGB", (100, 100), "black")
    img.paste("white", (0, 0, 50, 100))
    img.save(buf, "PNG")
    return buf.getvalue()


class Response:
    content_length = None
    status = 200
    content_type = "image/png"

    def __init__(self):
        self.body = picture()
        self.requests = 0
        self.content = self

    def get(self, url, headers, allow_redirects):
        assert str(url) == "https://configured/scene/42/screenshot"
        assert not allow_redirects and headers.get("ApiKey")
        self.requests += 1
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def iter_chunked(self, n):
        await asyncio.sleep(0)
        yield self.body


def cache(mode, response):
    hass = SimpleNamespace(
        async_create_task=asyncio.create_task, async_add_executor_job=asyncio.to_thread
    )
    return covers.Covers(
        hass, StashClient("https://configured/graphql", response, "dummy"), mode
    )


def scene(revision=1):
    return {
        "id": "42",
        "paths": {"screenshot": f"https://foreign/scene/42/screenshot?t={revision}"},
    }


@_run
async def test_cache_sharing_and_isolation(monkeypatch):
    r = Response()
    c = cache("blur", r)
    now = 0
    monkeypatch.setattr(covers, "monotonic", lambda: now)
    images = await asyncio.gather(*(c.get(scene()) for _ in range(4)))
    assert len(set(images)) == 1 and images[0] and images[0] != r.body
    assert Image.open(BytesIO(images[0])).format == "JPEG"
    assert r.requests == 1
    assert await c.get(scene()) == images[0] and r.requests == 1
    now = 301
    await c.get(scene())
    await c.get(scene(2))
    assert r.requests == 3
    assert await cache("full", r).get(scene()) != images[0]
    assert r.requests == 4
    c.invalidate()
    await c.get(scene())
    assert r.requests == 5
    await c.close()
    assert await c.get(scene()) is None


@_run
async def test_fail_closed(monkeypatch):
    r = Response()
    for mode in ("hidden", "unexpected"):
        assert await cache(mode, r).get(scene()) is None
    assert r.requests == 0

    def fail(*args, **kwargs):
        raise ValueError("decode failure")

    monkeypatch.setattr(ImageFilter, "GaussianBlur", fail)
    assert await cache("blur", r).get(scene()) is None
    for mode in ("blur", "full"):
        for attr, value in (
            ("content_type", "text/html"),
            ("status", 302),
            ("content_length", covers.LIMIT + 1),
            ("body", b"<html>"),
            ("body", b"x" * (covers.LIMIT + 1)),
        ):
            response = Response()
            setattr(response, attr, value)
            assert await cache(mode, response).get(scene()) is None


@_run
async def test_mode_change_during_load():
    c = cache("full", Response())
    task = asyncio.create_task(c.get(scene()))
    await asyncio.sleep(0)
    c.mode = "hidden"
    c.invalidate()
    assert await task is None and not c.cache


@_run
async def test_auth_failure_and_mutations():
    session = _FakeSession(
        [
            (401, "private"),
            (200, {"data": {"sceneSaveActivity": False}}),
            (
                200,
                {
                    "errors": [{"message": "private"}],
                    "data": {"sceneGenerateScreenshot": "4"},
                },
            ),
        ]
    )
    client = StashClient("https://configured/graphql", session)
    with pytest.raises(AuthError):
        await client.validate()
    with pytest.raises(Invalid):
        await client.save_activity("7", 1.5)
    assert session.calls[-1]["json"]["variables"] == {"id": "7", "time": 1.5}
    with pytest.raises(Invalid) as exc:
        await client.generate_screenshot("42")
    assert "private" not in str(exc.value)


@_run
async def test_identify_is_bound_to_approved_source():
    client = StashClient("https://configured/graphql", None)
    client.sources = AsyncMock(return_value=["https://allowed.invalid/graphql"])
    client.mutate = AsyncMock()
    with pytest.raises(Invalid):
        await client.metadata("metadata_identify")
    client.sources.assert_not_called()
    with pytest.raises(Invalid):
        await client.metadata("metadata_identify", "https://removed.invalid/graphql")
    client.mutate.assert_not_awaited()
    await client.metadata("metadata_identify", "https://allowed.invalid/graphql")
    assert client.mutate.await_args.args[-1] == {
        "input": {
            "sources": [
                {"source": {"stash_box_endpoint": "https://allowed.invalid/graphql"}}
            ]
        }
    }


@_run
async def test_library_alias_and_validated_zero():
    data = {
        name: {"count": 0}
        for name in (
            "findScenes",
            "findMovies",
            "findPerformers",
            "findStudios",
            "findTags",
            "findImages",
            "findGalleries",
            "findSceneMarkers",
        )
    }
    data["version"] = {"version": "0.30"}
    session = _FakeSession(
        [
            (200, {"errors": [{"message": 'Cannot query field "findGroups"'}]}),
            (200, {"data": data}),
            (200, {"data": data}),
        ]
    )
    c = StashClient("https://configured/graphql", session)
    assert (await c.library())["movies"] == 0
    assert (await c.library())["tags"] == 0
    assert (
        len(session.calls) == 3
        and "findGroups" not in session.calls[-1]["json"]["query"]
    )
    for value in (None, False, -1, "0"):
        data["findTags"]["count"] = value
        session._responses.append((200, {"data": data}))
        with pytest.raises(Invalid):
            await c.library()

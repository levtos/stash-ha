"""Entry-owned, generation-safe RAM cache. Only normalized pixels leave this module."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from io import BytesIO
from time import monotonic
from yarl import URL

LIMIT = 8 * 1024 * 1024


def render(data, mime, mode):
    from PIL import Image, ImageFilter

    if mode not in ("full", "blur"):
        return None
    with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as img:
        if (
            Image.MIME.get(img.format) != mime
            or img.width * img.height > 16000000
            or getattr(img, "is_animated", False)
        ):
            return None
        img.verify()
    with Image.open(BytesIO(data)) as img:
        img.load()
        rgb = img.convert("RGB")
        if mode == "blur":
            rgb.thumbnail((320, 320))
            rgb = rgb.filter(ImageFilter.GaussianBlur(radius=30))
        out = BytesIO()
        rgb.save(out, "JPEG", quality=85)
        return out.getvalue() if out.tell() <= LIMIT else None


class Covers:
    def __init__(self, hass, client, mode):
        self.hass = hass
        self.client = client
        self.mode = mode
        self.cache = OrderedDict()
        self.pending = {}
        self.lock = asyncio.Lock()
        self.generation = 0
        self.closed = False

    def invalidate(self):
        self.generation += 1
        self.cache.clear()
        # Keep older tasks tracked until completion or unload.

    async def close(self):
        self.closed = True
        tasks = list(self.pending.values())
        self.invalidate()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def get(self, scene):
        if not scene or self.closed or self.mode not in ("full", "blur"):
            return None
        sid = scene["id"]
        raw = (scene.get("paths") or {}).get("screenshot")
        if not raw:
            return None
        try:
            base = URL(self.client.stash_url)
            target = URL(raw)
            if (
                target.user is not None
                or target.fragment
                or target.scheme not in ("", "https", "http")
            ):
                return None
            # Rebuild a known Stash screenshot path. Never forward a server-provided query.
            path = f"/scene/{sid}/screenshot"
            if target.path not in (path, base.path.rstrip("/") + path):
                return None
            url = base.with_path(base.path.rstrip("/") + path)
        except (ValueError, TypeError):
            return None
        key = (self.generation, sid, raw, self.mode)
        cached = self.cache.get(key)
        if cached and monotonic() - cached[0] < 300:
            self.cache.move_to_end(key)
            return cached[1]
        if key not in self.pending:
            task = self.hass.async_create_task(self._load(key, url))
            self.pending[key] = task
            task.add_done_callback(lambda _: self.pending.pop(key, None))
        result = await asyncio.shield(self.pending[key])
        return result if key[0] == self.generation and key[-1] == self.mode else None

    async def _load(self, key, url):
        try:
            async with asyncio.timeout(10):
                async with self.lock:
                    if key[0] != self.generation:
                        return None
                    async with self.client.session.get(
                        url, headers=self.client._headers(), allow_redirects=False
                    ) as response:
                        if (
                            response.status != 200
                            or (response.content_length or 0) > LIMIT
                        ):
                            return None
                        data = bytearray()
                        async for part in response.content.iter_chunked(65536):
                            if len(data) + len(part) > LIMIT:
                                return None
                            data.extend(part)
                        mime = response.content_type
                    result = await self.hass.async_add_executor_job(
                        render, bytes(data), mime, key[-1]
                    )
                    if result and key[0] == self.generation:
                        self.cache[key] = (monotonic(), result)
                        while (
                            len(self.cache) > 8
                            or sum(len(v[1]) for v in self.cache.values()) > 2 * LIMIT
                        ):
                            self.cache.popitem(last=False)
                        return result
        except Exception:
            # Decoders may raise format-specific errors. Never expose the input.
            return None
        return None

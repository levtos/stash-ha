"""Validated Stash transport. Never propagate server bodies or request URLs."""

from __future__ import annotations

import asyncio
from typing import Any
from yarl import URL
from aiohttp import ClientError


class StashError(Exception):
    pass


class AuthError(StashError):
    pass


class Offline(StashError):
    pass


class Invalid(StashError):
    pass


def endpoint(value):
    try:
        url = URL(value)
        if (
            url.scheme in ("http", "https")
            and url.host
            and url.user is None
            and not url.query_string
            and not url.fragment
            and url.port
        ):
            return str(url).rstrip("/")
    except (ValueError, TypeError):
        pass
    raise Invalid("Invalid endpoint")


def count(value):
    if (
        not isinstance(value, dict)
        or type(value.get("count")) is not int
        or value["count"] < 0
    ):
        raise Invalid("Invalid count")
    return value["count"]


class StashClient:
    def __init__(self, graphql_url: str, session: Any, api_key: str = ""):
        self._url = endpoint(graphql_url)
        self.stash_url = self._url.removesuffix("/graphql")
        self.session = session
        self._api_key = api_key.strip()
        self.groups = "findGroups"
        self.version = None

    def _headers(self):
        return {"ApiKey": self._api_key} if self._api_key else {}

    async def _post_allow_errors(self, query, variables=None):
        payload = {"query": query}
        if variables is not None:
            payload["variables"] = variables
        try:
            async with asyncio.timeout(10):
                async with self.session.post(
                    self._url,
                    json=payload,
                    headers=self._headers(),
                    allow_redirects=False,
                ) as response:
                    if response.status in (401, 403):
                        raise AuthError("Authorization failed")
                    if response.status not in (200, 400, 422):
                        raise Offline(f"HTTP {response.status}")
                    body = await response.json()
                    if response.status != 200 and (
                        not isinstance(body, dict) or not body.get("errors")
                    ):
                        raise Invalid("Rejected request")
        except (ClientError, TimeoutError, OSError) as exc:
            raise Offline(type(exc).__name__) from None
        except (ValueError, TypeError):
            raise Invalid("Invalid response") from None
        if not isinstance(body, dict):
            raise Invalid("Invalid envelope")
        errors = body.get("errors")
        if isinstance(errors, list) and any(
            isinstance(e, dict)
            and isinstance(e.get("extensions"), dict)
            and e["extensions"].get("code") in ("UNAUTHENTICATED", "FORBIDDEN")
            for e in errors
        ):
            raise AuthError("Authorization failed")
        return body

    async def _post(self, query, variables=None):
        body = await self._post_allow_errors(query, variables)
        errors = body.get("errors", [])
        if errors or not isinstance(errors, list):
            raise Invalid("GraphQL errors")
        if not isinstance(body.get("data"), dict):
            raise Invalid("Missing data")
        return body

    async def query(self, query, variables=None):
        return (await self._post(query, variables))["data"]

    async def get_version(self):
        data = await self.query("query { version { version } }")
        obj = data.get("version")
        if (
            not isinstance(obj, dict)
            or not isinstance(obj.get("version"), str)
            or not obj["version"].strip()
        ):
            raise Invalid("Invalid version")
        return obj["version"]

    async def validate(self):
        self.version = await self.get_version()

    async def get_scenes_count(self):
        return count((await self.query("{findScenes{count}}")).get("findScenes"))

    async def _counts(self, other=""):
        query = "{" + other + self.groups + " { count } }"
        raw = await self._post_allow_errors(query)
        errors = raw.get("errors", [])
        if (
            errors
            and self.groups == "findGroups"
            and isinstance(errors, list)
            and all(
                isinstance(e, dict)
                and 'Cannot query field "findGroups"' in str(e.get("message"))
                for e in errors
            )
        ):
            self.groups = "findMovies"
            return await self._counts(other)
        if (
            errors
            or not isinstance(errors, list)
            or not isinstance(raw.get("data"), dict)
        ):
            raise Invalid("GraphQL errors")
        return raw["data"]

    async def get_movies_count(self):
        return count((await self._counts()).get(self.groups))

    async def library(self):
        roots = {
            "scenes": "findScenes",
            "performers": "findPerformers",
            "studios": "findStudios",
            "tags": "findTags",
            "images": "findImages",
            "galleries": "findGalleries",
            "markers": "findSceneMarkers",
        }
        data = await self._counts(
            "version {version} "
            + " ".join(r + " {count}" for r in roots.values())
            + " "
        )
        roots["movies"] = self.groups
        result = {k: count(data.get(r)) for k, r in roots.items()}
        obj = data.get("version")
        if (
            not isinstance(obj, dict)
            or not isinstance(obj.get("version"), str)
            or not obj["version"].strip()
        ):
            raise Invalid("Invalid version")
        if self.version and self.version != obj["version"]:
            self.groups = "findGroups"
        self.version = obj["version"]
        return dict(result, version=self.version)

    async def sources(self):
        data = await self.query("{configuration{general{stashBoxes{name endpoint}}}}")
        try:
            boxes = data["configuration"]["general"]["stashBoxes"]
            if not isinstance(boxes, list):
                raise Invalid("Invalid sources")
            return [
                b["endpoint"]
                for b in boxes
                if endpoint(b["endpoint"]) == b["endpoint"].rstrip("/")
                and not any(
                    c in b["endpoint"] for c in ("`", "[", "]", "(", ")", "\n", "\r")
                )
            ]
        except (KeyError, TypeError, AttributeError):
            raise Invalid("Invalid sources") from None

    async def mutate(self, field, signature, args, values):
        value = (
            await self.query(
                "mutation(" + signature + "){" + field + "(" + args + ")}", values
            )
        ).get(field)
        if field == "sceneSaveActivity":
            if value is not True:
                raise Invalid("Activity rejected")
        elif not isinstance(value, str) or not value.strip():
            raise Invalid("Missing job ID")

    async def generate_screenshot(self, scene_id):
        await self.mutate(
            "sceneGenerateScreenshot", "$id:ID!", "id:$id", {"id": scene_id}
        )

    async def save_activity(self, scene_id, position):
        await self.mutate(
            "sceneSaveActivity",
            "$id:ID!,$time:Float!",
            "id:$id,resume_time:$time",
            {"id": scene_id, "time": position},
        )

    async def metadata(self, action, source=None):
        suffix = {
            "metadata_scan": "Scan",
            "metadata_clean": "Clean",
            "metadata_generate": "Generate",
            "metadata_auto_tag": "AutoTag",
            "metadata_identify": "Identify",
        }[action]
        params = {}
        if suffix == "Clean":
            params = {"dryRun": False, "paths": [""]}
        if suffix == "Identify":
            if not source or source not in await self.sources():
                raise Invalid("Identify source not approved")
            params = {"sources": [{"source": {"stash_box_endpoint": source}}]}
        await self.mutate(
            "metadata" + suffix,
            "$input:" + suffix + "MetadataInput!",
            "input:$input",
            {"input": params},
        )

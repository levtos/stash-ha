"""Validate generated requests against public SDL only. No configured server involved."""

from __future__ import annotations

import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys
from urllib.request import urlopen
from graphql import build_schema, parse, validate

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tests.conftest  # noqa: E402,F401
from sh_client import StashClient, Invalid  # noqa: E402
from sh_const import ACTIVE_SCENE_QUERY  # noqa: E402


def read(url):
    with urlopen(url, timeout=20) as response:
        return response.read().decode()


def load():
    paths = json.loads(
        read(
            "https://api.github.com/repos/stashapp/stash/git/trees/v0.32.0?recursive=1"
        )
    )["tree"]
    urls = [
        "https://raw.githubusercontent.com/stashapp/stash/v0.32.0/" + p["path"]
        for p in paths
        if p["path"].startswith("graphql/schema/") and p["path"].endswith(".graphql")
    ]
    with ThreadPoolExecutor(5) as pool:
        return build_schema("\n".join(pool.map(read, urls)))


class Capture(StashClient):
    async def _post_allow_errors(self, query, variables=None):
        documents.add(query)
        return {
            "data": {
                "configuration": {
                    "general": {"stashBoxes": [{"endpoint": "https://example.invalid"}]}
                }
            }
        }


async def main():
    c = Capture("https://example.invalid", None)
    for job in [
        c.library(),
        c.validate(),
        c.generate_screenshot("1"),
        c.save_activity("1", 0),
        *[
            c.metadata(name, "https://example.invalid")
            for name in (
                "metadata_scan",
                "metadata_auto_tag",
                "metadata_identify",
                "metadata_clean",
                "metadata_generate",
            )
        ],
    ]:
        try:
            await job
        except Invalid:
            pass
    schema = load()
    failures = []
    for doc in documents:
        failures.extend(validate(schema, parse(doc)))
    for err in failures:
        print(err.message)
    print(len(documents), "operations", len(failures), "errors")
    assert len(documents) == 12 and not failures


if __name__ == "__main__":
    tree = ast.parse(
        Path("custom_components/stash_ha/coordinator.py").read_text(encoding="utf-8")
    )
    documents = {
        ACTIVE_SCENE_QUERY,
        next(
            node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign) and node.targets[0].id == "DETAILS"
        ),
    }
    asyncio.run(main())

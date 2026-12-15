"""Runs the contract tests against a disposable Grocy container.

The container is always started here. These tests write freely, so they deliberately ignore
``GROCY_URL``: they must never end up pointed at somebody's real household.
"""

from __future__ import annotations

import os
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator

import httpx
import pytest
from fastmcp import Client

from grocy_mcp.client import GrocyClient
from grocy_mcp.mcp.server import create_mcp_server

DEFAULT_IMAGE = "lscr.io/linuxserver/grocy:v4.7.1-ls354"
STARTUP_TIMEOUT = 180


def _docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope="session")
def grocy_url() -> Iterator[str]:
    """Start Grocy with its demo data (no login needed in that mode) and return its URL."""
    if os.environ.get("GROCY_CONTRACT") != "1":
        pytest.skip("set GROCY_CONTRACT=1 to run against a disposable Grocy container")
    name = f"grocy-mcp-contract-{uuid.uuid4().hex[:8]}"
    _docker(
        *("run", "--detach", "--rm", "--name", name, "--publish", "127.0.0.1::80"),
        # A timezone far from UTC, so that mixing the two up shows
        *("--env", "TZ=America/Los_Angeles", "--env", "GROCY_MODE=demo"),
        os.environ.get("GROCY_CONTRACT_IMAGE", DEFAULT_IMAGE),
    )
    try:
        url = "http://" + _docker("port", name, "80/tcp").splitlines()[0].strip()
        deadline = time.monotonic() + STARTUP_TIMEOUT
        while True:
            try:
                # "/" runs the database migrations and creates the demo data
                if httpx.get(url, follow_redirects=True, timeout=60).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                pytest.fail(f"Grocy did not start:\n{_docker('logs', name)}")
            time.sleep(1)
        yield url
    finally:
        subprocess.run(["docker", "stop", name], check=False, capture_output=True)


@pytest.fixture
async def grocy(grocy_url):
    """Direct client, to set up state and to check what really happened."""
    async with GrocyClient(grocy_url, "demo") as client:
        yield client


@pytest.fixture
async def call(grocy_url, monkeypatch) -> Callable:
    """Call an MCP tool by name through the whole stack; returns its text or data."""
    monkeypatch.setenv("GROCY_URL", grocy_url)
    monkeypatch.setenv("GROCY_API_KEY", "demo")
    server = create_mcp_server("all")

    async def _call(tool: str, **arguments):
        async with Client(server) as client:
            result = await client.call_tool(tool, arguments)
        structured = (result.structured_content or {}).get("result", result.structured_content)
        return structured if structured is not None else result.content[0].text

    return _call


@pytest.fixture
async def new_product(grocy):
    """Factory for a product nobody else touches: returns (id, name)."""

    async def _new(prefix: str = "Product", stock: float = 0, location_id: int = 2, **fields):
        name = f"{prefix} {uuid.uuid4().hex[:6]}"
        units = {u["name"]: u["id"] for u in await grocy.get_objects("quantity_units")}
        unit = units["Piece"]
        product_id = await grocy.create_object(
            "products",
            {
                "name": name,
                "location_id": location_id,
                "qu_id_stock": unit,
                "qu_id_purchase": unit,
                "qu_id_consume": unit,
                "qu_id_price": unit,
                **fields,
            },
        )
        if stock:
            await grocy.add_stock(product_id, stock, best_before_date="2999-12-31")
        return product_id, name

    return _new

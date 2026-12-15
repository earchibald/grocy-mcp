"""Tests for equipment helpers."""

from unittest.mock import AsyncMock

from grocy_mcp.core.equipment import equipment_details_data, equipment_list, equipment_list_data

ITEM = {"id": 1, "name": "Vacuum", "description": "<h1>Cordless</h1><p>Two &amp; a half</p>"}


async def test_descriptions_are_plain_text():
    client = AsyncMock()
    client.get_objects.return_value = [ITEM]
    client.get_object.return_value = ITEM

    expected = "Cordless\nTwo & a half"
    assert (await equipment_list_data(client))[0]["description"] == expected
    assert (await equipment_details_data(client, "Vacuum"))["description"] == expected
    assert "[1] Vacuum — Cordless Two & a half" in await equipment_list(client)

"""Tests for the chores core module."""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest

from grocy_mcp.core.chores import (
    chore_create,
    chore_execute,
    chore_undo,
    chores_list,
    chores_overdue,
)
from grocy_mcp.exceptions import GrocyValidationError


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client.get_local_time.return_value = datetime(2026, 3, 31, 15, 0)
    client.get_chores.return_value = [
        {
            "chore_id": 1,
            "chore_name": "Vacuum",
            "next_estimated_execution_time": "2026-01-01 10:00:00",
            "last_tracked_time": "2025-12-01 10:00:00",
        },
        {
            "chore_id": 2,
            "chore_name": "Mop floors",
            "next_estimated_execution_time": "2099-01-01 10:00:00",
            "last_tracked_time": None,
        },
    ]
    client.execute_chore.return_value = None
    client.get_chore_executions.return_value = [
        {"id": 100, "chore_id": 1, "tracked_time": "2026-01-01 10:00:00"},
        {"id": 101, "chore_id": 1, "tracked_time": "2026-02-01 10:00:00"},
    ]
    client.undo_chore_execution.return_value = None
    client.create_object.return_value = 5
    return client


async def test_chores_list(mock_client):
    result = await chores_list(mock_client)
    assert "Vacuum" in result
    assert "Mop floors" in result


async def test_chores_overdue(mock_client):
    result = await chores_overdue(mock_client)
    assert "Vacuum" in result
    # Mop floors has a future date — should NOT appear
    assert "Mop floors" not in result


async def test_chore_execute(mock_client):
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        result = await chore_execute(mock_client, "Vacuum", done_by=7)
        mock_client.execute_chore.assert_called_once_with(1, 7)
        assert result


async def test_chore_undo(mock_client):
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        result = await chore_undo(mock_client, "Vacuum")
        mock_client.get_chore_executions.assert_called_once_with(1)
        # Should undo the most recent execution (id=101)
        mock_client.undo_chore_execution.assert_called_once_with(101)
        assert result


async def test_chore_create(mock_client):
    result = await chore_create(mock_client, "Water plants")
    mock_client.create_object.assert_called_once_with(
        "chores",
        {
            "name": "Water plants",
            "period_type": "manually",
            "period_interval": 1,
            "start_date": "2026-03-31 15:00:00",
            "track_date_only": 0,
            "assignment_type": "no-assignment",
        },
    )
    assert "Water plants" in result
    assert "5" in result


async def test_chore_execute_without_done_by(mock_client):
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        result = await chore_execute(mock_client, "Vacuum")
        mock_client.execute_chore.assert_called_once_with(1, None)
        assert "'Vacuum'" in result


async def test_chore_undo_no_executions(mock_client):
    mock_client.get_chore_executions.return_value = []
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        result = await chore_undo(mock_client, "Vacuum")
        assert "No executions found" in result
        assert "'Vacuum'" in result


async def test_chores_list_empty(mock_client):
    mock_client.get_chores.return_value = []
    result = await chores_list(mock_client)
    assert result == "No chores found."


async def test_chores_overdue_none(mock_client):
    mock_client.get_chores.return_value = [
        {
            "chore_id": 2,
            "chore_name": "Future chore",
            "next_estimated_execution_time": "2099-01-01 10:00:00",
        },
    ]
    result = await chores_overdue(mock_client)
    assert result == "No overdue chores."


async def test_chores_overdue_uses_the_server_clock(mock_client):
    """Due at 17:00 local time is not overdue at 15:00, whatever time it is in UTC."""
    mock_client.get_chores.return_value = [
        {
            "chore_id": 3,
            "chore_name": "Feed cat",
            "next_estimated_execution_time": "2026-03-31 17:00:00",
        }
    ]
    assert await chores_overdue(mock_client) == "No overdue chores."


async def test_chore_undo_skips_executions_already_undone(mock_client):
    mock_client.get_chore_executions.return_value = [
        {"id": 100, "chore_id": 1, "undone": 0},
        {"id": 101, "chore_id": 1, "undone": 1},
    ]
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        await chore_undo(mock_client, "Vacuum")
    mock_client.undo_chore_execution.assert_called_once_with(100)


@pytest.mark.parametrize(
    "schedule",
    [
        {"period_type": "fortnightly"},
        {"period_interval": 0},
        {"period_type": "weekly"},
        {"period_type": "weekly", "weekdays": ["mon"]},
        {"period_type": "daily", "weekdays": ["monday"]},
        {"period_type": "monthly"},
        {"period_type": "monthly", "day_of_month": 32},
        {"start_date": "31.12.2026"},
    ],
)
async def test_chore_create_rejects_schedules_grocy_would_store_but_not_run(mock_client, schedule):
    with pytest.raises(GrocyValidationError):
        await chore_create(mock_client, "Water plants", **schedule)
    mock_client.create_object.assert_not_called()

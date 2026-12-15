"""Tests for the meal plan core module."""

from datetime import datetime
from unittest.mock import AsyncMock, patch

from grocy_mcp.core.meal_plan import (
    meal_plan_add,
    meal_plan_list,
    meal_plan_remove,
    meal_plan_shopping,
)


async def test_meal_plan_list():
    client = AsyncMock()
    client.get_objects.side_effect = [
        # meal_plan
        [
            {"id": 1, "day": "2026-04-05", "recipe_id": 1, "type": "recipe", "note": ""},
            {"id": 2, "day": "2026-04-06", "recipe_id": None, "type": "note", "note": "Eat out"},
        ],
        # recipes
        [{"id": 1, "name": "Pancakes"}],
        # sections
        [],
    ]
    result = await meal_plan_list(client)
    assert "2026-04-05" in result
    assert "Pancakes" in result
    assert "Eat out" in result
    assert "[1]" in result
    assert "[2]" in result


async def test_meal_plan_list_empty():
    client = AsyncMock()
    client.get_objects.return_value = []
    result = await meal_plan_list(client)
    assert result == "No meal plan entries found."


async def test_meal_plan_add_recipe():
    client = AsyncMock()
    client.create_object.return_value = 10
    with patch("grocy_mcp.core.meal_plan.resolve_recipe", return_value=5):
        result = await meal_plan_add(client, "2026-04-07", recipe="Pancakes")
    client.create_object.assert_called_once_with(
        "meal_plan", {"day": "2026-04-07", "recipe_id": 5, "type": "recipe"}
    )
    assert "2026-04-07" in result
    assert "'Pancakes'" in result


async def test_meal_plan_add_note():
    client = AsyncMock()
    client.create_object.return_value = 11
    result = await meal_plan_add(client, "2026-04-08", note="Leftovers")
    client.create_object.assert_called_once_with(
        "meal_plan", {"day": "2026-04-08", "type": "note", "note": "Leftovers"}
    )
    assert "2026-04-08" in result
    assert "'Leftovers'" in result


async def test_meal_plan_remove():
    client = AsyncMock()
    result = await meal_plan_remove(client, 3)
    client.delete_object.assert_called_once_with("meal_plan", 3)
    assert "3" in result
    assert "removed" in result.lower()


def _position(recipe_id, product_id, amount, stock, **extra):
    return {
        "recipe_id": recipe_id,
        "product_id": product_id,
        "product_name": f"P{product_id}",
        "recipe_amount": amount,
        "stock_amount": stock,
        "need_fulfilled": int(stock >= amount),
        "only_check_single_unit_in_stock": 0,
        "amount_on_shopping_list": 0,
        **extra,
    }


def _planned(positions, listed=()):
    """Client for a Grocy with meals on two days; now is 5 April 2026."""
    entities = {
        "recipes": [
            {"id": -2, "name": "2026-04-05", "type": "mealplan-day"},
            {"id": -3, "name": "2026-04-06", "type": "mealplan-day"},
            {"id": -4, "name": "2026-04-01", "type": "mealplan-day"},
            {"id": -9, "name": "2026-14", "type": "mealplan-week"},
            {"id": 1, "name": "Pancakes", "type": "normal"},
        ],
        "recipes_pos_resolved": positions,
        "products": [{"id": 7, "name": "P7", "qu_id_purchase": 3}],
    }
    client = AsyncMock()
    client.get_local_time.return_value = datetime(2026, 4, 5, 18, 0)
    client.get_objects.side_effect = lambda entity, query=None: entities[entity]
    client.get_shopping_list.return_value = list(listed)
    return client


async def test_meal_plan_shopping_subtracts_stock_once_from_all_meals():
    client = _planned([_position(-2, 7, 2, 3), _position(-3, 7, 2, 3), _position(-4, 7, 9, 3)])
    result = await meal_plan_shopping(client)  # the past day (-4) does not count
    client.add_shopping_list_item.assert_called_once_with(7, 1, 1, qu_id=3)
    assert "P7: 1" in result


async def test_meal_plan_shopping_respects_the_window():
    client = _planned([_position(-2, 7, 2, 0), _position(-3, 7, 5, 0)])
    await meal_plan_shopping(client, start_date="2026-04-06", end_date="2026-04-06")
    client.add_shopping_list_item.assert_called_once_with(7, 5, 1, qu_id=3)


async def test_meal_plan_shopping_tops_up_a_listed_product():
    client = _planned(
        [_position(-2, 7, 5, 0, amount_on_shopping_list=2)],
        listed=[{"id": 40, "product_id": 7, "amount": 2}],
    )
    await meal_plan_shopping(client)
    client.update_shopping_list_item.assert_called_once_with(40, {"amount": 5})
    client.add_shopping_list_item.assert_not_called()


async def test_meal_plan_shopping_honours_ingredient_stock_settings():
    client = _planned(
        [
            # "any amount will do" (200 g, kept in packs): one unit is enough to buy
            _position(-2, 7, 200, 0, only_check_single_unit_in_stock=1),
            # stock check switched off: Grocy reports it as fulfilled although short
            _position(-2, 8, 4, 0, need_fulfilled=1),
        ]
    )
    await meal_plan_shopping(client)
    client.add_shopping_list_item.assert_called_once_with(7, 1, 1, qu_id=3)


async def test_meal_plan_shopping_nothing_planned():
    result = await meal_plan_shopping(_planned([]), start_date="2030-01-01")
    assert "No meals planned" in result

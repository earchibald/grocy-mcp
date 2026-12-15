"""What the MCP tools do to a real Grocy: every tool that a mock once got wrong."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from fastmcp.exceptions import ToolError

from grocy_mcp.exceptions import GrocyNotFoundError, GrocyValidationError


def _unique(prefix: str) -> str:
    return f"{prefix} {uuid.uuid4().hex[:6]}"


async def _stock(grocy, product_id: int) -> float:
    return (await grocy.get_stock_product(product_id))["stock_amount"]


async def _listed(grocy, product_id: int) -> list[float]:
    return [
        row["amount"]
        for row in await grocy.get_shopping_list()
        if row.get("product_id") == product_id
    ]


@pytest.fixture
async def new_recipe(grocy):
    async def _new(*ingredients: tuple[int, float]) -> tuple[int, str]:
        name = _unique("Recipe")
        recipe_id = await grocy.create_object("recipes", {"name": name})
        for product_id, amount in ingredients:
            await grocy.create_object(
                "recipes_pos",
                {"recipe_id": recipe_id, "product_id": product_id, "amount": amount},
            )
        return recipe_id, name

    return _new


# ---------------------------------------------------------------------- stock


async def test_expiring_lists_every_category(call, grocy, new_product):
    today = (await grocy.get_local_time()).date()
    soon_id, soon = await new_product("Soon")
    overdue_id, overdue = await new_product("Overdue")
    expired_id, expired = await new_product("Expired", due_type=2)
    _, missing = await new_product("Missing", min_stock_amount=3)
    for product_id, offset in ((soon_id, 2), (overdue_id, -3), (expired_id, -3)):
        due = (today + timedelta(days=offset)).isoformat()
        await grocy.add_stock(product_id, 1, best_before_date=due)

    text = await call("stock_expiring_tool")

    sections: dict[str, str] = {}
    for line in text.splitlines():
        if not line.startswith(" "):
            title = line.split()[0]
            sections[title] = ""
        else:
            sections[title] += line
    assert soon in sections["Due"] and (today + timedelta(days=2)).isoformat() in sections["Due"]
    assert overdue in sections["Overdue"] and expired not in sections["Overdue"]
    assert expired in sections["Expired"]
    assert missing in sections["Missing"] and "3 short" in sections["Missing"]


async def test_expiring_days_widens_the_window(call, grocy, new_product):
    product_id, name = await new_product("Later")
    due = (await grocy.get_local_time()).date() + timedelta(days=20)
    await grocy.add_stock(product_id, 1, best_before_date=due.isoformat())
    assert name not in await call("stock_expiring_tool")
    assert name in await call("stock_expiring_tool", days=30)


async def test_product_info_shows_next_due_date(call, grocy, new_product):
    product_id, name = await new_product()
    await grocy.add_stock(product_id, 1, best_before_date="2031-02-03")
    assert "Next best before: 2031-02-03" in await call("stock_product_info_tool", product=name)


async def test_transfer_moves_stock(call, grocy, new_product):
    product_id, name = await new_product(stock=2, location_id=2)
    await call("stock_transfer_tool", product=name, amount=1, to_location="Pantry")
    where = {r["location_name"]: r["amount"] for r in await grocy.get_stock_locations(product_id)}
    assert where == {"Fridge": 1, "Pantry": 1}


async def test_partial_name_reads_but_never_writes(call, grocy, new_product):
    product_id, name = await new_product("Elderflower", stock=2)
    part = name[:-1]
    assert name in await call("stock_product_info_tool", product=part)
    with pytest.raises(ToolError, match=f"Did you mean {name}"):
        await call("stock_consume_tool", product=part, amount=1)
    assert await _stock(grocy, product_id) == 2


async def test_intake_reports_what_was_added_before_a_failure(call, grocy, new_product):
    product_id, _ = await new_product()
    items = [{"product_id": product_id, "amount": 1}, {"product_id": 999999, "amount": 1}]
    with pytest.raises(ToolError, match=rf"Already added.*1\.0 of product {product_id}"):
        await call("workflow_stock_intake_apply_tool", items=json.dumps(items))
    assert await _stock(grocy, product_id) == 1


async def test_undo_reverses_a_booking(call, grocy, new_product):
    product_id, name = await new_product(stock=3)
    await call("stock_consume_tool", product=name, amount=1)
    rows = await grocy.get_objects("stock_log", f"product_id={product_id}")
    await call("stock_undo_tool", booking_id=max(row["id"] for row in rows))
    assert await _stock(grocy, product_id) == 3


async def test_product_create_and_stock_add_with_details(call, grocy):
    name = _unique("Quinoa")
    await call("product_create_tool", name=name, stock_unit="Pack", location="Pantry")
    await call(
        "stock_add_tool",
        product=name,
        amount=2,
        price=3.5,
        best_before_date="2030-01-02",
        location="Fridge",
    )
    entries = await call("stock_entries_tool", product=name)
    assert [(e["amount"], e["price"], e["best_before_date"], e["location"]) for e in entries] == [
        (2, 3.5, "2030-01-02", "Fridge")
    ]


# -------------------------------------------------------------------- recipes


async def test_recipe_list_hides_meal_plan_internals(call, grocy):
    raw = await grocy.get_objects("recipes")
    assert any(r["type"] != "normal" for r in raw), "demo data should contain planned meals"
    text = await call("recipes_list_tool")
    assert "Pizza" in text and "[-" not in text and "<" not in text


async def test_recipe_fulfillment_both_ways(call, new_product, new_recipe):
    have, have_name = await new_product("Have", stock=5)
    lack, lack_name = await new_product("Lack", stock=1)
    _, ok = await new_recipe((have, 2))
    _, short = await new_recipe((have, 2), (lack, 4))

    assert "can be fulfilled" in await call("recipe_fulfillment_tool", recipe=ok)
    text = await call("recipe_fulfillment_tool", recipe=short)
    assert "cannot be fulfilled: 1 product" in text
    assert f"{lack_name} (short 3)" in text and have_name not in text


async def test_recipe_consume_refuses_when_short(call, grocy, new_product, new_recipe):
    have, _ = await new_product("Have", stock=5)
    lack, lack_name = await new_product("Lack")
    _, name = await new_recipe((have, 2), (lack, 1))

    assert "SHORT" in await call("recipe_consume_preview_tool", recipe=name)
    with pytest.raises(ToolError, match=lack_name):
        await call("recipe_consume_tool", recipe=name)
    assert await _stock(grocy, have) == 5
    await call("recipe_consume_tool", recipe=name, allow_partial=True)
    assert await _stock(grocy, have) == 3


async def test_recipe_details_give_positions_that_can_be_removed(call, grocy, new_product):
    _, product = await new_product()
    name = _unique("Recipe")
    ingredients = json.dumps([{"product": product, "amount": 2}])
    await call("recipe_create_by_name_tool", name=name, ingredients=ingredients)
    text = await call("recipe_details_tool", recipe=name)
    assert f"{product}: 2 Piece [position " in text
    position = int(text.split("[position ")[1].split("]")[0])
    await call("recipe_remove_ingredient_tool", position_id=position)
    assert "none listed" in await call("recipe_details_tool", recipe=name)


async def test_recipe_add_to_shopping(call, grocy, new_product, new_recipe):
    product_id, _ = await new_product(stock=1)
    _, name = await new_recipe((product_id, 4))
    await call("recipe_add_to_shopping_tool", recipe=name)
    assert await _listed(grocy, product_id) == [3]


# ------------------------------------------------------------------ meal plan


async def test_meal_plan_shopping_adds_up_meals_and_is_repeatable(
    call, grocy, new_product, new_recipe
):
    """Three meals need 2 each and 3 are in stock: buy 3, although one meal alone lacks none."""
    product_id, _ = await new_product(stock=3)
    single_id, _ = await new_product()
    recipe_id, name = await new_recipe((product_id, 2))
    await call("meal_plan_add_tool", day="2031-05-01", recipe=name)
    await call("meal_plan_add_tool", day="2031-05-01", recipe=str(recipe_id))
    await call("meal_plan_add_tool", day="2031-05-02", recipe=name)
    await call("meal_plan_add_tool", day="2031-05-09", recipe=name)  # outside the window
    await grocy.create_object(
        "meal_plan",
        {"day": "2031-05-02", "type": "product", "product_id": single_id, "product_amount": 1},
    )
    window = {"start_date": "2031-05-01", "end_date": "2031-05-03"}

    await call("meal_plan_shopping_tool", **window)
    assert await _listed(grocy, product_id) == [3]
    assert await _listed(grocy, single_id) == [1]

    assert "Nothing to buy" in await call("meal_plan_shopping_tool", **window)
    assert await _listed(grocy, product_id) == [3]


async def test_meal_plan_shopping_skips_the_past_by_default(call, grocy, new_product, new_recipe):
    product_id, _ = await new_product()
    _, name = await new_recipe((product_id, 1))
    yesterday = (await grocy.get_local_time()).date() - timedelta(days=1)
    await call("meal_plan_add_tool", day=yesterday.isoformat(), recipe=name)
    await call("meal_plan_shopping_tool")
    assert await _listed(grocy, product_id) == []


# --------------------------------------------------------- chores, tasks, rest


@pytest.mark.parametrize(
    "schedule",
    [
        {},
        {"period_type": "hourly", "period_interval": 2},
        {"period_type": "daily"},
        {"period_type": "weekly", "weekdays": ["monday", "Friday"]},
        {"period_type": "monthly", "day_of_month": 15},
        {"period_type": "yearly"},
        {"period_type": "adaptive"},
    ],
)
async def test_chore_create_execute_undo(call, grocy, schedule):
    name = _unique("Chore")
    await call("chore_create_tool", name=name, **schedule)
    chore = next(c for c in await grocy.get_chores() if c["chore_name"] == name)
    assert bool(chore["next_estimated_execution_time"]) == bool(schedule)
    if schedule.get("period_type") not in ("hourly", "adaptive"):  # those start this very second
        assert name not in await call("chores_overdue_tool")

    await call("chore_execute_tool", chore=name)
    again = next(c for c in await grocy.get_chores() if c["chore_name"] == name)
    assert again["last_tracked_time"]
    assert "Undone" in await call("chore_undo_tool", chore=name)
    assert "No executions" in await call("chore_undo_tool", chore=name)


async def test_chore_due_in_an_hour_is_not_overdue(call, grocy):
    """Read as UTC, a local time a few hours ahead looks long gone."""
    name = _unique("Hourly")
    await call("chore_create_tool", name=name, period_type="hourly", period_interval=2)
    await call("chore_execute_tool", chore=name)
    assert name in await call("chores_list_tool")
    assert name not in await call("chores_overdue_tool")


async def test_task_complete_and_undo(call, grocy):
    name = _unique("Task")
    await call("task_create_tool", name=name)
    task_id = next(t["id"] for t in await grocy.get_tasks() if t["name"] == name)
    assert "done" in await call("task_complete_tool", task_id=task_id)
    assert task_id not in [t["id"] for t in await grocy.get_tasks()]
    await call("task_undo_tool", task_id=task_id)
    assert task_id in [t["id"] for t in await grocy.get_tasks()]


async def test_equipment_create_and_details(call):
    name = _unique("Mixer")
    await call("equipment_create_tool", name=name, description="<p>Two <b>speeds</b></p>")
    assert (await call("equipment_details_tool", equipment=name))["description"] == "Two speeds"


async def test_barcodes_are_a_catalog_entity(call, new_product):
    product_id, name = await new_product()
    code = uuid.uuid4().hex[:13]
    data = json.dumps({"product_id": product_id, "barcode": code})
    await call("catalog_create_tool", entity="product_barcodes", data=data)
    assert name in await call("stock_barcode_lookup_tool", barcode=code)


async def test_every_read_tool_answers(call):
    for tool in (
        *("system_info_tool", "stock_overview_tool", "stock_levels_tool", "stock_by_location_tool"),
        *("products_list_tool", "stock_journal_tool", "shopping_list_view_tool"),
        *("recipes_list_tool", "chores_list_tool", "locations_list_tool", "tasks_list_tool"),
        *("meal_plan_list_tool", "meal_plan_summary_tool", "batteries_list_tool"),
        *("batteries_due_tool", "batteries_overdue_tool", "equipment_list_tool"),
        *("calendar_summary_tool", "calendar_ical_tool", "calendar_sharing_link_tool"),
    ):
        assert await call(tool) is not None, tool


async def test_grocy_errors_map_to_our_exceptions(grocy):
    with pytest.raises((GrocyNotFoundError, GrocyValidationError)):
        await grocy.get_stock_product(999999)
